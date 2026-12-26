#!/usr/bin/env python3
"""
Mandarin Pinyin subtitle builder for Hogwarts Legacy and Final Fantasy VII Rebirth.

Reads the Simplified Chinese and English subtitles from your own copy of the game, builds a
small override mod with Pinyin subtitles, and optionally installs it into Paks/~mods.
The game's own files are only ever read.
"""
from __future__ import annotations

import argparse
import re
import sys
import time
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

import ff7_text
import fonts
import game_data
import hl_bin
import installer
from game_data import GAMES
from installer import IS_WINDOWS, RUN_CMD, InstallError
from pinyin_text import CJK_RE, TAG_RE, PinyinConverter, expected_tags, stack, tags, wrap
from ue_iostore import write_container
from ue_pak import write_pak

SCRIPT_DIR = Path(__file__).resolve().parent
MODES = ("1", "2", "3")
MODE_LABELS = {"1": "Mode 1: Pinyin + English", "2": "Mode 2: Hanzi + Pinyin + English",
               "3": "Mode 3: Hanzi + Pinyin"}
# Spoken Hogwarts lines are keyed <speaker>_<5 digits>. Everything else in SUB-*.bin is letters,
# owl post, journal and quest text.
HL_DIALOGUE = re.compile(r"[A-Za-z0-9]+_\d{5}(-female|-male)?")
# "[[...]]" in front of a player line is the dialogue wheel choice: interface text, kept as it is
HL_CHOICE = re.compile(r"\A\[\[.*?\]\]", re.DOTALL)


# Final Fantasy VII Rebirth: longest row we produce, in Hanzi widths. The game's Chinese rows are broken
# by hand at about 20; whether its Chinese subtitle box also wraps by itself is not known.
MAX_ROW = 42.0


class BuildError(Exception):
    pass


@dataclass
class Result:
    files: dict = field(default_factory=dict)  # game path -> new data
    lines: Counter = field(default_factory=Counter)  # category -> converted lines
    skipped: Counter = field(default_factory=Counter)  # reason -> lines left vanilla
    unmatched: list = field(default_factory=list)  # ids with no English counterpart
    tags: int = 0
    wrapped: int = 0
    chars: set = field(default_factory=set)  # characters of the Pinyin rows
    english_chars: set = field(default_factory=set)
    samples: list = field(default_factory=list)  # (hanzi, english, result)


def compose(result: Result, mode: str, converter: PinyinConverter, where: str, hanzi: str, english: str,
            prefix: str = "", newline: str = "\n", fit=None) -> str:
    """One stacked line. ``prefix`` is kept in front, untouched. Stops if a tag is damaged."""
    pinyin = converter.convert(hanzi)
    fitted = fit(pinyin) if fit else pinyin
    row = fit(english) if fit and english != hanzi else english
    text = prefix + stack(mode, hanzi, fitted, row, newline)
    if tags(text) != tags(prefix) + expected_tags(mode, hanzi, english):
        raise BuildError(f"Tags damaged in {where}:\n  {hanzi!r}\n  {text!r}")
    result.tags += len(tags(text))
    result.wrapped += fitted != pinyin
    # Characters the game's own Chinese line already had are its business, not ours
    result.chars |= set(TAG_RE.sub("", fitted)) - set(hanzi)
    if mode != "3":
        result.english_chars |= set(TAG_RE.sub("", english))
    result.samples.append((hanzi, english, text))
    return text


def has_hanzi(text: str) -> bool:
    return bool(CJK_RE.search(TAG_RE.sub("", text)))


