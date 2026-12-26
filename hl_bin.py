"""Hogwarts Legacy localisation tables (``SUB-zhCN.bin`` and friends, "AVAFDICT 2.0").

Header: the magic as UTF-16LE, then count, table offset, table size, blob offset, blob size (all
u64). Each table record is key offset (u64), key length (u32), value offset (u64), value length
(u32), relative to the blob. Keys and values are UTF-8 and packed back to back in table order.
"""
from __future__ import annotations

import struct

MAGIC = "AVAFDICT 2.0   \0".encode("utf-16-le")
HEADER = struct.Struct("<32s5Q")
RECORD = struct.Struct("<QIQI")


class BinError(Exception):
    pass


def parse(data: bytes) -> list[tuple[str, str]]:
    """``[(key, value), ...]`` in file order. Anything unexpected is refused."""
    if len(data) < HEADER.size or data[:32] != MAGIC:
        raise BinError("not a Hogwarts Legacy localisation file")
    _, count, table, table_size, blob, blob_size = HEADER.unpack_from(data)
    if (table != HEADER.size or table_size != RECORD.size * count or blob != table + table_size
            or blob + blob_size != len(data)):
        raise BinError("unexpected localisation file layout")
    entries, at = [], 0
    try:
        for index in range(count):
            key_at, key_size, value_at, value_size = RECORD.unpack_from(data, table + RECORD.size * index)
            if key_at != at or value_at != at + key_size or value_at + value_size > blob_size:
                raise BinError("unexpected localisation file layout")
            at = value_at + value_size
            entries.append((data[blob + key_at:blob + key_at + key_size].decode("utf-8"),
                            data[blob + value_at:blob + at].decode("utf-8")))
    except UnicodeDecodeError as error:
        raise BinError(f"damaged localisation file: {error}") from error
    if at != blob_size or len({key for key, _ in entries}) != len(entries):
        raise BinError("unexpected localisation file layout")
    return entries


def build(entries: list[tuple[str, str]]) -> bytes:
    table, blob = bytearray(), bytearray()
    for key, value in entries:
        raw_key, raw_value = key.encode("utf-8"), value.encode("utf-8")
        table += RECORD.pack(len(blob), len(raw_key), len(blob) + len(raw_key), len(raw_value))
        blob += raw_key + raw_value
    header = HEADER.pack(MAGIC, len(entries), HEADER.size, len(table), HEADER.size + len(table), len(blob))
    return header + bytes(table) + bytes(blob)
