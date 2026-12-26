"""The source tree that is built: a worktree of work/vscode at one commit, its npm packages, and the bundled JavaScript.

It is separate from work/vscode, so a build neither needs a clean checkout there nor changes it.
"""

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

from . import fetch, steps
from .targets import host

from maint.git import Git, MaintError

# These would change what npm, pnpm and VSCode's build scripts do. CI, for example, makes the JavaScript of the app refer to source maps on Microsoft's CDN.
UNWANTED_ENVIRONMENT = re.compile(
    r"(p?npm_|VSCODE_|BUILD_|GITHUB_|ELECTRON_).*|CI|TF_BUILD|NODE_(ENV|OPTIONS|PATH)|GIT_(DIR|WORK_TREE|INDEX_FILE)", re.IGNORECASE)


class Tree:
    def __init__(self, source, commit, folder, natives):
        self.source, self.commit = source, commit
        self.folder = Path(folder)          # work/build
        self.path = self.folder / "vscode"  # packages are made beside it, that is where VSCode's build puts them
        self.git = Git(self.path)
        self.steps = steps.Steps(self.folder / "steps")
        self.natives = natives
        self.node = natives.download("node-" + host() + ("" if host().startswith("darwin") else "-gnu"))
        self.pnpm = natives.download("pnpm-" + host())

    # ---- running programs

    def environment(self):
        env = {k: v for k, v in os.environ.items() if not UNWANTED_ENVIRONMENT.fullmatch(k)}
        cache = self.natives.cache
        env["PATH"] = os.pathsep.join([str(cache.unpack(self.node) / "bin"), str(cache.unpack(self.pnpm)), env.get("PATH", os.defpath)])
        for name in ("store", "cache", "state"):
            env["PNPM_CONFIG_{}_DIR".format(name.upper())] = str((cache.folder / "pnpm" / name).resolve())
        # Otherwise pnpm would download itself when VSCode wants another version.
        env["PNPM_CONFIG_PM_ON_FAIL"] = "error"
        env["PNPM_CONFIG_UPDATE_NOTIFIER"] = "false"
        env["BUILD_SOURCEVERSION"] = self.commit  # VSCode's scripts cannot read it from a worktree
        env["ELECTRON_SKIP_BINARY_DOWNLOAD"] = env["PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD"] = "1"
        return env

    def run(self, log, *command, cwd=""):
        """Run a program in the tree. Its output goes to a file in work/build/logs, and is shown when it fails."""
        log = self.folder / "logs" / (log + ".log")
        log.parent.mkdir(parents=True, exist_ok=True)
        with open(str(log), "w") as f:
            result = subprocess.run(command, cwd=str(self.path / cwd), env=self.environment(), stdin=subprocess.DEVNULL,
                                    stdout=f, stderr=subprocess.STDOUT)
        if result.returncode:
            text = log.read_text(encoding="utf-8", errors="replace")
            raise MaintError("{} failed in {}:\n{}\nThe full output is in {}".format(
                " ".join(command), self.path / cwd, text[-6000:].strip(), log))

    def gulp(self, log, *tasks):
        self.run(log, "pnpm", "run", "gulp", *tasks)

    # ---- the source

    def prepare(self):
        """Check out the commit, without anything that an earlier build left. The npm packages stay."""
        main = self.source.git
        if not (self.path / ".git").exists() or not self.git.ok("rev-parse", "HEAD"):
            steps.remove(self.path)
            self.folder.mkdir(parents=True, exist_ok=True)
            # Forced, because git may still remember a folder that was deleted.
            main("worktree", "add", "--quiet", "--force", "--detach", "--no-checkout", str(self.path), self.commit)
        done = self.folder / "steps" / "source.json"
        clean = done.exists() and json.loads(done.read_text(encoding="utf-8")) == self.commit
        steps.remove(done)
        self.git("reset", "--hard", "--quiet", self.commit)
        self._submodules()
        # Compiled files are ignored by git. They are kept as long as the commit stays the same.
        arguments = ["clean", "-ffdq"] if clean else ["clean", "-ffdxq", "-e", "node_modules"]
        for git in [self.git] + [Git(self.path / path) for path in self._modules().values()]:
            git("reset", "--hard", "--quiet")
            git(*arguments)
        done.parent.mkdir(parents=True, exist_ok=True)
        done.write_text(json.dumps(self.commit), encoding="utf-8")

    def _modules(self):
        """The submodules, as {name: path}."""
        lines = self.git("config", "--file", ".gitmodules", "--get-regexp", r"^submodule\..*\.path$", check=False).splitlines()
        return {key[len("submodule."):-len(".path")]: path for key, path in (line.split(" ", 1) for line in lines)}

    def _submodules(self):
        """Check out the submodules, from the copies in work/vscode when they have the commit."""
        common = Path(self.source.git("rev-parse", "--path-format=absolute", "--git-common-dir"))
        options = []
        for name, path in self._modules().items():
            commit = self.git("rev-parse", "HEAD:" + path)
            if (common / "modules" / name).is_dir() and Git(common / "modules" / name).commit(commit):
                options += ["-c", "submodule.{}.url={}".format(name, common / "modules" / name), "-c", "protocol.file.allow=always"]
        self.git(*options, "submodule", "--quiet", "update", "--init", "--force")

    # ---- npm packages

    def install(self):
        listing = subprocess.run(
            ["node", "--no-warnings", "--input-type=module", "-e",
             "import { dirs, separateRoots, npmExtensions } from './build/npm/dirs.ts';"
             "console.log(JSON.stringify([dirs, separateRoots, npmExtensions]))"],
            cwd=str(self.path), env=self.environment(), stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8")
        if listing.returncode:
            raise MaintError("cannot read build/npm/dirs.ts:\n" + listing.stderr)
        folders, roots, extensions = json.loads(listing.stdout)
        roots = [""] + roots
        files = [self.path / folder / "package.json" for folder in folders]
        files += [self.path / root / name for root in roots for name in ("pnpm-lock.yaml", "pnpm-workspace.yaml", ".pnpmfile.mjs")]
        files += [self.path / folder / name for folder in extensions for name in ("package.json", "package-lock.json", ".npmrc")]
        # The code of the pnpmfiles, and patches for packages.
        files += sorted(p for p in (self.path / "build" / "npm").rglob("*") if p.is_file())
        inputs = [host(), self.node.checksum, self.pnpm.checksum, steps.code("source"), folders, roots, extensions,
                  [(p.relative_to(self.path).as_posix(), p.read_text(encoding="utf-8") if p.exists() else None) for p in files]]
        self.install_key = self.steps.run("npm packages", inputs, [self.path / f / "node_modules" for f in roots + extensions],
                                          lambda: self._install(folders, roots, extensions), clean=False)

    def _install(self, folders, roots, extensions):
        """What build/npm/postinstall.ts does, without the scripts of the packages.

        Those would compile the native modules, which come from natives.py. The build tools have their binaries in packages of their own.
        """
        for folder in filter(None, folders):
            scripts = json.loads((self.path / folder / "package.json").read_text(encoding="utf-8")).get("scripts", {})
            found = {"preinstall", "install", "postinstall"} & set(scripts)
            if found:
                raise MaintError("{}/package.json now has the script {}, which the build does not run; find out whether it is needed".format(
                    folder, ", ".join(sorted(found))))
        # Nothing may be left of packages that are not used any more, or that npm installed.
        for folder, names, _ in os.walk(str(self.path)):
            if "node_modules" in names:
                steps.remove(Path(folder) / "node_modules")
            names[:] = [name for name in names if name not in ("node_modules", ".git")]
        self.git("reset", "--hard", "--quiet")  # VSCode has a node_modules folder among its test files
        log = lambda folder: "npm-" + (folder or "root").replace("/", "-")
        for root in roots:
            self.run(log(root), "pnpm", "install", "--frozen-lockfile", "--ignore-scripts", cwd=root)
        for folder in extensions:
            self.run(log(folder), "npm", "ci", "--ignore-scripts", "--no-audit", "--no-fund", cwd=folder)

    # ---- JavaScript

    def compile(self, products):
        """Check the types of the sources, compile the extensions, and bundle the sources for each product. This is the same for all targets.

        The steps run one after the other. Each uses several processors, and the bundles also write to the same folder.
        """
        inputs = [self.commit, self.install_key, steps.code("source")]
        self._electron_types()
        checked = self.steps.run("check types", inputs, [], lambda: self.run(
            "check-types", "node", "node_modules/@typescript/native/bin/tsc", "--project", "src/tsconfig.json", "--noEmit", "--pretty", "false"))
        extensions = self.steps.run("extensions", inputs, [self.path / ".build" / "extensions"], self._extensions)
        self.keys = {}
        for product in products:
            name = {"reh": "vscode-reh", "app": "vscode"}[product]
            self.keys[product] = self.steps.run("minify " + name, [checked, extensions], [self.path / "out-{}-min".format(name)],
                                                lambda: self.gulp("minify-" + name, "minify-" + name))

    def _electron_types(self):
        """Put the types of Electron where build/npm/electronTypes.ts does, which is a part of VSCode's postinstall script."""
        version = json.loads((self.path / "package.json").read_text(encoding="utf-8"))["nativeBuild"]["target"]
        checksums = (self.path / "build" / "checksums" / "electron.txt").read_text(encoding="utf-8")
        checksum = re.search(r"^([0-9a-f]{64}) \*electron\.d\.ts$", checksums, re.MULTILINE)
        if not checksum:
            raise MaintError("build/checksums/electron.txt has no electron.d.ts")
        types = self.natives.cache.get(fetch.Download(
            "https://github.com/electron/electron/releases/download/v{}/electron.d.ts".format(version), "sha256-" + checksum.group(1)))
        destination = self.path / ".build" / "typings" / "electron.d.ts"
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(str(types), str(destination))

    def _extensions(self):
        self.gulp("extensions", "compile-all-extensions")
        # The type checker of an extension may still be writing its cache while the extension is copied.
        for leftover in (self.path / ".build" / "extensions").glob("*/*.tsbuildinfo"):
            leftover.unlink()
