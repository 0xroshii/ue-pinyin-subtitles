"""Reads the few files the builder needs from the player's own game. Nothing is written here."""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from ue_iostore import Container, IoStoreError
from ue_pak import Pak, PakError

HL_TEXT = "Phoenix/Content/Localization/WIN64/SUB-{}.bin"
# The subtitle widget uses the composite font UI_FNT_Body. In Simplified Chinese it draws U+3000-U+9FFF
# with UI_TTF_SimplifiedChinese and everything else, so all Pinyin and English, with the default Latin
# typeface. A character missing there comes from the composite's fallback typeface.
HL_LATIN_FONTS = tuple(f"Phoenix/Content/UI/Fonts/UI_TTF_{name}.ufont"
                       for name in ("HybridMedium", "HybridMediumItalic"))
HL_FALLBACK_FONT = "Phoenix/Content/UI/Fonts/UI_TTF_AscenderUni.ufont"
FF_TEXT = "End/Content/Text/{}/"
FF_FONTS = tuple(f"End/Content/Menu/Resident/Font/CN/SystemFont{size}.uasset"
                 for size in ("Normal", "Small", "Large", "Normal4K", "Small4K", "Large4K"))


class DataError(Exception):
    pass


@dataclass(frozen=True)
class Game:
    key: str
    title: str
    folder: str
    app_id: int
    project: str
    executables: tuple
    mod_name: str  # file name (without extension) of the override in ~mods
    iostore: bool

    @property
    def paks(self) -> str:
        return f"{self.project}/Content/Paks"

    @property
    def mod_files(self) -> tuple:
        """In the order they are written: the .pak last, because it makes the game mount the rest."""
        suffixes = (".ucas", ".utoc", ".pak") if self.iostore else (".pak",)
        return tuple(self.mod_name + suffix for suffix in suffixes)


GAMES = {
    "hogwarts": Game("hogwarts", "Hogwarts Legacy", "Hogwarts Legacy", 990080, "Phoenix",
                     ("Phoenix/Binaries/Win64/HogwartsLegacy.exe", "HogwartsLegacy.exe"),
                     "zz_PinyinSubtitles_P", False),
    "ff7rebirth": Game("ff7rebirth", "Final Fantasy VII Rebirth", "FINAL FANTASY VII REBIRTH", 2909400,
                       "End", ("End/Binaries/Win64/ff7rebirth_.exe", "ff7rebirth.exe"),
                       "zz_PinyinSubtitles_P", True),
}


def oodle_decompressor():
    try:
        import ooz
    except ImportError as error:
        raise DataError("The Oodle decoder (pyooz) is not installed. Run steamos.sh or windows.bat, or:\n"
                        "  pip install --require-hashes --only-binary :all: -r requirements-oodle.txt") from error

    def decompress(data: bytes, size: int) -> bytes:
        try:
            out = ooz.decompress(data, size)
        except Exception as error:  # the extension raises plain Exception types
            raise DataError(f"Oodle decompression failed: {error}") from error
        if len(out) != size:
            raise DataError("Oodle decompression returned the wrong size")
        return bytes(out)

    return decompress


def _oodle_on_demand():
    loaded = []

    def decompress(data: bytes, size: int) -> bytes:
        if not loaded:
            loaded.append(oodle_decompressor())
        return loaded[0](data, size)

    return decompress


def _priority(path: Path) -> tuple:
    """Which of the game's own archives wins: patch (_P) files, then the chunk number."""
    number = re.search(r"pakchunk(\d+)", path.name)
    return (path.stem.endswith("_P"), int(number.group(1)) if number else -1, path.name)


class PakSource:
    """The game's own .pak files (not the ones in ~mods or other subfolders)."""

    def __init__(self, paks_dir: Path):
        self.files: dict[str, Pak] = {}
        self.oodle = _oodle_on_demand()
        for path in sorted(paks_dir.glob("*.pak"), key=_priority):
            pak = Pak(path)
            self.files.update({name: pak for name in pak.entries})

    def read(self, name: str) -> bytes:
        if name not in self.files:
            raise DataError(f"Not found in the game archives: {name}\n"
                            "A game update may have changed the layout.")
        return self.files[name].read(name, self.oodle)


class IoStoreSource:
    """The game's own .utoc/.ucas containers, keeping only the files under ``wanted`` prefixes."""

    def __init__(self, paks_dir: Path, wanted: tuple):
        self.files: dict[str, tuple] = {}
        self.oodle = _oodle_on_demand()
        for path in sorted(paks_dir.glob("*.utoc"), key=_priority):
            if path.name == "global.utoc":
                continue
            container = Container(path)
            self.files.update({name: (container, chunk) for name, chunk in container.files.items()
                               if name.startswith(wanted)})

    def read(self, name: str) -> bytes:
        if name not in self.files:
            raise DataError(f"Not found in the game containers: {name}\n"
                            "A game update may have changed the layout.")
        container, chunk = self.files[name]
        return container.read(chunk, self.oodle)

    def chunk_id(self, name: str) -> bytes:
        container, chunk = self.files[name]
        return container.ids[chunk]


ERRORS = (DataError, PakError, IoStoreError)