def build_hogwarts(chinese: bytes, english: bytes, mode: str, converter: PinyinConverter,
                   include_books: bool = False) -> Result:
    result = Result()
    entries = hl_bin.parse(chinese)
    other = dict(hl_bin.parse(english))
    rebuilt, changed = [], {}
    for key, value in entries:
        category = "dialogue" if HL_DIALOGUE.fullmatch(key) else "books and letters"
        choice = HL_CHOICE.match(value)
        prefix = choice.group(0) if choice else ""
        spoken = value[len(prefix):]
        if category != "dialogue" and not include_books:
            result.skipped["books and letters (--include-books)"] += 1
        elif not has_hanzi(spoken):
            result.skipped["no Chinese text"] += 1
        else:
            # A "-female" / "-male" variant without its own English shares the line of the plain id
            english_line = other.get(key) or other.get(re.sub(r"-(female|male)\Z", "", key), "")
            translation = HL_CHOICE.sub("", english_line).lstrip()
            if not translation.strip():
                result.unmatched.append(key)
            changed[key] = compose(result, mode, converter, key, spoken, translation, prefix)
            result.lines[category] += 1
        rebuilt.append((key, changed.get(key, value)))
    if not changed:
        raise BuildError("No subtitles found to convert.")
    data = hl_bin.build(rebuilt)
    again = hl_bin.parse(data)
    if [k for k, _ in again] != [k for k, _ in entries] or any(
            new != changed.get(key, old) for (key, new), (_, old) in zip(again, entries)):
        raise BuildError("Self-check failed after rebuilding the subtitle file.")
    result.files[game_data.HL_TEXT.format("zhCN")] = data
    return result


def ff7_category(file_name: str, line: ff7_text.Line, names: list) -> str | None:
    """Scene dialogue files are all spoken. The Resident file mixes interface text with voiced
    lines; only the entries that name a speaker (ACTOR) are taken from it."""
    if not file_name.startswith("Resident"):
        return "scene dialogue"
    if any(names[index] == "ACTOR" for index, _, _ in line.subs):
        return "voiced world lines"
    return None


def build_ff7(chinese: dict, english: dict, mode: str, converter: PinyinConverter, font) -> Result:
    """``chinese`` and ``english`` map a file name to its .uasset bytes."""
    result = Result()
    for name, data in chinese.items():
        theirs = {line.key: line for line in ff7_text.parse(english[name]).lines} if name in english else {}
        asset, names = ff7_text.parse(data), ff7_text.names(data)
        changed = {}
        for number, line in enumerate(asset.lines):
            category = ff7_category(name, line, names)
            if category is None:
                result.skipped["interface, items, tutorials"] += 1
                continue
            if not has_hanzi(line.text):
                result.skipped["no Chinese text"] += 1
                continue
            match = theirs.get(line.key)
            translation = match.text if match and match.text != line.key else ""
            if not translation.strip():
                result.unmatched.append(f"{name}:{line.key}")
            changed[number] = compose(result, mode, converter, f"{name}:{line.key}", line.text, translation,
                                      newline="\r\n", fit=lambda s: wrap(s, font.width, MAX_ROW))
            result.lines[category] += 1
        if not changed:
            continue
        for number, text in changed.items():
            asset.lines[number].text = text
        data = ff7_text.build(asset)
        before = ff7_text.parse(chinese[name])
        for number, text in changed.items():
            before.lines[number].text = text
        after = ff7_text.parse(data)
        if (after.language, after.lines) != (before.language, before.lines):
            raise BuildError(f"Self-check failed after rebuilding {name}")
        result.files[name] = data
    if not result.files:
        raise BuildError("No subtitles found to convert.")
    return result


def plain_latin(text: str, font) -> str:
    """Drop accents the bitmap font cannot draw from the English rows."""
    return "".join(c if c in "\r\n" or font.has(c)
                   else "".join(p for p in unicodedata.normalize("NFKD", c) if font.has(p)) or c
                   for c in text)


class Hogwarts:
    game = GAMES["hogwarts"]

    def __init__(self, game_dir: Path, font_file: str | None):
        source = game_data.PakSource(game_dir / self.game.paks)
        self.chinese = source.read(game_data.HL_TEXT.format("zhCN"))
        self.english = source.read(game_data.HL_TEXT.format("enUS"))
        self.override = {}
        self.borrowed = []  # tone marks the Latin subtitle font leaves to the game's fallback font
        fallback = fonts.TrueTypeFont(source.read(game_data.HL_FALLBACK_FONT))
        if font_file:
            data = Path(font_file).expanduser().read_bytes()
            font = fonts.TrueTypeFont(data)
            missing = fonts.missing([font], fonts.TONE_VOWELS + "ABCabc")
            if missing:
                raise fonts.FontError(f"{font_file} lacks needed characters: {' '.join(missing)}")
            self.override = dict.fromkeys(game_data.HL_LATIN_FONTS, data)
            latin = [font]
            print(f"[INFO] Font override: {font_file}")
        else:
            latin = [fonts.TrueTypeFont(source.read(name)) for name in game_data.HL_LATIN_FONTS]
            self.borrowed = fonts.missing(latin, fonts.TONE_VOWELS)
        self.fonts = [fonts.Fallback(font, fallback) for font in latin]

    def build(self, mode, converter, include_books) -> Result:
        return build_hogwarts(self.chinese, self.english, mode, converter, include_books)

    def package(self, result: Result) -> dict:
        return {self.game.mod_files[0]: write_pak({**result.files, **self.override})}


