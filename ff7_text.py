"""Final Fantasy VII Rebirth text assets (``EndTextResource`` in a cooked UE4 IoStore package).

After the package header the export holds: a two byte unversioned property header, the language
(FString), an int32 zero, the entry count, then for each entry: id (FString), text (FString), a
sub-entry count and (name-map index, name number, FString) per sub-entry, such as the speaker.
Only the export data is rebuilt; the package header is kept except for the export's size field.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass, field


class FF7TextError(Exception):
    pass


@dataclass
class Line:
    key: str
    text: str
    subs: list = field(default_factory=list)  # [(name index, name number, value)]


@dataclass
class Asset:
    header: bytes
    prefix: bytes
    language: str
    lines: list
    suffix: bytes = b""


def _read_string(data: bytes, at: int) -> tuple[str, int]:
    length = struct.unpack_from("<i", data, at)[0]
    at += 4
    size = -2 * length if length < 0 else length
    raw = data[at:at + size]
    if len(raw) != size:
        raise FF7TextError("truncated string")
    if not size:
        return "", at
    terminator = b"\0\0" if length < 0 else b"\0"
    if not raw.endswith(terminator):
        raise FF7TextError("string without terminator")
    return raw[:-len(terminator)].decode("utf-16-le" if length < 0 else "utf-8"), at + size


def _write_string(text: str) -> bytes:
    if not text:
        return struct.pack("<i", 0)
    if text.isascii():
        return struct.pack("<i", len(text) + 1) + text.encode() + b"\0"
    raw = (text + "\0").encode("utf-16-le")
    return struct.pack("<i", -(len(raw) // 2)) + raw


def _layout(data: bytes) -> tuple[int, int]:
    """Where the single export starts, and the offset of its size field in the export map."""
    if len(data) < 64:
        raise FF7TextError("too small for a package")
    export_map, bundles = struct.unpack_from("<2i", data, 0x2C)
    graph, graph_size = struct.unpack_from("<2i", data, 0x34)
    start = graph + graph_size
    if bundles - export_map != 72 or not 64 <= export_map < start <= len(data):
        raise FF7TextError("unexpected package layout (one export expected)")
    if struct.unpack_from("<Q", data, export_map + 8)[0] != len(data) - start:
        raise FF7TextError("export size does not match the file")
    return start, export_map + 8


def parse(data: bytes) -> Asset:
    start, _ = _layout(data)
    try:
        at = start + 2
        language, at = _read_string(data, at)
        zero, count = struct.unpack_from("<2i", data, at)
        at += 8
        if zero != 0 or count < 0:
            raise FF7TextError("this is not a text resource")
        prefix = data[start:start + 2]
        lines = []
        for _ in range(count):
            key, at = _read_string(data, at)
            text, at = _read_string(data, at)
            subs_count = struct.unpack_from("<i", data, at)[0]
            at += 4
            subs = []
            for _ in range(subs_count):
                index, number = struct.unpack_from("<2i", data, at)
                value, at = _read_string(data, at + 8)
                subs.append((index, number, value))
            lines.append(Line(key, text, subs))
    except (struct.error, UnicodeDecodeError) as error:
        raise FF7TextError(f"damaged text resource: {error}") from error
    return Asset(data[:start], prefix, language, lines, data[at:])


def build(asset: Asset) -> bytes:
    body = bytearray(asset.prefix)
    body += _write_string(asset.language) + struct.pack("<2i", 0, len(asset.lines))
    for line in asset.lines:
        body += _write_string(line.key) + _write_string(line.text) + struct.pack("<i", len(line.subs))
        for index, number, value in line.subs:
            body += struct.pack("<2i", index, number) + _write_string(value)
    body += asset.suffix
    header = bytearray(asset.header)
    size_field = struct.unpack_from("<i", header, 0x2C)[0] + 8
    struct.pack_into("<Q", header, size_field, len(body))
    return bytes(header) + bytes(body)


def names(data: bytes) -> list[str]:
    """The package name map (for the sub-entry keys, such as ACTOR)."""
    offset, size = struct.unpack_from("<2i", data, 0x18)
    out, at = [], offset
    while at < offset + size:
        high, low = data[at], data[at + 1]
        at += 2
        length = ((high & 0x7F) << 8) | low
        if high & 0x80:
            at += at & 1
            out.append(data[at:at + 2 * length].decode("utf-16-le"))
            at += 2 * length
        else:
            out.append(data[at:at + length].decode("latin-1"))
            at += length
    return out
