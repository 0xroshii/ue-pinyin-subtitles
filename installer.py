"""Finds the games on Windows and Linux, and installs / uninstalls the mod.

The mod lives in <game>/<project>/Content/Paks/~mods/, which the game loads on top of its own
archives. No game file is opened for writing. A small record file lists what was added, so
uninstalling removes exactly that and nothing else.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
from pathlib import Path

from game_data import Game
from ue_iostore import Container, IoStoreError
from ue_pak import Pak, PakError

IS_WINDOWS = os.name == "nt"
RUN_CMD = "windows.bat" if IS_WINDOWS else "./steamos.sh"
MODS = "~mods"
RECORD = "pinyin_subtitles.json"
LINUX_STEAM_ROOTS = ("~/.local/share/Steam", "~/.steam/steam",
                     "~/.var/app/com.valvesoftware.Steam/.local/share/Steam")


class InstallError(Exception):
    pass


def is_game_dir(game: Game, path: Path) -> bool:
    return (path / game.paks).is_dir() and any((path / exe).is_file() for exe in game.executables)


def steam_libraries(root: Path) -> list[Path]:
    """A Steam folder plus every extra library (other drives, SD cards) it knows about."""
    libraries = [root]
    vdf = root / "steamapps" / "libraryfolders.vdf"
    if vdf.is_file():
        text = vdf.read_text(encoding="utf-8", errors="replace")
        libraries += [Path(p.replace("\\\\", "\\")) for p in re.findall(r'"path"\s+"([^"]+)"', text)]
    return libraries


def _steam_roots() -> list[Path]:
    if not IS_WINDOWS:
        return [Path(root).expanduser() for root in LINUX_STEAM_ROOTS]
    roots = [Path(r"C:\Program Files (x86)\Steam")]
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
            roots.insert(0, Path(winreg.QueryValueEx(key, "SteamPath")[0]))
    except OSError:
        pass
    return roots


def find_game_dir(game: Game, given: str | None) -> Path:
    if given:
        path = Path(given).expanduser().resolve()
        if is_game_dir(game, path):
            return path
        raise InstallError(f"Not a {game.title} folder (no {game.paks} + {game.executables[0]}): {path}")
    for root in _steam_roots():
        for library in steam_libraries(root):
            path = library / "steamapps" / "common" / game.folder
            if is_game_dir(game, path):
                return path
    raise InstallError(f"Could not find {game.title}.\n"
                       f'Pass its folder: {RUN_CMD} --game {game.key} --game-dir "<path to>/{game.folder}"')


def game_is_running(game: Game) -> bool:
    """Linux only; on Windows a running game locks the files and the copy itself fails."""
    wanted = {Path(exe).name.lower().encode() for exe in game.executables}
    for cmdline in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            program = cmdline.read_bytes().split(b"\0")[0]
        except OSError:
            continue
        if re.split(rb"[\\/]", program)[-1].lower() in wanted:
            return True
    return False


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _write(path: Path, data: bytes) -> None:
    temporary = path.with_name(path.name + ".new")
    try:
        temporary.write_bytes(data)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _read_record(mods: Path) -> dict:
    try:
        record = json.loads((mods / RECORD).read_text(encoding="utf-8"))
        return {"files": dict(record["files"]), "created_folder": bool(record["created_folder"])}
    except FileNotFoundError:
        return {"files": {}, "created_folder": False}
    except (ValueError, KeyError, TypeError) as error:
        raise InstallError(f"Damaged install record: {mods / RECORD}") from error


def conflicts(game: Game, mods: Path, names: set) -> list[str]:
    """Other mods in ~mods that replace one of the same game files."""
    found = []
    for path in sorted(mods.rglob("*")):
        if path.name in game.mod_files or path.suffix not in (".pak", ".utoc"):
            continue
        try:
            inside = Pak(path).entries if path.suffix == ".pak" else Container(path).files
        except (PakError, IoStoreError, OSError, ValueError, IndexError, KeyError):
            continue
        if names & set(inside):
            found.append(path.name)
    return found


def mod_contents(game: Game, files: dict) -> set:
    """The game paths our own built files replace."""
    import io

    if game.iostore:
        return set(Container(Path(game.mod_files[1]), toc=files[game.mod_files[1]]).files)
    return set(Pak(io.BytesIO(files[game.mod_files[0]])).entries)


def install(game: Game, game_dir: Path, files: dict) -> None:
    if game_is_running(game):
        raise InstallError(f"{game.title} is running. Close it and run this again.")
    mods = game_dir / game.paks / MODS
    record = _read_record(mods)
    for name in game.mod_files:
        path = mods / name
        if path.exists() and (name not in record["files"]
                              or _sha256(path.read_bytes()) not in record["files"][name]):
            raise InstallError(f"{path} was not installed by this tool; not touching it.")
    if not mods.is_dir():
        mods.mkdir()
        record["created_folder"] = True
    others = conflicts(game, mods, mod_contents(game, files))
    if others:
        print(f"[WARN] These mods replace the same files; only one of them will win: {', '.join(others)}")

    # The record goes first, listing old and new content, so an interrupted install or switch
    # can still be uninstalled cleanly.
    for name in game.mod_files:
        current = mods / name
        kept = [_sha256(current.read_bytes())] if current.is_file() else []
        record["files"][name] = kept + [_sha256(files[name])]
    _write(mods / RECORD, json.dumps(record, indent=2).encode())
    for name in game.mod_files:
        _write(mods / name, files[name])
        print(f"[ACTIVE] Installed {mods / name}")


def uninstall(game: Game, game_dir: Path) -> None:
    if game_is_running(game):
        raise InstallError(f"{game.title} is running. Close it and run this again.")
    mods = game_dir / game.paks / MODS
    record = _read_record(mods)
    if not record["files"]:
        print(f"[OK] Nothing to remove: the mod is not installed in {game_dir}")
        return
    for name in reversed(game.mod_files):
        path = mods / name
        if not path.is_file():
            continue
        if _sha256(path.read_bytes()) in record["files"].get(name, []):
            path.unlink()
            print(f"[OK] Removed {path}")
        else:
            print(f"[OK] Keeping {path}: it was changed after this tool installed it")
    (mods / RECORD).unlink()
    if record["created_folder"] and not any(mods.iterdir()):
        mods.rmdir()
    print("[DONE] The mod is removed. Game files were never changed.")


def fail(message: object) -> None:
    sys.exit(f"[ERROR] {message}")
