from __future__ import annotations

import io
import json
from pathlib import Path

import pytest

import build_pinyin_subs as build
import ff7_text
import fonts
import game_data
import hl_bin
import installer
from conftest import FF_CHINESE, HL_CHINESE, HL_FONT_CHARS, make_ttf, snapshot
from game_data import GAMES
from ue_iostore import Container, write_container
from ue_pak import Pak, write_pak

HL_SUB = game_data.HL_TEXT.format("zhCN")
FF_SCENE = game_data.FF_TEXT.format("CN") + "1000-TEST_TxtRes.uasset"
FF_RESIDENT = game_data.FF_TEXT.format("CN") + "Resident_TxtRes.uasset"


def cli(game: str, folder: Path, *extra: str) -> None:
    build.run(build.parse_args(["--game", game, "--game-dir", str(folder), *extra]))


def mods(game: str, folder: Path) -> Path:
    return folder / GAMES[game].paks / "~mods"


def hl_installed(folder: Path) -> dict:
    return dict(hl_bin.parse(Pak(mods("hogwarts", folder) / "zz_PinyinSubtitles_P.pak").read(HL_SUB)))


def ff_installed(folder: Path, name: str) -> dict:
    container = Container(mods("ff7rebirth", folder) / "zz_PinyinSubtitles_P.utoc")
    return {line.key: line.text for line in ff7_text.parse(container.read(container.files[name])).lines}


@pytest.mark.parametrize("game", GAMES)
def test_install_switch_uninstall_restores_the_folder(game, make_game, tmp_path):
    folder = make_game(game)
    before = snapshot(folder)
    cli(game, folder, "--output", str(tmp_path / "dist"), "--install")
    first = snapshot(folder)
    assert all(first[name] == data for name, data in before.items()), "a game file changed"
    assert {Path(n).name for n in set(first) - set(before)} == {
        "~mods", "pinyin_subtitles.json", *GAMES[game].mod_files}
    cli(game, folder, "--output", str(tmp_path / "dist"), "--mode", "2", "--install")
    assert snapshot(folder) != first
    cli(game, folder, "--uninstall")
    assert snapshot(folder) == before
    cli(game, folder, "--uninstall")  # a second time does nothing
    assert snapshot(folder) == before


@pytest.mark.parametrize("game", GAMES)
def test_dry_run_writes_nothing(game, make_game, tmp_path):
    folder = make_game(game)
    before = snapshot(folder)
    cli(game, folder, "--mode", "all", "--dry-run", "--stats", "--output", str(tmp_path / "dist"))
    assert snapshot(folder) == before and not (tmp_path / "dist").exists()


@pytest.mark.parametrize("game", GAMES)
def test_other_mods_and_their_files_are_kept(game, make_game, tmp_path):
    folder = make_game(game)
    mods(game, folder).mkdir()
    (mods(game, folder) / "someone_P.pak").write_bytes(write_pak({"x/y.bin": b"z"}))
    (mods(game, folder) / "readme.txt").write_text("mine")
    before = snapshot(folder)
    cli(game, folder, "--output", str(tmp_path), "--install")
    cli(game, folder, "--uninstall")
    assert snapshot(folder) == before


def test_an_empty_mods_folder_that_was_there_stays(make_game, tmp_path):
    folder = make_game("hogwarts")
    mods("hogwarts", folder).mkdir()
    cli("hogwarts", folder, "--output", str(tmp_path), "--install")
    cli("hogwarts", folder, "--uninstall")
    assert mods("hogwarts", folder).is_dir()


@pytest.mark.parametrize("game", GAMES)
def test_foreign_file_with_our_name_is_refused(game, make_game, tmp_path):
    folder = make_game(game)
    mods(game, folder).mkdir()
    (mods(game, folder) / GAMES[game].mod_files[-1]).write_bytes(b"someone else's")
    before = snapshot(folder)
    with pytest.raises(installer.InstallError, match="not installed by this tool"):
        cli(game, folder, "--output", str(tmp_path), "--install")
    assert snapshot(folder) == before


