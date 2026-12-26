"""Synthetic game data: made-up lines in the real formats, so tests need no game."""
from __future__ import annotations

import io
import struct
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import ff7_text  # noqa: E402
import fonts  # noqa: E402
import game_data  # noqa: E402
import hl_bin  # noqa: E402
import installer  # noqa: E402
from make_fake_game import make  # noqa: E402
from pinyin_text import PinyinConverter  # noqa: E402

HL_CHINESE = [
    ("Ann_00001", "你好，朋友。"),
    ("Ann_00002", "[[我们走吧。]]我们现在就走。"),
    ("Ann_00002-female", "[[我们走吧。]]我们这就走。"),
    ("Ann_00003", "<i>快看那把扫帚！</i>"),
    ("Ann_00004", "（笑）"),
    ("Ann_00005", "没有英文的一句话。"),
    ("Ann_00006", "……"),
    ("Note_Test", "亲爱的朋友：\n\n天气很好。"),
]
HL_ENGLISH = [
    ("Ann_00001", "Hello, friend."),
    ("Ann_00002", "[[Let's go.]] We are leaving now."),
    ("Ann_00003", "<i>Look at that broom!</i>"),
    ("Ann_00004", "(laughs)"),
    ("Ann_00006", "..."),
    ("Note_Test", "Dear friend,\n\nThe weather is fine."),
]
FF_NAMES = ["ACTOR", "Cloud"]
ACTOR = (0, 0, "Cloud")


def text_asset(language: str, lines: list) -> bytes:
    """A cooked package with one EndTextResource export. ``lines`` are (id, text, speakers)."""
    names = b"".join(struct.pack(">H", len(n)) + n.encode() for n in FF_NAMES)
    export_map = 64 + len(names)
    header = bytearray(64) + names + bytearray(72 + 8)
    struct.pack_into("<2i", header, 0x18, 64, len(names))
    struct.pack_into("<4i", header, 0x2C, export_map, export_map + 72, len(header), 0)
    asset = ff7_text.Asset(bytes(header), b"\0\x03", language,
                           [ff7_text.Line(key, text, list(subs)) for key, text, subs in lines])
    return ff7_text.build(asset)


def font_asset(chars: str) -> bytes:
    """A bitmap font package: two header fragments, then the glyph table."""
    body = bytearray(struct.pack("<2H2i", 0x0201, 0x0501, 0, len(chars)))
    for char in chars:
        body += fonts.GLYPH.pack(ord(char), 1, 1, 20, 20, 0, 0, 24)
    header = bytearray(64 + 72 + 8)
    struct.pack_into("<4i", header, 0x2C, 64, 64 + 72, len(header), 0)
    struct.pack_into("<Q", header, 64 + 8, len(body))
    return bytes(header) + bytes(body)


FF_CHINESE = {
    "1000-TEST_TxtRes.uasset": [
        ("$A_0010", "克劳德，我们走吧！", [ACTOR]),
        ("$A_0020", "<i>快看那边</i>\r\n有很多陆行鸟。", []),
        ("$A_0030", "你有$mv_psbl个魔晶石。", []),
        ("$A_0040", "$A_0040", []),
        ("$A_0050", "没有英文的一句话。", []),
    ],
    "Resident_TxtRes.uasset": [
        ("$MENU_START", "开始游戏", []),
        ("$FIELD_0010", "今天天气很好。", [ACTOR]),
    ],
}
FF_ENGLISH = {
    "1000-TEST_TxtRes.uasset": [
        ("$A_0010", "Cloud, let's go!", [ACTOR]),
        ("$A_0020", "<i>Look over there</i>\r\nso many chocobos.", []),
        ("$A_0030", "You have $mv_psbl materia.", []),
        ("$A_0040", "$A_0040", []),
        ("$A_0050", "", []),
    ],
    "Resident_TxtRes.uasset": [
        ("$MENU_START", "Start Game", []),
        ("$FIELD_0010", "Lovely weather, garçon.", [ACTOR]),
    ],
}
ASCII = "".join(map(chr, range(32, 127)))
BITMAP_CHARS = "".join(sorted(set(ASCII + fonts.TONE_VOWELS + "一" + "".join(
    text for lines in FF_CHINESE.values() for _, text, _ in lines))))


def make_ttf(chars: str, empty: str = "") -> bytes:
    """A tiny TrueType font; characters in ``empty`` are mapped but have no outline."""
    from fontTools.fontBuilder import FontBuilder
    from fontTools.pens.ttGlyphPen import TTGlyphPen

    def box(filled: bool):
        pen = TTGlyphPen(None)
        if filled:
            pen.moveTo((0, 0))
            pen.lineTo((0, 500))
            pen.lineTo((500, 500))
            pen.closePath()
        return pen.glyph()

    mapped = sorted({c for c in chars + empty if ord(c) > 32})
    order = [".notdef"] + [f"u{ord(c):04X}" for c in mapped]
    builder = FontBuilder(1000, isTTF=True)
    builder.setupGlyphOrder(order)
    builder.setupCharacterMap({ord(c): f"u{ord(c):04X}" for c in mapped})
    builder.setupGlyf({".notdef": box(False), **{f"u{ord(c):04X}": box(c not in empty) for c in mapped}})
    builder.setupHorizontalMetrics({name: (600, 0) for name in order})
    builder.setupHorizontalHeader()
    builder.setupNameTable({"familyName": "T", "styleName": "R"})
    builder.setupOS2()
    builder.setupPost()
    out = io.BytesIO()
    builder.save(out)
    return out.getvalue()


HL_FONT_CHARS = ASCII + fonts.TONE_VOWELS
# Like the game's Latin font: no third tone on i, o, u, ü; the fallback font has everything
HL_LATIN_CHARS = "".join(c for c in HL_FONT_CHARS if c not in "ǎǐǒǔǖǘǚǜ")


def hl_files() -> dict:
    return {game_data.HL_TEXT.format("zhCN"): hl_bin.build(HL_CHINESE),
            game_data.HL_TEXT.format("enUS"): hl_bin.build(HL_ENGLISH),
            **{name: make_ttf(HL_LATIN_CHARS) for name in game_data.HL_LATIN_FONTS},
            game_data.HL_FALLBACK_FONT: make_ttf(HL_FONT_CHARS)}


def ff_files() -> dict:
    files = {}
    for language, table in (("CN", FF_CHINESE), ("US", FF_ENGLISH)):
        for name, lines in table.items():
            files[game_data.FF_TEXT.format(language) + name] = text_asset(language, lines)
    files.update({name: font_asset(BITMAP_CHARS) for name in game_data.FF_FONTS})
    return files


FILES = {"hogwarts": hl_files, "ff7rebirth": ff_files}


@pytest.fixture(scope="session")
def converter() -> PinyinConverter:
    return PinyinConverter()


@pytest.fixture
def make_game(tmp_path):
    def build(key: str, where: Path | None = None) -> Path:
        folder = where or tmp_path / game_data.GAMES[key].folder
        return make(key, FILES[key](), folder)

    return build


@pytest.fixture(autouse=True)
def no_running_game(monkeypatch):
    monkeypatch.setattr(installer, "game_is_running", lambda game: False)


def snapshot(folder: Path) -> dict:
    """Every file (with its bytes) and folder below ``folder``."""
    return {str(p.relative_to(folder)): p.read_bytes() if p.is_file() else None
            for p in sorted(folder.rglob("*"))}
