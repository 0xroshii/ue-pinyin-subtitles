"""Unreal Engine 4 IoStore containers (.utoc / .ucas): reading, and writing a plain override.

Encrypted containers are refused: this tool never asks for or uses a key.
"""
from __future__ import annotations

import hashlib
import struct
import zlib
from pathlib import Path

TOC_MAGIC = b"-==--==--==--==-"
COMPRESSED, ENCRYPTED, SIGNED, INDEXED = 1, 2, 4, 8
NONE = 0xFFFFFFFF


class IoStoreError(Exception):
    pass


class Container:
    """``path`` is the .utoc. ``toc`` and ``open_ucas`` allow reading from elsewhere."""

    def __init__(self, path, toc: bytes | None = None, open_ucas=None):
        self.path = Path(path)
        data = self.path.read_bytes() if toc is None else toc
        self._open = open_ucas or (lambda: open(self.path.with_suffix(".ucas"), "rb"))
        if data[:16] != TOC_MAGIC:
            raise IoStoreError(f"{self.path.name}: not a .utoc file")
        self.version = data[16]
        if self.version not in (2, 3):
            raise IoStoreError(f"{self.path.name}: unsupported TOC version {self.version}")
        (header, count, blocks, _entry_size, methods, method_length, self.block_size,
         directory_size, _partitions) = struct.unpack_from("<9I", data, 20)
        self.key_guid = data[64:80]
        self.flags = data[80]
        if self.flags & ENCRYPTED:
            raise IoStoreError(f"{self.path.name}: the container is encrypted; this tool does not use keys")
        at = header
        self.ids = [data[at + 12 * i:at + 12 * i + 12] for i in range(count)]
        at += 12 * count
        self.spans = [(int.from_bytes(data[at + 10 * i:at + 10 * i + 5], "big"),
                       int.from_bytes(data[at + 10 * i + 5:at + 10 * i + 10], "big")) for i in range(count)]
        at += 10 * count
        self._blocks = data[at:at + 12 * blocks]
        at += 12 * blocks
        self.methods = [data[at + i * method_length:at + (i + 1) * method_length].split(b"\0")[0].decode()
                        for i in range(methods)]
        at += methods * method_length
        if self.flags & SIGNED:
            size = struct.unpack_from("<i", data, at)[0]
            at += 4 + 2 * size + 20 * blocks
        self.files: dict[str, int] = {}
        if self.flags & INDEXED and directory_size:
            self._read_directory(data[at:at + directory_size])

    def _read_directory(self, data: bytes) -> None:
        at = 0

        def number() -> int:
            nonlocal at
            value = struct.unpack_from("<I", data, at)[0]
            at += 4
            return value

        def string() -> str:
            nonlocal at
            length = struct.unpack_from("<i", data, at)[0]
            at += 4
            size = -2 * length if length < 0 else length
            text = data[at:at + size].decode("utf-16-le" if length < 0 else "utf-8").rstrip("\0")
            at += size
            return text

        mount = string()
        folders = [[number() for _ in range(4)] for _ in range(number())]
        files = [[number() for _ in range(3)] for _ in range(number())]
        names = [string() for _ in range(number())]
        stack = [(0, mount)] if folders else []
        while stack:
            index, prefix = stack.pop()
            name, child, _sibling, file = folders[index]
            if name != NONE:
                prefix += names[name] + "/"
            while file != NONE:
                file_name, following, chunk = files[file]
                self.files[(prefix + names[file_name]).removeprefix("../../../")] = chunk
                file = following
            while child != NONE:
                stack.append((child, prefix))
                child = folders[child][2]

    def read(self, chunk: int, oodle=None) -> bytes:
        offset, length = self.spans[chunk]
        first, skip = divmod(offset, self.block_size)
        out = bytearray()
        with self._open() as ucas:
            block = first
            while len(out) < skip + length:
                raw = self._blocks[12 * block:12 * block + 12]
                if len(raw) != 12:
                    raise IoStoreError("damaged container: block out of range")
                at = int.from_bytes(raw[:5], "little")
                packed = int.from_bytes(raw[5:8], "little")
                size = int.from_bytes(raw[8:11], "little")
                codec = "" if raw[11] == 0 else self.methods[raw[11] - 1].lower()
                ucas.seek(at)
                data = ucas.read(packed)
                if len(data) != packed:
                    raise IoStoreError("damaged container: truncated .ucas")
                if not codec:
                    out += data
                elif codec == "zlib":
                    out += zlib.decompress(data)
                elif codec == "oodle" and oodle is not None:
                    out += oodle(data, size)
                else:
                    raise IoStoreError(f"{codec} compression is not available")
                block += 1
        return bytes(out[skip:skip + length])


