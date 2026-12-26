"""Glyph checks and widths for the fonts that draw the Chinese subtitles.

Hogwarts Legacy uses TrueType fonts (``.ufont``), checked by outline. Final Fantasy VII Rebirth
uses bitmap fonts (``EndFont``), checked by their glyph table.
"""
from __future__ import annotations

import io
import struct

import ff7_text

TONE_VOWELS = "āáǎàēéěèīíǐìōóǒòūúǔùǖǘǚǜü"
CAPITALS = TONE_VOWELS.upper()
GLYPH = struct.Struct("<I7H")  # code point, x, y, width, height, x offset, y offset, advance


class FontError(Exception):
    pass


class TrueTypeFont:
    def __init__(self, data: bytes):
        from fontTools.ttLib import TTFont, TTLibError

        try:
            self._font = TTFont(io.BytesIO(data), fontNumber=0)
            self._cmap = self._font.getBestCmap()
            self._glyphs = self._font.getGlyphSet()
            self._metrics = self._font["hmtx"]
            self.units = self._font["head"].unitsPerEm
        except (TTLibError, KeyError, AssertionError, struct.error) as error:
            raise FontError(f"not a usable font: {error}") from error
        self._drawn: dict[str, bool] = {}

    def draws(self, char: str) -> bool:
        """The character is mapped and its glyph has an outline."""
        if char not in self._drawn:
            from fontTools.pens.boundsPen import ControlBoundsPen

            name = self._cmap.get(ord(char))
            ok = name is not None
            if ok:
                pen = ControlBoundsPen(self._glyphs)
                self._glyphs[name].draw(pen)
                ok = pen.bounds is not None
            self._drawn[char] = ok
        return self._drawn[char]

    def width(self, text: str) -> float:
        total = 0
        for char in text:
            name = self._cmap.get(ord(char))
            total += self._metrics[name][0] if name else self.units
        return total / self.units


class BitmapFont:
    def __init__(self, data: bytes):
        try:
            at, _ = ff7_text._layout(data)
            while True:  # unversioned property header: fragments until the "last" bit
                fragment = struct.unpack_from("<H", data, at)[0]
                at += 2
                if fragment & 0x80:
                    raise FontError("unexpected font property header")
                if fragment & 0x100:
                    break
            removed, count = struct.unpack_from("<2i", data, at)
            at += 8
            if removed or not 0 < count <= (len(data) - at) // GLYPH.size:
                raise FontError("unexpected glyph table")
            self.glyphs = {}
            for i in range(count):
                code, *box = GLYPH.unpack_from(data, at + i * GLYPH.size)
                if code > 0x10FFFF:
                    raise FontError("unexpected glyph table")
                self.glyphs[chr(code)] = tuple(box)
        except (struct.error, ff7_text.FF7TextError) as error:
            raise FontError(f"damaged font: {error}") from error
        self._space = self.glyphs.get("一", (0, 0, 0, 0, 0, 0, 1))[6] or 1

    def draws(self, char: str) -> bool:
        box = self.glyphs.get(char)
        return box is not None and box[2] > 0 and box[3] > 0

    def has(self, char: str) -> bool:
        return char in self.glyphs

    def width(self, text: str) -> float:
        return sum(self.glyphs[c][6] if c in self.glyphs else self._space for c in text) / self._space


class Fallback:
    """A font backed by a second one for the characters it lacks."""

    def __init__(self, main, fallback):
        self.main, self.fallback = main, fallback

    def draws(self, char: str) -> bool:
        return self.main.draws(char) or self.fallback.draws(char)


def missing(fonts, chars) -> list[str]:
    """The characters that at least one of ``fonts`` cannot draw."""
    return sorted(c for c in set(chars) if not all(font.draws(c) for font in fonts))