class FF7Rebirth:
    game = GAMES["ff7rebirth"]

    def __init__(self, game_dir: Path, font_file: str | None):
        if font_file:
            raise BuildError("--font is not available for Final Fantasy VII Rebirth: its subtitle fonts "
                             "are pre-drawn bitmaps.")
        chinese, english = game_data.FF_TEXT.format("CN"), game_data.FF_TEXT.format("US")
        self.source = game_data.IoStoreSource(game_dir / self.game.paks,
                                              (chinese, english) + game_data.FF_FONTS)
        self.chinese = {n[len(chinese):]: self.source.read(n) for n in sorted(self.source.files)
                        if n.startswith(chinese) and n.endswith(".uasset")}
        if not self.chinese:
            raise BuildError("No Simplified Chinese text files found in the game containers.")
        self.english = {n: self.source.read(english + n) for n in self.chinese if english + n in self.source.files}
        self.fonts = [fonts.BitmapFont(self.source.read(n)) for n in game_data.FF_FONTS]

    def build(self, mode, converter, include_books) -> Result:
        english = {}
        for name, data in self.english.items():
            asset = ff7_text.parse(data)
            for line in asset.lines:
                line.text = plain_latin(line.text, self.fonts[0])
            english[name] = ff7_text.build(asset)
        return build_ff7(self.chinese, english, mode, converter, self.fonts[0])

    def package(self, result: Result) -> dict:
        prefix = game_data.FF_TEXT.format("CN")
        files = {prefix + name: (self.source.chunk_id(prefix + name), data)
                 for name, data in result.files.items()}
        utoc, ucas = write_container(self.game.mod_name, files)
        return dict(zip(self.game.mod_files, (ucas, utoc, write_pak({}))))


BUILDERS = {"hogwarts": Hogwarts, "ff7rebirth": FF7Rebirth}


def check_fonts(builder) -> None:
    missing = fonts.missing(builder.fonts, fonts.TONE_VOWELS)
    total = len(fonts.TONE_VOWELS)
    print(f"[OK] Subtitle font draws {total - len(missing)}/{total} Pinyin tone vowels")
    if missing:
        raise fonts.FontError(f"The subtitle font cannot draw: {' '.join(missing)}")
    if getattr(builder, "borrowed", None):
        print(f"[INFO] {' '.join(builder.borrowed)} come from the game's fallback font, so they look a little "
              "different. --font replaces the Latin font if that bothers you.")
    capitals = fonts.missing(builder.fonts, fonts.CAPITALS)
    if capitals:
        print(f"[INFO] No capital {' '.join(capitals)}: names starting with these stay lower case")


