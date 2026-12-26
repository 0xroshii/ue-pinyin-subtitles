"""Unreal Engine 4 .pak (version 11): reading the index and entries, and writing a plain override pak.

The writer makes uncompressed, unencrypted, unsigned paks only. Encrypted input is refused: this
tool never asks for or uses a key.
"""
from __future__ import annotations

import hashlib
import io
import struct
import zlib
from dataclasses import dataclass
from pathlib import Path

MAGIC = 0x5A6F12E1
VERSION = 11
FOOTER = struct.Struct("<16sBIIqq20s160s")  # guid, encrypted index, magic, version, offset, size, sha1, names
MOUNT = "../../../"


class PakError(Exception):
    pass


@dataclass
class Footer:
    version: int
    encrypted_index: bool
    key_guid: bytes
    index_offset: int
    index_size: int
    index_hash: bytes
    methods: list[str]


@dataclass
class Entry:
    offset: int
    size: int
    uncompressed: int
    method: int
    encrypted: bool


def read_footer(stream) -> Footer:
    stream.seek(0, io.SEEK_END)
    end = stream.tell()
    if end < FOOTER.size:
        raise PakError("too small to be a .pak")
    stream.seek(end - FOOTER.size)
    guid, encrypted, magic, version, offset, size, digest, names = FOOTER.unpack(stream.read(FOOTER.size))
    if magic != MAGIC:
        raise PakError("not an Unreal .pak (bad footer magic)")
    if version != VERSION:
        raise PakError(f"unsupported .pak version {version} (expected {VERSION})")
    methods = [names[i:i + 32].split(b"\0")[0].decode("ascii") for i in range(0, 160, 32)]
    return Footer(version, bool(encrypted), guid, offset, size, digest, [m for m in methods if m])


class _Cursor:
    def __init__(self, data: bytes):
        self.data, self.at = data, 0

    def take(self, fmt: str):
        values = struct.unpack_from("<" + fmt, self.data, self.at)
        self.at += struct.calcsize("<" + fmt)
        return values[0] if len(values) == 1 else values

    def raw(self, size: int) -> bytes:
        chunk = self.data[self.at:self.at + size]
        if size < 0 or len(chunk) != size:
            raise PakError("truncated index")
        self.at += size
        return chunk

    def string(self) -> str:
        length = self.take("i")
        if length < 0:
            return self.raw(-2 * length).decode("utf-16-le").rstrip("\0")
        return self.raw(length).decode("utf-8", errors="replace").rstrip("\0")


def _decode_entry(cursor: _Cursor) -> Entry:
    bits = cursor.take("I")
    if bits & 0x3F == 0x3F:
        cursor.take("I")
    blocks, encrypted = (bits >> 6) & 0xFFFF, bool(bits & (1 << 22))
    method = (bits >> 23) & 0x3F
    offset = cursor.take("I" if bits & (1 << 31) else "q")
    uncompressed = cursor.take("I" if bits & (1 << 30) else "q")
    size = uncompressed
    if method:
        size = cursor.take("I" if bits & (1 << 29) else "q")
    if blocks and (encrypted or blocks > 1):
        cursor.raw(4 * blocks)
    return Entry(offset, size, uncompressed, method, encrypted)


