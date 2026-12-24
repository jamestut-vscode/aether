"""Make a .tar.xz of a package. The same package always gives the same archive."""

import lzma
import os
import re
import tarfile
from pathlib import Path

SUFFIX = ".tar.xz"
# What macOS adds to folders that someone has looked at.
LEFT_OUT = re.compile(r"\.DS_Store|\._.*")


def create(folder, archive, date):
    """The archive has one folder with the name of the package. date is the time of all its files."""
    folder, archive = Path(folder), Path(archive)

    def entry(info):
        if LEFT_OUT.fullmatch(os.path.basename(info.name)):
            return None
        info.uid = info.gid = 0
        info.uname = info.gname = ""
        info.mtime = date
        if not info.issym():
            info.mode = 0o755 if info.isdir() or info.mode & 0o100 else 0o644
        return info

    part = archive.with_name(archive.name + ".part")
    with lzma.open(str(part), "wb") as compressed, tarfile.open(fileobj=compressed, mode="w|") as tar:
        tar.add(str(folder), folder.name, filter=entry)  # sorted by name
    os.replace(str(part), str(archive))