def test_a_file_changed_after_install_is_kept(make_game, tmp_path, capsys):
    folder = make_game("hogwarts")
    cli("hogwarts", folder, "--output", str(tmp_path), "--install")
    ours = mods("hogwarts", folder) / "zz_PinyinSubtitles_P.pak"
    ours.write_bytes(b"replaced by hand")
    cli("hogwarts", folder, "--uninstall")
    assert ours.read_bytes() == b"replaced by hand"
    assert "Keeping" in capsys.readouterr().out


def test_interrupted_switch_can_still_be_uninstalled(make_game, tmp_path, monkeypatch):
    folder = make_game("ff7rebirth")
    before = snapshot(folder)
    cli("ff7rebirth", folder, "--output", str(tmp_path), "--install")
    real = installer._write
    count = []

    def failing(path, data):
        count.append(path)
        if len(count) == 3:  # record, .ucas, then stop
            raise OSError("disk full")
        real(path, data)

    monkeypatch.setattr(installer, "_write", failing)
    with pytest.raises(OSError):
        cli("ff7rebirth", folder, "--output", str(tmp_path), "--mode", "2", "--install")
    monkeypatch.setattr(installer, "_write", real)
    cli("ff7rebirth", folder, "--uninstall")
    assert snapshot(folder) == before


def test_running_game_is_refused(make_game, tmp_path, monkeypatch):
    folder = make_game("hogwarts")
    monkeypatch.setattr(installer, "game_is_running", lambda game: True)
    with pytest.raises(installer.InstallError, match="running"):
        cli("hogwarts", folder, "--output", str(tmp_path), "--install")


def test_conflicting_mod_is_reported(make_game, tmp_path, capsys):
    folder = make_game("ff7rebirth")
    mods("ff7rebirth", folder).mkdir()
    utoc, ucas = write_container("other_P", {FF_SCENE: (bytes(12), b"x")})
    (mods("ff7rebirth", folder) / "other_P.utoc").write_bytes(utoc)
    cli("ff7rebirth", folder, "--output", str(tmp_path), "--install")
    assert "other_P.utoc" in capsys.readouterr().out


@pytest.mark.parametrize("game", GAMES)
def test_game_is_found_on_an_sd_card_library(game, make_game, tmp_path, monkeypatch):
    card = tmp_path / "card"
    folder = make_game(game, card / "steamapps" / "common" / GAMES[game].folder)
    steam = tmp_path / "Steam"
    (steam / "steamapps").mkdir(parents=True)
    (steam / "steamapps" / "libraryfolders.vdf").write_text(f'"libraryfolders" {{ "1" {{ "path" "{card}" }} }}')
    monkeypatch.setattr(installer, "_steam_roots", lambda: [steam])
    assert installer.find_game_dir(GAMES[game], None) == folder


def test_hogwarts_lines(make_game, tmp_path):
    folder = make_game("hogwarts")
    cli("hogwarts", folder, "--output", str(tmp_path), "--install")
    out = hl_installed(folder)
    assert list(out) == [key for key, _ in HL_CHINESE]
    assert out["Ann_00001"] == "nǐhǎo, péngyǒu.\nHello, friend."
    assert out["Ann_00002"] == "[[我们走吧。]]wǒmen xiànzài jiù zǒu.\nWe are leaving now."
    assert out["Ann_00002-female"].startswith("[[我们走吧。]]") and out["Ann_00002-female"].endswith("leaving now.")
    assert out["Ann_00003"] == "<i>kuài kàn nà bǎ sàozhou!</i>\n<i>Look at that broom!</i>"
    assert out["Ann_00005"] == "méiyǒu Yīngwén de yíjùhuà." or "\n" not in out["Ann_00005"]
    assert out["Ann_00006"] == "……" and out["Note_Test"] == dict(HL_CHINESE)["Note_Test"]


def test_hogwarts_counts_and_books(make_game, converter):
    builder = build.Hogwarts(make_game("hogwarts"), None)
    result = builder.build("2", converter, False)
    assert result.lines == {"dialogue": 6} and result.unmatched == ["Ann_00005"]
    assert result.skipped == {"no Chinese text": 1, "books and letters (--include-books)": 1}
    assert builder.build("2", converter, True).lines["books and letters"] == 1


