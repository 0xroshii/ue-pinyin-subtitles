"""Checks against files extracted from a real copy of the games. Set UE_PINYIN_REAL_DIR to a folder
holding HL/Phoenix/... and FF/End/... (see README); without it these tests are skipped."""
from __future__ import annotations

import os
from pathlib import Path

import pytest

import build_pinyin_subs as build
import ff7_text
import fonts
import game_data
import hl_bin
from pinyin_text import PinyinConverter, expected_tags, tags

REAL = os.environ.get("UE_PINYIN_REAL_DIR")
pytestmark = pytest.mark.skipif(not REAL, reason="UE_PINYIN_REAL_DIR is not set")


def real(path: str) -> Path:
    return Path(REAL) / path


@pytest.mark.parametrize("language", ["zhCN", "enUS", "zhTW"])
@pytest.mark.parametrize("table", ["SUB", "MAIN"])
def test_hl_tables_round_trip_byte_for_byte(table, language):
    data = real(f"HL/Phoenix/Content/Localization/WIN64/{table}-{language}.bin").read_bytes()
    assert hl_bin.build(hl_bin.parse(data)) == data


@pytest.mark.parametrize("language", ["CN", "US"])
def test_ff7_text_round_trips_byte_for_byte(language):
    paths = sorted(real(f"FF/End/Content/Text/{language}").glob("*.uasset"))
    assert len(paths) > 100
    for path in paths:
        assert ff7_text.build(ff7_text.parse(path.read_bytes())) == path.read_bytes(), path.name


def hl_font(path: str) -> fonts.TrueTypeFont:
    return fonts.TrueTypeFont(real("HL/" + path).read_bytes())


def hl_chain() -> list:
    fallback = hl_font(game_data.HL_FALLBACK_FONT)
    return [fonts.Fallback(hl_font(name), fallback) for name in game_data.HL_LATIN_FONTS]


def test_hl_fonts():
    assert not fonts.missing(hl_chain(), fonts.TONE_VOWELS + fonts.CAPITALS)
    for name in game_data.HL_LATIN_FONTS:
        assert fonts.missing([hl_font(name)], fonts.TONE_VOWELS) == sorted("ǎǐǒǔǖǘǚǜ")


def test_ff7_fonts():
    loaded = [fonts.BitmapFont(real("FF/" + name).read_bytes()) for name in game_data.FF_FONTS]
    assert not fonts.missing(loaded, fonts.TONE_VOWELS)
    assert fonts.missing(loaded, fonts.CAPITALS) == sorted(fonts.CAPITALS)


@pytest.mark.parametrize("mode", build.MODES)
def test_full_hogwarts_build(mode):
    chinese, english = (real("HL/" + game_data.HL_TEXT.format(x)).read_bytes() for x in ("zhCN", "enUS"))
    font = hl_chain()
    result = build.build_hogwarts(chinese, english, mode, PinyinConverter(lambda c: not fonts.missing(font, c)))
    assert result.lines["dialogue"] > 34_000 and not result.unmatched
    assert not fonts.missing(font, {c for c in result.chars if not c.isspace()})
    assert all(tags(out) == expected_tags(mode, zh, en) or out.startswith("[[") for zh, en, out in result.samples)


@pytest.mark.parametrize("mode", build.MODES)
def test_full_ff7_build(mode):
    chinese, english = ({p.name: p.read_bytes() for p in real(f"FF/End/Content/Text/{x}").glob("*.uasset")}
                        for x in ("CN", "US"))
    loaded = [fonts.BitmapFont(real("FF/" + name).read_bytes()) for name in game_data.FF_FONTS]
    converter = PinyinConverter(lambda char: not fonts.missing(loaded, char))
    result = build.build_ff7(chinese, english, mode, converter, loaded[0])
    assert result.lines["scene dialogue"] > 26_000 and result.lines["voiced world lines"] > 2_900
    assert not fonts.missing(loaded, {c for c in result.chars if not c.isspace()})
