from __future__ import annotations

import io
import struct

import pytest

import ff7_text
import fonts
import hl_bin
from conftest import ASCII, FF_CHINESE, HL_CHINESE, font_asset, make_ttf, text_asset
from ue_iostore import ENCRYPTED, Container, IoStoreError, write_container
from ue_pak import FOOTER, Pak, PakError, write_pak


def test_hl_round_trip():
    data = hl_bin.build(HL_CHINESE)
    assert data.startswith(hl_bin.MAGIC)
    assert hl_bin.parse(data) == HL_CHINESE
    assert hl_bin.build(hl_bin.parse(data)) == data


@pytest.mark.parametrize("damage", [lambda d: d[:-1], lambda d: d + b"x", lambda d: b"X" + d[1:], lambda d: d[:50]])
def test_hl_damage_is_refused(damage):
    with pytest.raises(hl_bin.BinError):
        hl_bin.parse(damage(hl_bin.build(HL_CHINESE)))


def test_ff7_text_round_trip():
    data = text_asset("CN", FF_CHINESE["1000-TEST_TxtRes.uasset"])
    asset = ff7_text.parse(data)
    assert asset.language == "CN" and [line.text for line in asset.lines][0] == "克劳德，我们走吧！"
    assert ff7_text.build(asset) == data
    assert ff7_text.names(data)[0] == "ACTOR"


def test_ff7_text_rebuild_updates_export_size():
    asset = ff7_text.parse(text_asset("CN", FF_CHINESE["1000-TEST_TxtRes.uasset"]))
    asset.lines[0].text = "kè " * 100
    again = ff7_text.parse(ff7_text.build(asset))  # parse checks the size field
    assert again.lines == asset.lines


def test_ff7_text_damage_is_refused():
    data = text_asset("CN", FF_CHINESE["1000-TEST_TxtRes.uasset"])
    with pytest.raises(ff7_text.FF7TextError):
        ff7_text.parse(data[:-3])


def test_pak_round_trip():
    files = {"Phoenix/Content/a.bin": b"one" * 1000, "Phoenix/Content/UI/字.ufont": b"two", "root.txt": b""}
    pak = Pak(io.BytesIO(write_pak(files)))
    assert set(pak.entries) == set(files)
    assert all(pak.read(name) == data for name, data in files.items())
    assert not pak.footer.encrypted_index and pak.footer.version == 11


def test_empty_companion_pak():
    assert Pak(io.BytesIO(write_pak({}))).entries == {}


def test_encrypted_pak_is_refused():
    data = bytearray(write_pak({"a": b"b"}))
    data[len(data) - FOOTER.size + 16] = 1
    with pytest.raises(PakError, match="encrypted"):
        Pak(io.BytesIO(bytes(data)))


def test_damaged_pak_is_refused():
    with pytest.raises(PakError):
        Pak(io.BytesIO(b"not a pak"))


def test_iostore_round_trip(tmp_path):
    files = {"End/Content/Text/CN/A.uasset": (bytes(range(12)), b"a" * 200_000),
             "End/Content/Text/CN/B.uasset": (bytes(12), b""),
             "End/Content/C.uasset": (b"\1" * 12, b"see")}
    utoc, ucas = write_container("mod", files)
    (tmp_path / "mod.utoc").write_bytes(utoc)
    (tmp_path / "mod.ucas").write_bytes(ucas)
    container = Container(tmp_path / "mod.utoc")
    assert set(container.files) == set(files)
    for name, (chunk_id, data) in files.items():
        assert container.read(container.files[name]) == data
        assert container.ids[container.files[name]] == chunk_id


def test_encrypted_container_is_refused(tmp_path):
    utoc = bytearray(write_container("mod", {"a": (bytes(12), b"b")})[0])
    utoc[80] |= ENCRYPTED
    with pytest.raises(IoStoreError, match="encrypted"):
        Container(tmp_path / "mod.utoc", toc=bytes(utoc))


def test_truetype_check_needs_an_outline():
    font = fonts.TrueTypeFont(make_ttf("abc", empty="ǚ"))
    assert font.draws("a") and not font.draws("ǚ") and not font.draws("ǜ")
    assert fonts.missing([font], "aǚǜ") == ["ǚ", "ǜ"]


def test_bitmap_font():
    font = fonts.BitmapFont(font_asset(ASCII + "ā一"))
    assert font.draws("ā") and not font.draws("á")
    assert font.width("ab") == 2
    with pytest.raises(fonts.FontError):
        data = bytearray(font_asset("a"))
        struct.pack_into("<i", data, len(data) - fonts.GLYPH.size - 4, 10_000)
        fonts.BitmapFont(bytes(data))