class Pak:
    """The file list of a .pak and access to its entries. ``source`` is a path or a binary stream."""

    def __init__(self, source):
        self.path = None if hasattr(source, "read") else Path(source)
        self._stream = source if self.path is None else None
        stream = self._open()
        try:
            self.footer = read_footer(stream)
            if self.footer.encrypted_index:
                raise PakError(f"{self.path}: the index is encrypted; this tool does not use keys")
            self.entries: dict[str, Entry] = {}
            self.mount = ""
            self._read_index(stream)
        finally:
            self._close(stream)

    def _open(self):
        return self._stream if self.path is None else open(self.path, "rb")

    def _close(self, stream) -> None:
        if self.path is not None:
            stream.close()

    def _read_index(self, stream) -> None:
        stream.seek(self.footer.index_offset)
        index = stream.read(self.footer.index_size)
        if hashlib.sha1(index).digest() != self.footer.index_hash:
            raise PakError("damaged .pak: index checksum mismatch")
        cursor = _Cursor(index)
        self.mount = cursor.string()
        count, _seed = cursor.take("iQ")
        if cursor.take("i"):  # path hash index
            cursor.take("qq"), cursor.raw(20)
        if not cursor.take("i"):
            raise PakError(".pak has no directory index, so its files cannot be named")
        offset, size = cursor.take("qq")
        cursor.raw(20)
        encoded = cursor.raw(cursor.take("i"))
        plain = []
        for _ in range(cursor.take("i")):
            plain.append(self._record(cursor))
        stream.seek(offset)
        directories = _Cursor(stream.read(size))
        for _ in range(directories.take("i")):
            folder = directories.string()
            for _ in range(directories.take("i")):
                name = directories.string()
                location = directories.take("i")
                if location == -0x80000000:  # deleted entry
                    continue
                if location >= 0:
                    entry = _decode_entry(_Cursor(encoded[location:]))
                else:
                    entry = plain[-location - 1]
                full = self.mount + ("" if folder == "/" else folder) + name
                self.entries[full.removeprefix(MOUNT)] = entry
        if len(self.entries) > count:
            raise PakError("damaged .pak index")

    @staticmethod
    def _record(cursor: _Cursor) -> Entry:
        """An entry as stored in front of the file data (and for entries that cannot be encoded)."""
        offset, size, uncompressed, method = cursor.take("qqqI")
        cursor.raw(20)
        if method:
            cursor.raw(16 * cursor.take("i"))
        flags, _block = cursor.take("BI")
        return Entry(offset, size, uncompressed, method, bool(flags & 1))

    def read(self, name: str, oodle=None) -> bytes:
        entry = self.entries[name]
        if entry.encrypted:
            raise PakError(f"{name} is encrypted; this tool does not use keys")
        stream = self._open()
        try:
            stream.seek(entry.offset)
            head = stream.read(64 * 1024 + 16 * (entry.uncompressed // 0x4000 + 2))
            cursor = _Cursor(head)
            _, size, uncompressed, method = cursor.take("qqqI")
            cursor.raw(20)
            blocks = [cursor.take("qq") for _ in range(cursor.take("i"))] if method else []
            flags, block_size = cursor.take("BI")
            if flags & 1:
                raise PakError(f"{name} is encrypted; this tool does not use keys")
            if not method:
                stream.seek(entry.offset + cursor.at)
                data = stream.read(size)
                if len(data) != uncompressed:
                    raise PakError(f"{name}: truncated")
                return data
            codec = self.footer.methods[method - 1].lower()
            out = bytearray()
            for start, end in blocks:
                stream.seek(entry.offset + start)
                chunk = stream.read(end - start)
                expected = min(block_size, uncompressed - len(out))
                if codec == "zlib":
                    out += zlib.decompress(chunk)
                elif codec == "oodle" and oodle is not None:
                    out += oodle(chunk, expected)
                else:
                    raise PakError(f"{name} uses {codec} compression, which is not available")
            if len(out) != uncompressed:
                raise PakError(f"{name}: wrong size after decompression")
            return bytes(out)
        finally:
            self._close(stream)


def _string(text: str) -> bytes:
    if text.isascii():
        return struct.pack("<i", len(text) + 1) + text.encode() + b"\0"
    return struct.pack("<i", -(len(text) + 1)) + (text + "\0").encode("utf-16-le")


def path_hash(name: str, seed: int) -> int:
    """FNV-64 over the lower-cased UTF-16 path, as the engine's v11 path hash index uses."""
    value = (0xCBF29CE484222325 + seed) & 0xFFFFFFFFFFFFFFFF
    for byte in name.lower().encode("utf-16-le"):
        value = ((value ^ byte) * 0x00000100000001B3) & 0xFFFFFFFFFFFFFFFF
    return value


def write_pak(files: dict[str, bytes], seed: int = 0) -> bytes:
    """A version 11 pak holding ``{"Project/Content/...": data}``, uncompressed and unencrypted.

    With no files it is the empty companion .pak that makes the game mount a .utoc/.ucas pair.
    """
    body, encoded, offsets = bytearray(), bytearray(), {}
    for name, data in files.items():
        if name.startswith("/") or "\\" in name or ".." in name.split("/"):
            raise PakError(f"bad path: {name}")
        offset = len(body)
        offsets[name] = len(encoded)
        body += struct.pack("<qqqI", 0, len(data), len(data), 0) + hashlib.sha1(data).digest()
        body += struct.pack("<BI", 0, 0) + data
        big = offset > 0xFFFFFFFF
        encoded += struct.pack("<I", (0 if big else 1 << 31) | (1 << 30) | (1 << 29))
        encoded += struct.pack("<q" if big else "<I", offset) + struct.pack("<I", len(data))

    hashes = struct.pack("<i", len(files))
    for name in files:
        hashes += struct.pack("<Qi", path_hash(name, seed), offsets[name])
    hashes += struct.pack("<i", 0)

    folders: dict[str, dict[str, int]] = {"/": {}}
    for name in files:
        parts = name.split("/")
        for depth in range(1, len(parts)):
            folders.setdefault("/".join(parts[:depth]) + "/", {})
        folders["/".join(parts[:-1]) + "/" if len(parts) > 1 else "/"][parts[-1]] = offsets[name]
    directory = struct.pack("<i", len(folders))
    for folder in sorted(folders):
        directory += _string(folder) + struct.pack("<i", len(folders[folder]))
        for leaf, location in sorted(folders[folder].items()):
            directory += _string(leaf) + struct.pack("<i", location)

    index_offset = len(body)
    head = _string(MOUNT) + struct.pack("<iQ", len(files), seed)
    primary_size = len(head) + (4 + 16 + 20) * 2 + 4 + len(encoded) + 4
    hash_at = index_offset + primary_size
    directory_at = hash_at + len(hashes)
    primary = head
    primary += struct.pack("<iqq", 1, hash_at, len(hashes)) + hashlib.sha1(hashes).digest()
    primary += struct.pack("<iqq", 1, directory_at, len(directory)) + hashlib.sha1(directory).digest()
    primary += struct.pack("<i", len(encoded)) + encoded + struct.pack("<i", 0)
    assert len(primary) == primary_size
    footer = FOOTER.pack(b"\0" * 16, 0, MAGIC, VERSION, index_offset, len(primary),
                         hashlib.sha1(primary).digest(), b"\0" * 160)
    return bytes(body) + primary + hashes + directory + footer
