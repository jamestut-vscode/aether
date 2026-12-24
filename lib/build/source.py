"""The source tree that is built: a worktree of work/vscode at one commit, its npm packages, and the compiled JavaScript.

It is separate from work/vscode, so a build neither needs a clean checkout there nor changes it.
"""

import json
import os
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import steps
from .targets import host

from maint.git import Git, MaintError

# These would change what npm and VSCode's build scripts do. CI, for example, removes the source maps from the app.
UNWANTED_ENVIRONMENT = re.compile(
    r"(npm_|VSCODE_|BUILD_|GITHUB_|ELECTRON_).*|CI|TF_BUILD|NODE_(ENV|OPTIONS|PATH)|GIT_(DIR|WORK_TREE|INDEX_FILE)", re.IGNORECASE)
# Folders with a package.json that are only for tests and development.
NOT_BUILT = re.compile(r"test/.*|\.vscode/.*|build/(rspack|vite)|remote/web|extensions/vscode-(api|colorize|colorize-perf)-tests|extensions/vscode-test-resolver")


class Tree:
    def __init__(self, source, commit, folder, natives, mangle=False):
        self.source, self.commit, self.mangle = source, commit, mangle
        self.folder = Path(folder)          # work/build
        self.path = self.folder / "vscode"  # packages are made beside it, that is where VSCode's build puts them
        self.git = Git(self.path)
        self.steps = steps.Steps(self.folder / "steps")
        self.natives = natives
        self.node = natives.download("node-" + host() + ("" if host().startswith("darwin") else "-gnu"))

    # ---- running programs

    def environment(self):
        env = {k: v for k, v in os.environ.items() if not UNWANTED_ENVIRONMENT.fullmatch(k)}
        env["PATH"] = str(self.natives.cache.unpack(self.node) / "bin") + os.pathsep + env.get("PATH", os.defpath)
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
        self.run(log, "npm", "run", "gulp", "--", *tasks)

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
             "import { dirs } from './build/npm/dirs.ts'; console.log(JSON.stringify(dirs))"],
            cwd=str(self.path), env=self.environment(), stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8")
        if listing.returncode:
            raise MaintError("cannot read build/npm/dirs.ts:\n" + listing.stderr)
        folders = [d for d in json.loads(listing.stdout) if not NOT_BUILT.fullmatch(d)]
        files = [self.path / folder / name for folder in folders for name in ("package.json", "package-lock.json", ".npmrc")]
        inputs = [host(), self.node.checksum, steps.code("source"), folders,
                  [f.read_text(encoding="utf-8") if f.exists() else None for f in files]]
        self.install_key = self.steps.run("npm packages", inputs, [self.path / f / "node_modules" for f in folders],
                                          lambda: self._install(folders), clean=False)

    def _install(self, folders):
        """What build/npm/postinstall.ts does, without the scripts of the packages.

        Those would compile the native modules, which come from natives.py. The build tools have their binaries in packages of their own.
        """
        def install(folder):
            log = "npm-" + (folder or "root").replace("/", "-")
            self.run(log, "npm", "ci", "--ignore-scripts", "--no-audit", "--no-fund", cwd=folder)
            package = json.loads((self.path / folder / "package.json").read_text(encoding="utf-8"))
            if folder and "postinstall" in package.get("scripts", {}):  # VSCode's own script, which removes unused files
                self.run(log + "-postinstall", "npm", "run", "postinstall", cwd=folder)
        with ThreadPoolExecutor(8) as pool:
            for job in [pool.submit(install, folder) for folder in folders]:
                job.result()
        # Servers have no Copilot runtime. VSCode's packaging downloads its package unless the folder is there.
        copilot = self.path / "remote" / "node_modules" / "@github"
        for old in copilot.glob("copilot-*-*64"):
            steps.remove(old)
        for system in ("darwin", "linux", "linuxmusl"):
            for arch in ("x64", "arm64"):
                (copilot / "copilot-{}-{}".format(system, arch)).mkdir(parents=True)

    # ---- JavaScript

    def compile(self, products):
        """Compile the sources and the extensions, and minify them for each product. This is the same for all targets."""
        inputs = [self.commit, self.install_key, steps.code("source")]
        out = lambda name: [self.path / name]
        core = lambda: self.gulp("compile", "compile-build-with-mangling" if self.mangle else "compile-build-without-mangling")
        with ThreadPoolExecutor(2) as pool:
            jobs = [pool.submit(self.steps.run, "compile", inputs + [self.mangle], out("out-build"), core),
                    pool.submit(self.steps.run, "extensions", inputs, out(".build/extensions"),
                                self._extensions)]
            keys = [job.result() for job in jobs]
        self.keys = {}
        for product in products:
            name = {"reh": "vscode-reh", "app": "vscode"}[product]
            self.keys[product] = self.steps.run("minify " + name, keys, out("out-{}-min".format(name)),
                                                lambda: self.gulp("minify-" + name, "minify-" + name))

    def _extensions(self):
        self.gulp("extensions", "compile-all-extensions")
        # The type checker of an extension may still be writing its cache while the extension is copied.
        for leftover in (self.path / ".build" / "extensions").glob("*/*.tsbuildinfo"):
            leftover.unlink()
