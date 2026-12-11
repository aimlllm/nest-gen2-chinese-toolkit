# SPDX-License-Identifier: GPL-3.0-only
# Modified Python port, 2026-12-10; see third_party/unfr0zen/NOTICE.md.
"""Strict JFFS2 CRC inspection and version-ordered, allowlisted file reads."""

from collections import Counter, defaultdict
import struct
import zlib

BLOCK = 128 << 10
INODE, DIRENT = 0xE002, 0xE001


def crc(data):
    return zlib.crc32(data, 0xFFFFFFFF) ^ 0xFFFFFFFF


def u32(data, at):
    return struct.unpack_from("<I", data, at)[0]


class Filesystem:
    def __init__(self, data):
        self.nodes = defaultdict(list)
        self.dirents = {}
        self.counts = Counter()
        self.errors = []
        for block in range(0, len(data), BLOCK):
            self.scan(memoryview(data)[block:block + BLOCK], block)

    def scan(self, data, base):
        at = 0
        while at + 12 <= len(data):
            if data[at:at + 4] == b"\xff" * 4 or data[at:at + 4] == b"\0" * 4:
                at += 4
                continue
            magic, kind, total, header_crc = struct.unpack_from("<HHII", data, at)
            if magic != 0x1985:
                self.errors.append({"offset": base + at, "error": "unexpected_bytes"})
                at += 4
                continue
            # JFFS2 may clear NODE_ACCURATE (0x2000) when obsoleting a node.
            header = bytearray(data[at:at + 8])
            struct.pack_into("<H", header, 2, kind | 0x2000)
            if crc(header) != header_crc or total < 12 or at + total > len(data):
                self.errors.append({"offset": base + at, "error": "header_crc_or_length"})
                at += 4
                continue
            node = data[at:at + total]
            self.counts[f"type_{kind:04x}"] += 1
            if not kind & 0x2000:
                self.counts["obsolete_nodes"] += 1
            elif kind == INODE:
                self.inode(node, base + at)
            elif kind == DIRENT:
                self.dirent(node, base + at)
            elif kind not in (0x2003, 0x2004, 0x2006):
                self.errors.append({"offset": base + at, "error": "unsupported_node_type"})
            at += (total + 3) & ~3

    def inode(self, node, at):
        if len(node) < 68 or crc(node[:60]) != u32(node, 64):
            self.errors.append({"offset": at, "error": "inode_crc_or_length"})
            return
        payload = node[68:68 + u32(node, 48)]
        if len(payload) != u32(node, 48) or crc(payload) != u32(node, 60):
            self.errors.append({"offset": at, "error": "data_crc_or_length"})
            return
        self.nodes[u32(node, 12)].append((u32(node, 16), u32(node, 44),
                                        u32(node, 28), u32(node, 52), node[56], payload))

    def dirent(self, node, at):
        if len(node) < 40 or crc(node[:32]) != u32(node, 32):
            self.errors.append({"offset": at, "error": "dirent_crc_or_length"})
            return
        name = bytes(node[40:40 + node[28]])
        if len(name) != node[28] or crc(name) != u32(node, 36):
            self.errors.append({"offset": at, "error": "name_crc_or_length"})
            return
        key, version, ino = (u32(node, 12), name), u32(node, 16), u32(node, 20)
        if key not in self.dirents or self.dirents[key][0] <= version:
            self.dirents[key] = version, ino

    def read(self, path):
        ino = 1
        for part in path.split("/"):
            if not part or part in (".", ".."):
                raise ValueError("Only normalized relative file paths are accepted")
            ino = self.dirents.get((ino, part.encode()), (0, 0))[1]
            if not ino:
                raise ValueError(f"Missing allowlisted file: {path}")
        return self.contents(ino)

    def contents(self, ino):
        nodes = sorted(self.nodes.get(ino, []), key=lambda node: node[0])
        if not nodes:
            raise ValueError("Named file has no valid data nodes")
        content, covered = bytearray(), bytearray()
        for _, offset, size, dsize, compression, payload in nodes:
            if max(offset + dsize, size) > 16 << 20:
                raise ValueError("Allowlisted asset exceeds inspection limit")
            if compression == 0:
                chunk = bytes(payload)
            elif compression == 1:
                chunk = bytes(dsize)
            elif compression == 6:
                try:
                    chunk = zlib.decompress(payload)
                except zlib.error as error:
                    raise ValueError("Invalid compressed JFFS2 target data") from error
            else:
                raise ValueError(f"Unsupported target compression: {compression}")
            if len(chunk) != dsize:
                raise ValueError("JFFS2 decompressed length mismatch")
            end = offset + dsize
            if end > len(content):
                content.extend(bytes(end - len(content)))
                covered.extend(bytes(end - len(covered)))
            content[offset:end] = chunk
            covered[offset:end] = b"\x01" * dsize
            del content[size:]
            del covered[size:]
        size = nodes[-1][2]
        if len(content) != size or len(covered) != size or not all(covered):
            raise ValueError("Missing JFFS2 fragments; refusing zero-filled success")
        return bytes(content)
