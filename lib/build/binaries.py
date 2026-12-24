"""Find native binaries and read what they need: ELF, Mach-O and PE files, on disk or in an asar archive."""

import json
import os
import re
import struct
from collections import namedtuple

from .targets import MAX_VERSIONS

NATIVE_NAME = re.compile(r"\.(node|dylib|dll|exe|so(\.[0-9]+)*)$", re.IGNORECASE)
ELF_ARCHS = {62: "x64", 183: "arm64", 3: "ia32", 40: "arm"}
MACHO_ARCHS = {0x01000007: "x64", 0x0100000C: "arm64"}

# Libraries that are there on every supported system. The servers need libstdc++ and libgcc for Node.js anyway.
GNU_LIBRARIES = re.compile(r"(lib(c|m|dl|rt|util|pthread)\.so\.\d|ld-linux.*|libstdc\+\+\.so\.6|libgcc_s\.so\.1)$")
MUSL_LIBRARIES = re.compile(r"(libc\.so|libc\.musl-.*|libstdc\+\+\.so\.6|libgcc_s\.so\.1)$")
MACOS_LIBRARIES = re.compile(r"(/usr/lib/|/System/Library/)")

# os is None for a file that no target can use. archs has more than one entry for a universal Mach-O file.
# versions has the highest needed version of each symbol version set, or the oldest macOS.
Binary = namedtuple("Binary", "os archs libc needed versions signed")


class Malformed(Exception):
    pass


def _text(data, start):
    end = data.find(b"\0", start)
    if not 0 <= start < len(data) or end < 0:
        raise Malformed("bad string offset")
    return data[start:end].decode("utf-8", "replace")


def _read_elf(data):
    if data[4:6] != b"\x02\x01":  # only 64-bit little-endian ones are of interest
        return Binary("linux", ("other",), None, (), {}, False)
    arch = ELF_ARCHS.get(struct.unpack_from("<H", data, 18)[0], "other")
    offset, = struct.unpack_from("<Q", data, 32)
    size, count = struct.unpack_from("<HH", data, 54)
    loads, dynamic, interpreter = [], None, ""
    for i in range(count):
        kind, _, start, address, _, length = struct.unpack_from("<IIQQQQ", data, offset + i * size)
        if kind == 1:
            loads.append((address, start, length))
        elif kind == 2:
            dynamic = (start, length)
        elif kind == 3:
            interpreter = _text(data, start)

    def file_offset(address):
        for base, start, length in loads:
            if base <= address < base + length:
                return address - base + start
        raise Malformed("bad address")

    entries = []
    for at in range(dynamic[0], dynamic[0] + dynamic[1], 16) if dynamic else ():
        tag, value = struct.unpack_from("<qQ", data, at)
        if tag == 0:
            break
        entries.append((tag, value))
    tags = dict(entries)
    strings = file_offset(tags[5]) if 5 in tags else 0
    needed = tuple(_text(data, strings + value) for tag, value in entries if tag == 1)

    versions = {}
    at = file_offset(tags[0x6FFFFFFE]) if 0x6FFFFFFE in tags else None  # DT_VERNEED
    for _ in range(tags.get(0x6FFFFFFF, 0) if at is not None else 0):
        _, names, _, first, following = struct.unpack_from("<HHIII", data, at)
        name_at = at + first
        for _ in range(names):
            _, _, _, name, next_name = struct.unpack_from("<IHHII", data, name_at)
            family, _, number = _text(data, strings + name).partition("_")
            if re.match(r"\d+(\.\d+)*$", number):
                versions[family] = max(versions.get(family, ()), tuple(map(int, number.split("."))))
            name_at += next_name
        at += following

    libc = None  # a static binary runs with either
    if "ld-musl" in interpreter or any(n == "libc.so" or n.startswith("libc.musl-") for n in needed):
        libc = "musl"
    elif "ld-linux" in interpreter or "libc.so.6" in needed or "GLIBC" in versions:
        libc = "gnu"
    return Binary("linux", (arch,), libc, needed, versions, False)


def _read_macho(data, start=0):
    cpu, = struct.unpack_from("<I", data, start + 4)
    count, = struct.unpack_from("<I", data, start + 16)
    needed, versions, signed, at = [], {}, False, start + 32
    for _ in range(count):
        command, size = struct.unpack_from("<II", data, at)
        if size < 8:
            raise Malformed("bad load command")
        if command in (0x0C, 0x80000018, 0x8000001F):  # LC_LOAD_DYLIB, and the weak and re-exported variants
            needed.append(_text(data, at + struct.unpack_from("<I", data, at + 8)[0]))
        elif command in (0x32, 0x24):  # LC_BUILD_VERSION, LC_VERSION_MIN_MACOSX
            minimum, = struct.unpack_from("<I", data, at + (12 if command == 0x32 else 8))
            versions["macOS"] = (minimum >> 16, minimum >> 8 & 0xFF)
        elif command == 0x1D:  # LC_CODE_SIGNATURE
            signed = True
        at += size
    return Binary("darwin", (MACHO_ARCHS.get(cpu, "other"),), None, tuple(needed), versions, signed)


def _read_fat(data):
    count, = struct.unpack_from(">I", data, 4)
    slices = [_read_macho(data, struct.unpack_from(">I", data, 8 + i * 20 + 8)[0]) for i in range(count)]
    best = next((s for s in slices if s.archs == ("arm64",)), slices[0])
    return best._replace(archs=tuple(a for s in slices for a in s.archs))


