#!/usr/bin/env python3
"""Makes a stand-in game folder from extracted real files, so a full build runs without the game.

    python tests/make_fake_game.py hogwarts   <extracted>  <new game folder>
    python tests/make_fake_game.py ff7rebirth <extracted>  <new game folder> --ids <ids.json>

<extracted> holds files under their game paths (Phoenix/Content/... or End/Content/...).
The archives written here are uncompressed; the real ones use Oodle.
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from game_data import GAMES  # noqa: E402
from ue_iostore import write_container  # noqa: E402
from ue_pak import write_pak  # noqa: E402


def make(key: str, files: dict, folder: Path, ids: dict | None = None) -> Path:
    game = GAMES[key]
    paks = folder / game.paks
    paks.mkdir(parents=True, exist_ok=True)
    executable = folder / game.executables[0]
    executable.parent.mkdir(parents=True, exist_ok=True)
    executable.write_bytes(b"MZ fake")
    chunk = "pakchunk0-WindowsNoEditor"
    if not game.iostore:
        (paks / f"{chunk}.pak").write_bytes(write_pak(files))
        return folder
    chunks = {name: (bytes.fromhex((ids or {}).get(name) or hashlib.sha1(name.encode()).hexdigest()[:24]), data)
              for name, data in files.items()}
    utoc, ucas = write_container(chunk, chunks)
    (paks / f"{chunk}.utoc").write_bytes(utoc)
    (paks / f"{chunk}.ucas").write_bytes(ucas)
    (paks / f"{chunk}.pak").write_bytes(write_pak({}))
    return folder


def main() -> None:
    key, source, folder = sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3])
    ids = json.loads(Path(sys.argv[5]).read_text()) if sys.argv[4:5] == ["--ids"] else None
    project = GAMES[key].project
    files = {str(p.relative_to(source).as_posix()): p.read_bytes()
             for p in sorted((source / project).rglob("*")) if p.is_file()}
    make(key, files, folder, ids)
    print(f"{folder}: {len(files)} files")


if __name__ == "__main__":
    main()