def _string(text: str) -> bytes:
    if text.isascii():
        return struct.pack("<i", len(text) + 1) + text.encode() + b"\0"
    return struct.pack("<i", -(len(text) + 1)) + (text + "\0").encode("utf-16-le")


def _directory(names: list[str]) -> bytes:
    """The directory index for ``names`` (relative to ../../../), chunk ``i`` being ``names[i]``."""
    strings: list[str] = []
    table: dict[str, int] = {}

    def intern(text: str) -> int:
        if text not in table:
            table[text] = len(strings)
            strings.append(text)
        return table[text]

    folders = [[NONE, NONE, NONE, NONE]]  # name, first child, next sibling, first file
    where = {"": 0}
    files = []
    for chunk, name in enumerate(names):
        *parts, leaf = name.split("/")
        parent, path = 0, ""
        for part in parts:
            path += part + "/"
            if path not in where:
                where[path] = len(folders)
                folders.append([intern(part), NONE, folders[parent][1], NONE])
                folders[parent][1] = where[path]
            parent = where[path]
        files.append([intern(leaf), folders[parent][3], chunk])
        folders[parent][3] = len(files) - 1
    out = _string("../../../") + struct.pack("<i", len(folders))
    out += b"".join(struct.pack("<4I", *folder) for folder in folders)
    out += struct.pack("<i", len(files)) + b"".join(struct.pack("<3I", *file) for file in files)
    return out + struct.pack("<i", len(strings)) + b"".join(_string(text) for text in strings)


def write_container(name: str, files: dict[str, tuple[bytes, bytes]],
                    block_size: int = 0x10000) -> tuple[bytes, bytes]:
    """(.utoc, .ucas) holding ``{path: (12 byte chunk id, data)}``, uncompressed and unencrypted.

    The layout follows what ``retoc pack-raw`` writes (TOC version 2, no container header).
    """
    if not files:
        raise IoStoreError("nothing to pack")
    ucas, blocks, spans, ids, metas = bytearray(), bytearray(), bytearray(), bytearray(), bytearray()
    block_count = 0
    for chunk_id, data in files.values():
        if len(chunk_id) != 12:
            raise IoStoreError("chunk ids are 12 bytes")
        ids += chunk_id
        spans += (block_count * block_size).to_bytes(5, "big") + len(data).to_bytes(5, "big")
        for at in range(0, len(data), block_size):
            piece = data[at:at + block_size]
            blocks += len(ucas).to_bytes(5, "little") + len(piece).to_bytes(3, "little") * 2 + b"\0"
            ucas += piece + b"\0" * (-len(piece) % 16)
            block_count += 1
        metas += hashlib.sha1(data).digest().ljust(32, b"\0") + b"\0"
    directory = _directory(list(files))
    container_id = hashlib.sha1(name.lower().encode()).digest()[:8]
    header = TOC_MAGIC + struct.pack("<BBHIIIIIIIII", 2, 0, 0, 144, len(files), block_count, 12, 0, 32,
                                     block_size, len(directory), 1)
    header += container_id + b"\0" * 16 + struct.pack("<BBHIQ", INDEXED, 0, 0, 0, 0xFFFFFFFFFFFFFFFF)
    header = header.ljust(144, b"\0")
    return header + bytes(ids + spans + blocks) + directory + bytes(metas), bytes(ucas)