def is_native(name, head):
    """Whether a file is a native binary, from its name and its first bytes."""
    return (head[:4] in (b"\x7fELF", b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe") or head[:8] == b"!<arch>\n"
            or head[:4] == b"\xca\xfe\xba\xbe" and head[4:7] == b"\0\0\0" and 0 < head[7] < 32  # else it is a Java class
            or head[:2] == b"MZ" and len(head) >= 64 or bool(NATIVE_NAME.search(name)))


def read(data):
    try:
        if data[:4] == b"\x7fELF":
            return _read_elf(data)
        if data[:4] == b"\xcf\xfa\xed\xfe":
            return _read_macho(data)
        if data[:4] == b"\xca\xfe\xba\xbe":
            return _read_fat(data)
    except (Malformed, struct.error, IndexError):
        pass  # a truncated or damaged file: no target can use it
    return Binary(None, (), None, (), {}, False)


def foreign(binary, target):
    """Why a binary is for another system than the target, or None."""
    if binary.os is None:
        return "is for Windows, damaged, or of an unknown kind"
    if binary.os != target.os:
        return "is for {}, not {}".format(binary.os, target.os)
    if target.arch not in binary.archs:
        return "is for {}, not {}".format("+".join(binary.archs), target.arch)
    if binary.libc and binary.libc != target.libc:
        return "needs {} libc, not {}".format(binary.libc, target.libc)
    return None


def problems(binary, target, limits=MAX_VERSIONS):
    """Everything that stops a binary from running on the target."""
    wrong = foreign(binary, target)
    if wrong:
        return [wrong]
    found = []
    # Alpine's libstdc++ has no symbol versions, and Node.js for musl needs a newer one than the modules do.
    for family, version in sorted(binary.versions.items()) if target.libc != "musl" else ():
        limit = limits.get(family)
        if limit and version > limit:
            found.append("needs {} {}, but {} is the limit".format(
                family, ".".join(map(str, version)), ".".join(map(str, limit))))
    known = {"darwin": MACOS_LIBRARIES}.get(target.os) or {"gnu": GNU_LIBRARIES, "musl": MUSL_LIBRARIES}[target.libc]
    found += ["needs the library " + name for name in binary.needed if not known.match(name)]
    if target.os == "darwin" and not binary.signed:
        found.append("has no code signature, which macOS requires on arm64")
    return found


def slim_elf(data):
    """An executable without symbols and debug information. On x64 its segments also ask for no more alignment than a page.

    WSL1 does not load a program with a larger alignment, which Node.js uses for huge pages. VSCode's own build changes that too.
    """
    data = bytearray(data)
    programs, sections = struct.unpack_from("<QQ", data, 32)
    program_count, section_size, section_count, names = struct.unpack_from("<HHHH", data, 56)
    end = 0
    for at in range(programs, programs + program_count * 56, 56):
        kind, _, offset, _, _, size = struct.unpack_from("<IIQQQQ", data, at)
        if kind == 1:
            end = max(end, offset + size)
            if ELF_ARCHS.get(struct.unpack_from("<H", data, 18)[0]) == "x64":
                struct.pack_into("<Q", data, at + 48, min(struct.unpack_from("<Q", data, at + 48)[0], 0x1000))
    headers = [bytes(data[at:at + section_size]) for at in range(sections, sections + section_count * section_size, section_size)]
    # Only the sections that are loaded stay. They come first, so the numbers by which they refer to each other stay right.
    kept = [h for i, h in enumerate(headers) if i == 0 or struct.unpack_from("<Q", h, 8)[0] & 2]
    if kept != headers[:len(kept)]:
        raise Malformed("the sections are in an unexpected order")
    name_table = bytearray(headers[names])
    start, length = struct.unpack_from("<QQ", name_table, 24)
    struct.pack_into("<Q", name_table, 24, end)
    result = data[:end] + data[start:start + length]
    result += bytes(-len(result) % 8)
    struct.pack_into("<Q", result, 40, len(result))
    struct.pack_into("<HH", result, 60, len(kept) + 1, len(kept))
    return bytes(result + b"".join(kept) + name_table)


def _asar_files(path):
    with open(path, "rb") as f:
        prefix = f.read(16)
        if len(prefix) < 16:
            raise Malformed("{} is not an asar archive".format(path))
        header_size, length = struct.unpack("<4xI4xI", prefix)
        try:
            header = json.loads(f.read(length).decode("utf-8"))
        except ValueError:
            raise Malformed("{} is not an asar archive".format(path))
        pending = [("", header)]
        while pending:
            name, entry = pending.pop()
            for child, value in entry.get("files", {}).items():
                pending.append((name + "/" + child if name else child, value))
            if "offset" in entry and not entry.get("unpacked"):
                f.seek(8 + header_size + int(entry["offset"]))
                head = f.read(min(64, entry["size"]))
                if is_native(name, head):
                    yield name, head + f.read(entry["size"] - len(head))


def find(folder):
    """Yield (path, contents, is executable) of the native binaries in a folder, and of those in its asar archives.

    Paths use slashes and are relative to the folder. Symbolic links are left out.
    """
    folder = str(folder)
    for directory, names, files in os.walk(folder):
        names.sort()
        for name in sorted(files):
            path = os.path.join(directory, name)
            relative = os.path.relpath(path, folder).replace(os.sep, "/")
            if os.path.islink(path) or not os.path.isfile(path):
                continue
            if name.endswith(".asar"):
                for inner, data in _asar_files(path):
                    yield relative + "/" + inner, data, True
                continue
            with open(path, "rb") as f:
                head = f.read(64)
                if is_native(name, head):
                    yield relative, head + f.read(), os.access(path, os.X_OK)
