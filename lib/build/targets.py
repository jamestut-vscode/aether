"""The systems Aether is built for."""

import platform
import sys
from collections import namedtuple

from maint.git import MaintError

# libc is None on macOS. zig is the name of the target for the Zig compiler, with the oldest system it has to run on.
Target = namedtuple("Target", "name os arch libc zig")

TARGETS = {t.name: t for t in (
    Target("darwin-arm64", "darwin", "arm64", None, "aarch64-macos.12.0"),
    Target("linux-x64-gnu", "linux", "x64", "gnu", "x86_64-linux-gnu.2.28"),
    Target("linux-arm64-gnu", "linux", "arm64", "gnu", "aarch64-linux-gnu.2.28"),
    Target("linux-x64-musl", "linux", "x64", "musl", "x86_64-linux-musl"),
    Target("linux-arm64-musl", "linux", "arm64", "musl", "aarch64-linux-musl"),
)}

# The app is only built for this one. Every target has a remote server (REH); the portable ones use the musl natives.
APP_TARGET = "darwin-arm64"
PRODUCTS = ("reh", "app")

# The oldest systems VSCode supports.
MAX_VERSIONS = {"GLIBC": (2, 28), "GLIBCXX": (3, 4, 25), "CXXABI": (1, 3, 11), "macOS": (12, 0)}
# Node.js itself needs a newer macOS than the app does.
MAX_VERSIONS_NODE = dict(MAX_VERSIONS, macOS=(13, 5))


def host():
    """The machine this runs on, as <os>-<arch>."""
    system = {"darwin": "darwin", "linux": "linux"}.get(sys.platform)
    arch = {"arm64": "arm64", "aarch64": "arm64", "x86_64": "x64"}.get(platform.machine())
    if not system or not arch or (system, arch) == ("darwin", "x64"):
        raise MaintError("building on {} {} is not supported".format(sys.platform, platform.machine()))
    return "{}-{}".format(system, arch)
