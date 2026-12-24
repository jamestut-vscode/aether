"""Make the packages in work/out from a compiled source tree."""

import shutil
from pathlib import Path

from . import archive, portable, steps, verify
from .natives import ROOT

SELF_SIGN = ROOT / "assets" / "macos-self-sign.command"


class Packager:
    def __init__(self, tree, natives, output):
        self.tree, self.natives, self.output = tree, natives, Path(output)

    def make(self, package):
        """Make and verify a package. Returns the key of what it was made from."""
        files = [p for p in sorted((ROOT / "runtime").rglob("*")) if p.is_file()] if package.portable else []
        files += [verify.TEST] + [SELF_SIGN] * (package.product == "app")
        records = sorted((self.natives.output / package.target.name / "records").glob("*.json"))
        inputs = [package, self.tree.keys[package.product], self.natives.config,
                  steps.code("package", "portable", "verify", "natives", "binaries"),
                  [(p.name, p.read_text(encoding="utf-8")) for p in files + records]]
        return self.tree.steps.run("package " + package.name, inputs, [self.output / package.output], lambda: self._make(package))

    def _make(self, package):
        # A package is only moved to its place when it is complete and has passed the checks.
        folder = self.tree.folder / package.output
        steps.remove(folder)
        steps.remove(self.output / (package.output + archive.SUFFIX))  # it is of the old package
        if package.product == "app":
            self._app(package, folder)
        else:
            self._server(package, folder)
        verify.verify(package, folder, self.natives, self.tree.commit)
        self.output.mkdir(parents=True, exist_ok=True)
        folder.rename(self.output / package.output)

    def _server(self, package, folder):
        gulp = "alpine-" + package.target.arch if package.target.libc == "musl" else package.gulp
        # VSCode's build takes Node.js from here, and would otherwise download it, for musl from a Docker image.
        node = self.tree.path / ".build" / "node" / ("v" + self.natives.config["nodeVersion"]) / gulp
        steps.remove(node)
        node.mkdir(parents=True)
        shutil.copy2(str(self.natives.output / package.target.name / "node"), str(node / "node"))
        made = self.tree.folder / ("aether-reh-" + gulp)
        steps.remove(made)
        self.tree.gulp("package-" + package.name, "package-vscode-reh-" + gulp)
        if made != folder:
            made.rename(folder)
        self.natives.place(package.target, folder)
        if package.portable:
            portable.add(self.natives, package.target, folder)

    def _app(self, package, folder):
        # Most packages end up in an archive, so the native modules have to be there before.
        self.natives.place(package.target, self.tree.path, "app")
        self.tree.gulp("package-" + package.name, "package-vscode-" + package.gulp)
        # The extensions were compiled earlier, without their native modules.
        for item in self.natives.items(package.target, ("app",)):
            for file in item.files if item.folder else ():
                name = Path(item.folder, "node_modules", item.name, file)
                destination = verify.resources(package, folder) / name
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(str(self.tree.path / name), str(destination))
        shutil.copy2(str(SELF_SIGN), str(folder / SELF_SIGN.name))
