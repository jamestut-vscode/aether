"""The portable server: the musl server with the libraries it needs, for Linux systems whose own are too old or missing.

Everything native starts through "node", which is a script here. It runs the real binary, node.bin, with the loader in sysroot, and preload.js makes child processes use the script too.
The libraries come unchanged from the packages of Alpine Linux, see runtime/licenses.
"""

import os
import shutil
from pathlib import Path

from maint.git import MaintError

ROOT = Path(__file__).resolve().parents[2]
RUNTIME = ROOT / "runtime"
ARCH = {"x64": "x86_64", "arm64": "aarch64"}
# {package: the files it has}
LIBRARIES = {
    "musl": ["lib/ld-musl-{}.so.1"],
    "libgcc": ["usr/lib/libgcc_s.so.1"],
    "libstdc++": ["usr/lib/libstdc++.so.6"],
}


def downloads(natives, target):
    return {package: natives.download("alpine-{}-{}".format(package, target.arch)) for package in LIBRARIES}


def add(natives, target, folder):
    """Turn a musl server into a portable one."""
    folder = Path(folder)
    sysroot = folder / "sysroot"
    sysroot.mkdir()
    for package, download in downloads(natives, target).items():
        unpacked = natives.cache.unpack(download, strip=0)
        for name in LIBRARIES[package]:
            library = unpacked / name.format(ARCH[target.arch])
            if not library.exists():
                raise MaintError("{} has no {}".format(download.url, library.relative_to(unpacked)))
            real = library.resolve()  # libstdc++.so.6 is a link to the file with the full version
            shutil.copyfile(str(real), str(sysroot / real.name))
            os.chmod(str(sysroot / real.name), 0o755)
            if real.name != library.name:
                (sysroot / library.name).symlink_to(real.name)
    loader = "ld-musl-{}.so.1".format(ARCH[target.arch])
    for name in ("libc.musl-{}.so.1".format(ARCH[target.arch]), "loader"):
        (sysroot / name).symlink_to(loader)
    shutil.copytree(str(RUNTIME / "licenses"), str(sysroot / "licenses"))

    (folder / "node").rename(folder / "node.bin")
    shutil.copyfile(str(RUNTIME / "node-launcher.sh"), str(folder / "node"))
    os.chmod(str(folder / "node"), 0o755)
    (folder / "node_preload").mkdir()
    shutil.copyfile(str(RUNTIME / "preload.js"), str(folder / "node_preload" / "preload.js"))
