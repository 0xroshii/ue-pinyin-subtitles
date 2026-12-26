from __future__ import annotations

import pytest

from pinyin_text import PinyinConverter, expected_tags, stack, tags, wrap


@pytest.mark.parametrize("hanzi, pinyin", [
    ("你好，朋友。", "nǐhǎo, péngyǒu."),
    ("一场战斗", "yìchǎng zhàndòu"),
    ("不不不", "bù bù bù"),
    ("不得了啊", "bùdéliǎo a"),
    ("第五百一十七页", "dì wǔbǎi yīshíqī yè"),
    ("看一看", "kànyikàn"),
    ("扫帚", "sàozhou"),
    ("嗯，呣。", "en, m."),
    ("克劳德，走吧！", "Kèláodé, zǒu ba!"),
    ("霍格沃茨", "Huògéwòcí"),
])
def test_readings(converter, hanzi, pinyin):
    assert converter.convert(hanzi) == pinyin


@pytest.mark.parametrize("hanzi", [
    "<i>快看</i>", "你有$mv_psbl个。", "<color=yellow>【普通模式】</color>", "按<button=12>继续", "<count=3><count>个",
    "<>好", "第一行\r\n第二行", "<aspace=2>好",
])
def test_tags_variables_and_breaks_survive(converter, hanzi):
    out = converter.convert(hanzi)
    assert tags(out) == tags(hanzi)
    assert out.count("\r\n") == hanzi.count("\r\n")


def test_full_width_brackets_never_become_tags(converter):
    assert tags(converter.convert("＜沙漠＞和｛秘宝｝")) == []


def test_capitals_need_a_glyph():
    plain = PinyinConverter(lambda char: char < "\u0080")
    assert plain.convert("爱丽丝") == "àilìsī"
    assert plain.convert("克劳德") == "Kèláodé"


def test_text_without_hanzi_is_untouched(converter):
    assert converter.convert("......") == "......"


@pytest.mark.parametrize("mode, rows", [("1", "p|e"), ("2", "h|p|e"), ("3", "h|p")])
def test_stack(mode, rows):
    assert stack(mode, "h", "p", "e") == rows.replace("|", "\n")
    assert stack(mode, "h", "p", "  ").replace("\n", "|") == {"1": "p", "2": "h|p", "3": "h|p"}[mode]
    assert expected_tags(mode, "<i>h</i>", "<b>e</b>").count("<i>") == {"1": 1, "2": 2, "3": 2}[mode]


def test_wrap_keeps_tags_whole():
    text = "<color=a b>aaaa bbbb cccc dddd</color>"
    out = wrap(text, len, 10)
    assert "<color=a b>" in out and "\r\n" in out and tags(out) == tags(text)
    assert out.replace("\r\n", " ") == text