def print_stats(results: dict) -> None:
    first = next(iter(results.values()))
    for category, count in first.lines.items():
        print(f"       converted, {category}: {count:,}")
    for reason, count in first.skipped.items():
        print(f"       left vanilla, {reason}: {count:,}")
    print(f"       lines with no English counterpart: {len(first.unmatched):,}"
          + (f" (for example {', '.join(first.unmatched[:3])})" if first.unmatched else ""))
    for mode, result in results.items():
        print(f"       {MODE_LABELS[mode]}: {result.wrapped:,} long Pinyin lines wrapped, {result.tags:,} tags kept")
    usable = [i for i, (zh, en, _) in enumerate(first.samples) if en.strip() and 8 <= len(zh) <= 30]
    print("\nSamples:")
    for i in usable[::max(1, len(usable) // 10)][:10]:
        print(f"\n  {first.samples[i][0]!r}  |  {first.samples[i][1]!r}")
        for mode, result in results.items():
            print(f"    [{mode}] " + result.samples[i][2].replace("\r", "").replace("\n", "\n        "))


def parse_args(argv=None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build Pinyin subtitles for Hogwarts Legacy and "
                                                 "Final Fantasy VII Rebirth.")
    parser.add_argument("--game", choices=tuple(GAMES), required=True)
    parser.add_argument("--game-dir", help="game folder (found automatically in Steam libraries)")
    parser.add_argument("--mode", choices=(*MODES, "all"), default="1",
                        help="1 = Pinyin + English (default), 2 = Hanzi + Pinyin + English, "
                             "3 = Hanzi + Pinyin, all = build all three")
    parser.add_argument("--font", help="hogwarts only: replace the game's Latin font, which draws the Pinyin, "
                                       "with this .ttf/.otf (optional)")
    parser.add_argument("--output", default=str(SCRIPT_DIR / "dist"), help="folder for built files (default: dist)")
    parser.add_argument("--include-books", action="store_true",
                        help="hogwarts only: also convert letters, owl post and journal text")
    parser.add_argument("--dry-run", action="store_true", help="convert and check everything, write nothing")
    parser.add_argument("--stats", action="store_true", help="print details and sample lines")
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--install", action="store_true", help="install the built mode into the game folder")
    action.add_argument("--uninstall", action="store_true", help="remove the mod from the game folder")
    args = parser.parse_args(argv)
    if args.install and args.mode == "all":
        parser.error("--install needs one mode: 1, 2 or 3")
    if args.include_books and args.game != "hogwarts":
        parser.error("--include-books is only available for hogwarts")
    return args


def run(args: argparse.Namespace) -> None:
    game = GAMES[args.game]
    game_dir = installer.find_game_dir(game, args.game_dir)
    print(f"[INFO] {game.title}: {game_dir}", flush=True)
    if args.uninstall:
        if args.dry_run:
            print("[DRY RUN] Would remove the mod; nothing was changed.")
        else:
            installer.uninstall(game, game_dir)
        return

    started = time.time()
    builder = BUILDERS[args.game](game_dir, args.font)
    check_fonts(builder)
    converter = PinyinConverter(lambda char: not fonts.missing(builder.fonts, char))
    results = {}
    for mode in MODES if args.mode == "all" else (args.mode,):
        result = results[mode] = builder.build(mode, converter, args.include_books)
        visible = {c for c in result.chars if not c.isspace()}
        missing = fonts.missing(builder.fonts, visible)
        if missing:
            raise BuildError(f"The font cannot draw these Pinyin characters: {' '.join(missing)}")
        print(f"[OK] {MODE_LABELS[mode]}: {sum(result.lines.values()):,} lines in "
              f"{len(result.files)} files, 0 broken tags", flush=True)
    if args.game == "ff7rebirth":
        odd = fonts.missing(builder.fonts, {c for r in results.values() for c in r.english_chars
                                            if not c.isspace()})
        if odd:
            print(f"[WARN] English rows use characters the font lacks: {' '.join(odd)}")
    if args.stats:
        print_stats(results)
    if args.dry_run:
        for mode, result in results.items():
            builder.package(result)
        print(f"[DRY RUN] All checks passed in {time.time() - started:.1f} s; nothing was written.")
        return

    mods = {}
    for mode, result in results.items():
        mods = builder.package(result)
        output = Path(args.output).expanduser() / args.game / f"mode{mode}"
        output.mkdir(parents=True, exist_ok=True)
        for name, data in mods.items():
            (output / name).write_bytes(data)
        print(f"[DONE] {output} ({sum(map(len, mods.values())) / 1e6:.1f} MB)")

    if not args.install:
        print(f"Not installed. To install: {RUN_CMD} --game {args.game} --mode {next(iter(results))}")
        return
    installer.install(game, game_dir, mods)
    print(f"\n{MODE_LABELS[args.mode]} is installed.\n"
          "In the game, set the text / subtitle language to Simplified Chinese.\n"
          f"Switch:    {RUN_CMD} --game {args.game} --mode 2\n"
          f"Uninstall: {RUN_CMD} --game {args.game} --uninstall")


def main() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    try:
        run(parse_args())
    except PermissionError as error:
        installer.fail(f"No access to {error.filename}. Close the game and try again.")
    except (InstallError, BuildError, fonts.FontError, hl_bin.BinError, ff7_text.FF7TextError,
            *game_data.ERRORS, OSError) as error:
        installer.fail(error)


if __name__ == "__main__":
    main()
