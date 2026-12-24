"""Check a package: it is complete, all its native binaries are for its target, and the server works.

The server is started when this machine can run it. With --podman, a Linux server is started in a container from an image that is already there, which also works on a Mac. The portable server only needs /bin/sh, dirname and pwd in the image, the musl one also needs libstdc++.
"""

import argparse
import json
import os
import platform
import shutil
import subprocess
import tempfile
from pathlib import Path

from . import natives
from .portable import ARCH
from .targets import PACKAGES, host

from maint.git import MaintError, run_main

TEST = Path(__file__).with_name("server-test.cjs")
SERVER_FILES = ("bin/aether-server", "bin/launcher", "node", "node_modules", "extensions", "out/server-main.js",
                "out/server-launcher-main.js", "out/server-cli.js", "out/bootstrap-fork.js", "package.json", "product.json")
PORTABLE_FILES = ("node.bin", "node_preload/preload.js", "sysroot/loader", "sysroot/ld-musl-{arch}.so.1", "sysroot/libc.musl-{arch}.so.1",
                  "sysroot/libgcc_s.so.1", "sysroot/libstdc++.so.6", "sysroot/licenses/README")
EXECUTABLE = ("bin/aether-server", "bin/launcher", "node", "node.bin", "sysroot/loader")


def resources(package, folder):
    """The folder with product.json."""
    if package.product == "reh":
        return Path(folder)
    apps = list(Path(folder).glob("*.app"))
    if len(apps) != 1:
        raise MaintError("{} has {} apps instead of one".format(folder, len(apps)))
    return apps[0] / "Contents" / "Resources" / "app"


def check_files(package, folder, commit=None):
    base = resources(package, folder)
    if package.product == "reh":
        names = SERVER_FILES + (PORTABLE_FILES if package.portable else ())
        names = [name.format(arch=ARCH[package.target.arch]) for name in names]
    else:
        names = ["package.json", "product.json", "out/main.js", "node_modules.asar", "extensions"]
    problems = [name + " is missing" for name in names if not (base / name).exists()]  # also when it is a broken link
    if package.product == "reh":
        problems += [name + " is not executable" for name in names if name in EXECUTABLE and (base / name).exists()
                     and not os.access(str(base / name), os.X_OK)]
    if not problems and commit:
        actual = json.loads((base / "product.json").read_text(encoding="utf-8")).get("commit")
        if actual != commit:
            problems.append("product.json has the commit {} instead of {}".format(actual, commit))
    if problems:
        raise MaintError("{} is not a good package:\n  {}".format(folder, "\n  ".join(problems)))


def not_runnable(package):
    """Why this machine cannot start the package, or None."""
    target = package.target
    if package.product == "app":
        return "the app is only checked by its contents"
    if host() != "{}-{}".format(target.os, target.arch):
        return "this machine is {}".format(host())
    if target.os == "linux" and not package.portable:
        libc = "gnu" if platform.libc_ver()[0] == "glibc" else "musl"
        if libc != target.libc:
            return "it needs a system with {}".format({"gnu": "glibc", "musl": "musl"}[target.libc])
    return None


def report(package, result):
    if result.returncode:
        raise MaintError("the server {} does not work:\n{}".format(package.name, result.stdout.strip()))
    for line in result.stdout.splitlines():
        print("{}: {}".format(package.name, line), flush=True)


def run_server(package, folder):
    # An empty PATH shows that the server brings everything along. Only its scripts need dirname.
    with tempfile.TemporaryDirectory() as programs:
        os.symlink(shutil.which("dirname"), os.path.join(programs, "dirname"))
        folder = str(Path(folder).resolve())
        report(package, subprocess.run([folder + "/node", str(TEST), folder], env={"PATH": programs}, cwd=programs, stdin=subprocess.DEVNULL,
                                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8", errors="replace"))


def run_in_podman(package, folder, image):
    if package.target.os != "linux":
        raise MaintError("a container can only run the servers for Linux")
    try:
        works = subprocess.run(["podman", "info"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0
    except OSError:
        works = False
    if not works:
        raise MaintError("podman is not installed or not running, start it yourself or leave out --podman")
    report(package, subprocess.run(
        ["podman", "run", "--rm", "--init", "--pull=never", "--network=none", "--security-opt=label=disable",
         "--platform=linux/" + {"x64": "amd64", "arm64": "arm64"}[package.target.arch],
         "--volume={}:/server:ro".format(Path(folder).resolve()), "--volume={}:/test/{}:ro".format(TEST, TEST.name),
         image, "/server/node", "/test/" + TEST.name, "/server"],
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8", errors="replace"))


def verify(package, folder, modules, commit=None, image=None):
    """Raises when the package is wrong. modules is the natives.Natives that has built its binaries."""
    if not Path(folder).is_dir():
        raise MaintError("there is no {}".format(folder))
    check_files(package, folder, commit)
    modules.check(package.target, folder, package.product)
    reason = not_runnable(package)
    if image:
        run_in_podman(package, folder, image)
    elif reason:
        print("{}: not started, {}".format(package.name, reason), flush=True)
    else:
        run_server(package, folder)


def main():
    parser = argparse.ArgumentParser(prog="python3 -m lib.build.verify", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("package", choices=PACKAGES, metavar="package", help=", ".join(PACKAGES))
    parser.add_argument("folder", nargs="?", help="default: the one in work/out")
    parser.add_argument("--podman", metavar="IMAGE", help="start the server in a container")
    args = parser.parse_args()
    package = PACKAGES[args.package]
    verify(package, args.folder or natives.WORK / "out" / package.output, natives.Natives(), image=args.podman)


if __name__ == "__main__":
    run_main(main)