def test_ff7_lines(make_game, tmp_path):
    folder = make_game("ff7rebirth")
    cli("ff7rebirth", folder, "--output", str(tmp_path), "--install")
    scene = ff_installed(folder, FF_SCENE)
    assert scene["$A_0010"] == "Kèláodé, wǒmen zǒu ba!\r\nCloud, let's go!"
    assert scene["$A_0020"].count("<i>") == 2 and scene["$A_0020"].count("\r\n") == 3
    assert scene["$A_0030"].count("$mv_psbl") == 2
    assert scene["$A_0040"] == "$A_0040" and "\r\n" not in scene["$A_0050"]
    resident = ff_installed(folder, FF_RESIDENT)
    assert resident["$MENU_START"] == "开始游戏"
    assert resident["$FIELD_0010"].endswith("Lovely weather, garcon.")  # no ç glyph in the font
    ids = Container(mods("ff7rebirth", folder) / "zz_PinyinSubtitles_P.utoc")
    original = Container(folder / "End/Content/Paks/pakchunk0-WindowsNoEditor.utoc")
    assert all(ids.ids[ids.files[n]] == original.ids[original.files[n]] for n in ids.files)
    assert set(ids.files) == {FF_SCENE, FF_RESIDENT}
    assert Pak(mods("ff7rebirth", folder) / "zz_PinyinSubtitles_P.pak").entries == {}


def test_a_damaged_tag_stops_the_build(make_game, converter, monkeypatch):
    builder = build.Hogwarts(make_game("hogwarts"), None)
    monkeypatch.setattr(converter, "convert", lambda text: text.replace("<i>", ""))
    with pytest.raises(build.BuildError, match="Tags damaged"):
        builder.build("1", converter, False)


def test_newer_game_archive_wins(make_game):
    folder = make_game("hogwarts")
    newer = dict(HL_CHINESE, Ann_00001="再见。")
    (folder / "Phoenix/Content/Paks/pakchunk0-WindowsNoEditor_P.pak").write_bytes(
        write_pak({HL_SUB: hl_bin.build(list(newer.items()))}))
    assert dict(hl_bin.parse(build.Hogwarts(folder, None).chinese))["Ann_00001"] == "再见。"


def test_font_override(make_game, tmp_path):
    folder = make_game("hogwarts")
    good = tmp_path / "good.ttf"
    good.write_bytes(make_ttf(HL_FONT_CHARS))
    cli("hogwarts", folder, "--output", str(tmp_path), "--font", str(good), "--install")
    pak = Pak(mods("hogwarts", folder) / "zz_PinyinSubtitles_P.pak")
    assert all(pak.read(name) == good.read_bytes() for name in game_data.HL_LATIN_FONTS)
    bad = tmp_path / "bad.ttf"
    bad.write_bytes(make_ttf("abc"))
    with pytest.raises(fonts.FontError, match="lacks"):
        cli("hogwarts", folder, "--output", str(tmp_path), "--font", str(bad))


def test_borrowed_tone_marks_are_reported(make_game, tmp_path, capsys):
    cli("hogwarts", make_game("hogwarts"), "--dry-run")
    out = capsys.readouterr().out
    assert "25/25" in out and "ǎ ǐ ǒ ǔ" in out


def test_missing_tone_vowel_stops_the_build(make_game, tmp_path):
    folder = make_game("hogwarts")
    pak = folder / "Phoenix/Content/Paks/pakchunk0-WindowsNoEditor.pak"
    old = Pak(pak)
    files = {name: old.read(name) for name in old.entries}
    files[game_data.HL_FALLBACK_FONT] = make_ttf(HL_FONT_CHARS.replace("ǚ", ""))
    pak.write_bytes(write_pak(files))
    with pytest.raises(fonts.FontError, match="ǚ"):
        cli("hogwarts", folder, "--dry-run")


@pytest.mark.parametrize("args", [["--game", "ff7rebirth", "--include-books"],
                                  ["--game", "hogwarts", "--mode", "all", "--install"], []])
def test_bad_arguments(args):
    with pytest.raises(SystemExit):
        build.parse_args(args)


def test_ff7_has_no_font_option(make_game, tmp_path):
    with pytest.raises(build.BuildError, match="bitmap"):
        cli("ff7rebirth", make_game("ff7rebirth"), "--font", "x.ttf", "--dry-run")


def test_wrong_folder(tmp_path):
    with pytest.raises(installer.InstallError, match="Not a"):
        installer.find_game_dir(GAMES["hogwarts"], str(tmp_path))
