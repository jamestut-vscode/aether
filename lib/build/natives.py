#!/usr/bin/env python3
"""Get the native modules for a target, put them into a package, and check a package for wrong ones.

natives/natives.json says where each native module comes from. The results are in work/natives/<target>:
  node                      the Node.js binary for the server
  modules/<package>/...     the files of each native module
Before anything is compiled, the versions are compared with VSCode's lockfiles, and all downloads are fetched and checked.

After an upgrade of VSCode, the message about the lockfiles has the new versions and checksums for natives.json. For a module with a recipe in natives/recipes, compare the recipe with the new binding.gyp. Then run natives/load-test.cjs with the new modules.
"""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from collections import namedtuple
from concurrent.futures import ThreadPoolExecutor
from fnmatch import fnmatchcase
from pathlib import Path

from . import binaries, fetch
from .targets import APP_TARGET, MAX_VERSIONS, MAX_VERSIONS_NODE, PRODUCTS, TARGETS, host

from maint.git import MaintError, run_main
from maint.pnpm import Lock, parse

ROOT = Path(__file__).resolve().parents[2]
WORK = ROOT / "work"
NATIVES = ROOT / "natives"
NODE = "node"

# Node.js builds its own addons with these too. Hidden symbols keep the C++ library, which Zig links statically, apart from the one in Node.js or Electron.
FLAGS = ["-O2", "-fPIC", "-fstack-protector-strong", "-fno-strict-aliasing", "-fvisibility=hidden"]
CXX_FLAGS = ["-std=c++20", "-fvisibility-inlines-hidden"]
NAPI_VERSION = 8

# One native module for one target. version is None for Aether's own modules in natives/modules, which are not in VSCode's lockfiles. files: {path in the package: path in the download}. folders: where node_modules with the module are in the product
Item = namedtuple("Item", "name folders version method source recipe files unused platform_package")


def sha256(data):
    return hashlib.sha256(data).hexdigest()


# A package in one of VSCode's lockfiles. native: whether it may have a binary. nodeAddonApi: the version and checksum of this package that it is compiled with, or None
Locked = namedtuple("Locked", "name version checksum native nodeAddonApi")


def own_source(name):
    """The source of one of Aether's own modules. The checksum changes with its files."""
    files = [p for p in sorted((NATIVES / name).rglob("*")) if p.is_file()]
    if not files:
        raise MaintError("natives/{} has no files".format(name))
    return fetch.Download(name, "sha256-" + sha256(json.dumps(
        [(p.relative_to(NATIVES).as_posix(), sha256(p.read_bytes())) for p in files]).encode()))


def package_of(path):
    return path.rpartition("node_modules/")[2]


class Natives:
    def __init__(self, vscode=WORK / "vscode", offline=False, work=WORK, config=NATIVES / "natives.json"):
        self.vscode = Path(vscode)
        self.output = Path(work) / "natives"
        self.cache = fetch.Cache(Path(work) / "cache", offline)
        self.config = json.loads(Path(config).read_text(encoding="utf-8"))
        self.modules = self.config["modules"]

    # ---- what is needed

    def download(self, name):
        entry = self.config["downloads"].get(name)
        if not entry:
            raise MaintError("natives.json has no download {}".format(name))
        return fetch.Download(entry["url"], entry["checksum"])

    def package(self, name, version):
        checksum = self.config["packages"].get("{}@{}".format(name, version))
        if not checksum:
            raise MaintError("natives.json has no checksum for the package {}@{}".format(name, version))
        return fetch.npm(name, version, checksum)

    def item(self, name, target):
        """How a module is made for a target. files is empty when it needs none there."""
        module = self.modules[name]
        rules = [rule for pattern, rule in module["targets"].items() if fnmatchcase(target.name, pattern)]
        if len(rules) != 1:
            raise MaintError("natives.json has {} methods for {} on {}, there has to be one".format(
                len(rules), name, target.name))
        rule, version = rules[0], module.get("version")
        fill = lambda text: text.format(version=version, os=target.os, arch=target.arch)
        method, recipe, source = rule["method"], None, None
        files = {fill(to): fill(origin) for to, origin in rule.get("files", {}).items()}
        if method in ("zig", "xcode"):
            recipe = json.loads((NATIVES / "recipes" / (rule["recipe"] + ".json")).read_text(encoding="utf-8"))
            source = self.package(name, version) if version else own_source(module["source"])
            files[recipe["output"]] = None
        elif method == "npm":
            source = self.package(fill(rule.get("package", name)), version)
        elif method == "download":
            source = self.download(fill(rule["from"]))
        elif method != "none":
            raise MaintError("natives.json: {} has the unknown method {}".format(name, method))
        return Item(name, module.get("folders", [""]), version, method, source, recipe, files,
                    module.get("unused", []), module.get("platformPackage", False))

    def items(self, target, products=("reh",)):
        return [self.item(name, target) for name, module in self.modules.items()
                if set(products) & set(module.get("products", PRODUCTS))]

    def not_shipped(self, name):
        for group in self.config["notShipped"]:
            if any(fnmatchcase(name, pattern) for pattern in group["packages"]):
                return group
        return None

    # ---- VSCode's lockfiles

    def _read(self, name):
        try:
            return (self.vscode / name).read_text(encoding="utf-8")
        except OSError as e:
            raise MaintError("{} is not a VSCode source: {}".format(self.vscode, e))

    def _json(self, name):
        try:
            return json.loads(self._read(name))
        except ValueError as e:
            raise MaintError("cannot read {}: {}".format(self.vscode / name, e))

    def _locks(self):
        """What VSCode's lockfiles have for the product, without development dependencies, as {folder: (lockfile, packages, patterns of packages that it leaves out)}.

        The folders are "" for the app, "remote" for the server, and the extensions, which are in both.
        """
        result = {}
        for root in ("", "remote"):
            prefix = root + "/" if root else ""
            lock = Lock(self._read(prefix + "pnpm-lock.yaml"), prefix + "pnpm-lock.yaml")
            # pnpm refuses to install a package with an install script that is not listed here, so this has all of them.
            scripts = parse(self._read(prefix + "pnpm-workspace.yaml"), prefix + "pnpm-workspace.yaml")
            if scripts.get("strictDepBuilds") != "true" or not isinstance(scripts.get("allowBuilds"), dict):
                raise MaintError("{}pnpm-workspace.yaml no longer lists all packages with install scripts".format(prefix))
            for importer in lock.importers:
                if importer == "." or not root and importer.startswith("extensions"):
                    result[root if importer == "." else importer] = lock.where, [
                        self._locked(lock, key, scripts["allowBuilds"]) for key in lock.production(importer)], lock.ignored
        # Extensions from other repositories have their own lockfile, from npm.
        for path in sorted((self.vscode / "extensions").glob("*/package-lock.json")):
            folder = path.parent.relative_to(self.vscode).as_posix()
            if folder not in result:
                name = folder + "/package-lock.json"
                result[folder] = name, [
                    Locked(package_of(key), entry["version"], entry.get("integrity"), self._may_be_native(entry, entry.get("hasInstallScript")), None)
                    for key, entry in self._json(name).get("packages", {}).items() if key and not entry.get("dev")], []
        return result

    def _locked(self, lock, key, scripts):
        name, version, entry = lock.package(key)
        api = lock.dependencies(key).get("node-addon-api")
        if api:
            _, api_version, api_entry = lock.package(api)
            api = api_version, api_entry["resolution"].get("integrity")
        return Locked(name, version, entry["resolution"].get("integrity"),
                      self._may_be_native(entry, name in scripts or "{}@{}".format(name, version) in scripts), api)

    def _check_versions(self):
        """Compare the versions of Node.js and pnpm."""
        wanted, listed = self._json("remote/package.json").get("nativeBuild", {}).get("target"), self.config["nodeVersion"]
        if wanted != listed:
            yield "Node.js: nativeBuild in remote/package.json has {}, natives.json has {}".format(wanted, listed)
        manager = self._json("package.json").get("packageManager")
        for name, entry in self.config["downloads"].items():
            if name.startswith("node-") and "/node-v{}-".format(listed) not in entry["url"]:
                yield "{}: the URL is not for version {}".format(name, listed)
            if name.startswith("pnpm-") and "pnpm@{}".format(entry["url"].rpartition("-")[2][:-len(".tgz")]) != manager:
                yield "{}: packageManager in package.json has {}, natives.json has {}".format(name, manager, entry["url"])

    def check_lock(self):
        """Compare natives.json with VSCode's lockfiles. Raises when a version differs or a native module is not listed."""
        problems, locks = list(self._check_versions()), self._locks()
        for name, module in self.modules.items():
            if "version" not in module:
                continue
            products = module.get("products", PRODUCTS)
            places = [folder or {"app": "", "reh": "remote"}[p] for folder in module.get("folders", [""]) for p in products]
            for folder in dict.fromkeys(places):
                problems += self._check_module(name, module, folder, *locks.get(folder, (folder or ".", [], [])))
        for where, packages, _ in locks.values():
            for package in packages:
                if package.native and package.name not in self.modules and not self.not_shipped(package.name):
                    problems.append("{} has the native package {}@{} ({}), which natives.json does not list".format(
                        where, package.name, package.version, package.checksum))
        if problems:
            raise MaintError("natives.json does not match VSCode:\n  " + "\n  ".join(dict.fromkeys(problems)))

    def _check_module(self, name, module, folder, where, packages, ignored):
        if folder not in ("", "remote"):
            where = "{} for {}".format(where, folder)
        found = [p for p in packages if p.name == name]
        if not found:
            yield "{}: {} no longer has it".format(name, where)
        for package in found:
            if package.version != module["version"]:
                yield "{}: {} has {} ({}), natives.json has {}".format(name, where, package.version, package.checksum, module["version"])
                return
        locked = {(p.name, p.version): p.checksum for p in packages}
        targets = [t for t in TARGETS.values() if "reh" in module.get("products", PRODUCTS) or t.name == APP_TARGET]
        for item in [self.item(name, target) for target in targets] if found else []:
            source = self._source_package(item)
            # VSCode leaves out the packages of @parcel/watcher for each system, because it compiles that module itself.
            if source and not any(fnmatchcase(source, pattern) for pattern in ignored):
                checksum = locked.get((source, item.version), "no entry")
                if checksum != item.source.checksum:
                    yield "{}: {} has {} for {}@{}, natives.json has {}".format(
                        name, where, checksum, source, item.version, item.source.checksum)
            api = (item.recipe or {}).get("nodeAddonApi")
            # The app's lockfile can have another version, but both get the same binary.
            if api and (folder or "reh" not in module.get("products", PRODUCTS)):
                wanted = api, self.package("node-addon-api", api).checksum
                for package in found:
                    if package.nodeAddonApi != wanted:
                        yield "{}: {} has node-addon-api {}, the recipe has {}".format(name, where, package.nodeAddonApi, wanted)

    def _source_package(self, item):
        """The npm package that an item is made from, or None."""
        if item.method != "npm" and not item.recipe:
            return None
        return item.source.url[len(fetch.REGISTRY):].partition("/-/")[0]

    @staticmethod
    def _may_be_native(entry, has_script):
        """Whether a package may have a binary: it has an install script, or it is only for some systems, one of which is a target."""
        fits = lambda names, value: not names or value in names or "!" + value not in names and names[0].startswith("!")
        if "os" in entry or "cpu" in entry:
            return any(fits(entry.get("os"), t.os) and fits(entry.get("cpu"), t.arch) for t in TARGETS.values())
        return bool(has_script)

    # ---- get and compile

    def _downloads(self, target, items):
        needed = [item.source for item in items if item.files and item.version] + [self.download("node-" + target.name)]
        for recipe in (item.recipe for item in items if item.recipe):
            if "nodeAddonApi" in recipe:
                needed.append(self.package("node-addon-api", recipe["nodeAddonApi"]))
            if "headers" in recipe:
                needed.append(self.download(recipe["headers"]["from"]))
        if any(item.recipe for item in items):
            needed.append(self.download("node-headers"))
        if any(item.method == "zig" for item in items):
            needed.append(self.download("zig-" + host()))
        return needed

    def build(self, targets, products=("reh",)):
        """Make the native modules of the targets. Everything that is already there and up to date is kept."""
        self.check_lock()
        plan = [(target, self.items(target, products)) for target in targets]
        if sys.platform != "darwin":
            for target, items in plan:
                for item in items:
                    if item.method == "xcode":
                        raise MaintError("{} for {} can only be compiled on a Mac".format(item.name, target.name))
        downloads = {}
        for target, items in plan:
            downloads.update((d.url, d) for d in self._downloads(target, items))
        for download in downloads.values():
            self.cache.get(download)
        print("versions match VSCode, {} downloads are in place".format(len(downloads)), flush=True)
        with ThreadPoolExecutor(4) as pool:
            jobs = [(target, name, pool.submit(function, target, *args)) for target, items in plan
                    for name, function, args in [(NODE, self._make_node, ())]
                    + [(item.name, self._make, (item,)) for item in items if item.files]]
            try:
                for target, _, job in jobs:
                    for line in job.result():
                        print("{:17} {}".format(target.name, line), flush=True)
            except BaseException:
                for _, _, job in jobs:
                    job.cancel()
                raise

    def _folder(self, target, item=None):
        return self.output / target.name / "modules" / item.name if item else self.output / target.name / NODE

    def _record(self, target, name):
        return self.output / target.name / "records" / (name.replace("/", "+") + ".json")

    def _command(self, target, item):
        """The commands that compile an item, for the folder work/cache/build/<target>/<module>."""
        recipe, up = item.recipe, "../../.."
        path = lambda download: "{}/unpacked/{}".format(up, self.cache.name(download))
        source = path(item.source) if item.version else "source"
        local = lambda name: name if "unpack" in recipe and name.startswith(recipe["include"][0]) else source + "/" + name
        includes = [local(p) for p in recipe.get("include", [])] + ["headers"] * ("headers" in recipe)
        if "nodeAddonApi" in recipe:
            includes.append(path(self.package("node-addon-api", recipe["nodeAddonApi"])))
        includes.append(path(self.download("node-headers")) + "/include/node")
        defines = ["BUILDING_NODE_EXTENSION", "NODE_GYP_MODULE_NAME=" + recipe["module"],
                   "NAPI_VERSION={}".format(recipe.get("napiVersion", NAPI_VERSION))] + recipe.get("defines", [])
        common = FLAGS + recipe.get("flags", []) + ["-D" + d for d in defines] + ["-I" + i for i in includes]
        if item.method == "zig":
            zig = "{}/zig".format(path(self.download("zig-" + host())))
            cc, cxx, strip = [zig, "cc", "-target", target.zig], [zig, "c++", "-target", target.zig], ["-s"]
        else:
            clang = ["-arch", target.arch, "-mmacosx-version-min={}.{}".format(*MAX_VERSIONS["macOS"])]
            cc, cxx = (["xcrun", "--sdk", "macosx", tool] + clang for tool in ("clang", "clang++"))
            strip = []
        commands, objects = [], []
        for name in recipe.get("cSources", []):
            objects.append(Path(name).stem + ".o")
            commands.append(cc + common + recipe.get("cFlags", []) + ["-c", local(name), "-o", objects[-1]])
        link = ["-undefined", "dynamic_lookup"] if target.os == "darwin" else ["-Wl,--allow-shlib-undefined"]
        sources = [source + "/" + s for s in recipe.get("sources", [])]
        commands.append((cxx + common + CXX_FLAGS if sources else cc + common) + ["-shared"] + strip + link + sources
                        + objects + recipe.get("libraries", []) + ["-o", "output"])
        return commands

    def _key(self, target, item):
        """Changes whenever the result could."""
        # The paths in the commands have the checksums of the compiler, the headers and the sources.
        inputs = [item.source and item.source[:2], item.files, item.recipe, self._command(target, item) if item.recipe else None]
        return sha256(json.dumps(inputs, sort_keys=True).encode())

    def _up_to_date(self, target, name, key, folder):
        try:
            record = json.loads(self._record(target, name).read_text(encoding="utf-8"))
            return record["key"] == key and all(
                sha256((folder / file).read_bytes()) == digest for file, digest in record["files"].items())
        except (OSError, ValueError, KeyError):
            return False

    def _finish(self, target, name, key, folder, files, describe):
        lines = []
        for file in files:
            data = (folder / file).read_bytes()
            if file.endswith((".js", ".json")):
                continue
            binary = binaries.read(data)
            problems = binaries.problems(binary, target, MAX_VERSIONS_NODE if name == NODE else MAX_VERSIONS)
            if name != NODE and b"_ZN2v8" in data:
                problems.append("uses V8 directly, so it would only work with one version of Node.js or Electron")
            if problems:
                raise MaintError("{} for {}: {} {}".format(name, target.name, file, ", ".join(problems)))
            lines.append("{:29} {:35} {:9} {:>10}  {}".format(
                name, file, describe, len(data), self._needs(binary)))
        record = self._record(target, name)
        record.parent.mkdir(parents=True, exist_ok=True)
        record.write_text(json.dumps({"key": key, "files": {f: sha256((folder / f).read_bytes()) for f in files}}, indent=4),
                          encoding="utf-8")
        return lines

    @staticmethod
    def _needs(binary):
        versions = ["{} {}".format(k, ".".join(map(str, v))) for k, v in sorted(binary.versions.items())]
        return ", ".join(versions + [n.rsplit("/", 1)[-1] for n in binary.needed]) or "static"

    def _make_node(self, target):
        folder, download = self.output / target.name, self.download("node-" + target.name)
        key = sha256((download.checksum + (" slim" if target.os == "linux" else "")).encode())
        if self._up_to_date(target, NODE, key, folder):
            return ["{:29} up to date".format(NODE)]
        folder.mkdir(parents=True, exist_ok=True)
        data = (self.cache.unpack(download) / "bin" / "node").read_bytes()
        (folder / NODE).write_bytes(binaries.slim_elf(data) if target.os == "linux" else data)
        os.chmod(str(folder / NODE), 0o755)
        return self._finish(target, NODE, key, folder, [NODE], "download")

    def _make(self, target, item):
        folder, key = self._folder(target, item), self._key(target, item)
        if self._up_to_date(target, item.name, key, folder):
            return ["{:29} up to date".format(item.name)]
        shutil.rmtree(str(folder), ignore_errors=True)
        if item.recipe:
            output = self._compile(target, item)
            origins = {to: output.with_name("source") / origin if origin else output for to, origin in item.files.items()}
        else:
            unpacked = self.cache.unpack(item.source, strip=1 if item.method == "npm" else 0)
            origins = {to: unpacked / origin for to, origin in item.files.items()}
        for to, origin in origins.items():
            if not origin.is_file():
                raise MaintError("{}: {} has no {}".format(item.name, item.source.url, item.files[to]))
            (folder / to).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(str(origin), str(folder / to))
            os.chmod(str(folder / to), 0o644 if to.endswith((".node", ".js", ".json")) else 0o755)
        return self._finish(target, item.name, key, folder, list(item.files), item.method)

    def _compile(self, target, item):
        recipe, folder = item.recipe, self.cache.folder / "build" / target.name / item.name.replace("/", "+")
        shutil.rmtree(str(folder), ignore_errors=True)
        folder.mkdir(parents=True)
        if item.version:
            source = self.cache.unpack(item.source)
        else:
            source = Path(shutil.copytree(str(NATIVES / item.source.url), str(folder / "source")))
        self.cache.unpack(self.download("node-headers"))
        if item.method == "zig":
            self.cache.unpack(self.download("zig-" + host()))
        if "nodeAddonApi" in recipe:
            self.cache.unpack(self.package("node-addon-api", recipe["nodeAddonApi"]))
        if "unpack" in recipe:
            fetch.extract(source / recipe["unpack"], folder, strip=0)
        if "headers" in recipe:
            headers = self.cache.unpack(self.download(recipe["headers"]["from"]))
            for to, origin in recipe["headers"]["files"].items():
                (folder / "headers" / to).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(str(headers / origin), str(folder / "headers" / to))
        zig_cache = str((self.cache.folder / "zig").resolve())
        env = dict(os.environ, ZIG_GLOBAL_CACHE_DIR=zig_cache, ZIG_LOCAL_CACHE_DIR=zig_cache)
        for name in ("CPATH", "C_INCLUDE_PATH", "CPLUS_INCLUDE_PATH", "LIBRARY_PATH", "CFLAGS", "CXXFLAGS", "LDFLAGS"):
            env.pop(name, None)
        for command in self._command(target, item):
            result = subprocess.run(command, cwd=str(folder), env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    encoding="utf-8", errors="replace")
            if result.returncode:
                raise MaintError("{} for {} does not compile:\n{}\n{}".format(
                    item.name, target.name, " ".join(command), result.stdout[-6000:]))
        return folder / "output"

    # ---- put into a package, and check a package

    def place(self, target, folder, product="reh"):
        """Put the native modules into a folder that has node_modules, and remove the ones for other systems.

        The folder is a checkout of VSCode (for the app), its remote folder, or a packaged server.
        """
        folder, count = Path(folder), 0
        if not (folder / "node_modules").is_dir():
            raise MaintError("{} has no node_modules".format(folder))
        self._remove_others(target, folder, product)
        for item, place in [(item, place) for item in self.items(target, (product,)) for place in item.folders]:
            package = self.installed(folder / place, item.name)
            if place and not (folder / place).is_dir():
                continue  # the remote folder of a checkout has no extensions; check() finds out when a package has none
            try:
                version = item.version and json.loads((package / "package.json").read_text(encoding="utf-8"))["version"]
            except (OSError, ValueError, KeyError):
                raise MaintError("{} is not in {}".format(item.name, package.parent))
            if version != item.version:
                raise MaintError("{} has version {}, natives.json has {}".format(package, version, item.version))
            if not item.files:
                continue
            built = self._folder(target, item)
            if not self._up_to_date(target, item.name, self._key(target, item), built):
                raise MaintError("{} for {} is not built or out of date, run the build first".format(item.name, target.name))
            for file in item.files:
                destination = package / file
                destination.parent.mkdir(parents=True, exist_ok=True)
                if destination.exists():
                    destination.unlink()  # it may be a hard link or a clone
                shutil.copy2(str(built / file), str(destination))
                count += 1
        print("{}: placed {} files in {}".format(target.name, count, folder))

    @staticmethod
    def installed(folder, name):
        """The folder of a package in node_modules. pnpm links only direct dependencies there, and the others in node_modules/.pnpm/node_modules."""
        modules = Path(folder) / "node_modules"
        hoisted = modules / ".pnpm" / "node_modules" / name
        return hoisted if hoisted.exists() and not (modules / name).exists() else modules / name

    def _remove_others(self, target, folder, product):
        """Remove unused files and binaries that the target cannot use, but only from packages that natives.json lists."""
        shipped = {item.name: item for item in self.items(target, (product,))}
        for place in sorted({place for module in self.modules.values() for place in module.get("folders", [""])}):
            modules = folder / place / "node_modules"
            # pnpm keeps the actual packages in .pnpm/<package>@<version>/node_modules. The rest are links to them.
            for package in [p for top in ("", ".pnpm/*/node_modules/") for pattern in ("[!@.]*", "@*/*") for p in modules.glob(top + pattern)]:
                name = package_of(package.as_posix())
                item, group = shipped.get(name), self.not_shipped(name)
                if not item and name in self.modules:
                    group = self.modules[name]
                if package.is_symlink() or not package.is_dir() or not item and not group:
                    continue
                if not item and group.get("platformPackage"):
                    shutil.rmtree(str(package))
                    continue
                for file, data, _ in binaries.find(package):
                    if not item or file not in item.files and binaries.foreign(binaries.read(data), target):
                        (package / file).unlink()
                for path in sorted(package.rglob("*"), reverse=True):  # the contents of a folder come before the folder
                    file = path.relative_to(package).as_posix()
                    if path.is_dir() and not path.is_symlink():
                        if not any(path.iterdir()):
                            path.rmdir()
                    elif item and file not in item.files and any(fnmatchcase(file, p) for p in item.unused):
                        path.unlink()

    def check(self, target, folder, product="reh"):
        """Check a packaged app or server. Raises when a native binary is missing, not listed, or cannot run on the target."""
        folder, expected = Path(folder), {}
        for item in self.items(target, (product,)):
            for file in item.files:
                record = json.loads(self._record(target, item.name).read_text(encoding="utf-8"))
                for place in item.folders:
                    expected["/".join(filter(None, (place, "node_modules", item.name, file)))] = record["files"][file]
        # The JavaScript of Aether's own modules is not among the binaries below.
        scripts = {name for name in expected if name.endswith((".js", ".json"))}
        problems = ["{}: is missing or not the file that was built".format(name) for name in sorted(scripts)
                    if not (folder / name).is_file() or sha256((folder / name).read_bytes()) != expected[name]]
        missing, runtime, count = set(expected) - scripts, self.config["runtime"][product], 0
        for path, data, executable in binaries.find(folder):
            count += 1
            # The app has its files in <name>.app/Contents/Resources/app, and most packages in an archive.
            name = re.sub(r"^[^/]+\.app/Contents/Resources/app/", "", path)
            name = re.sub(r"(^|/)node_modules\.asar(\.unpacked)?/", r"\1node_modules/", name)
            if any(fnmatchcase(name, group["files"]) for group in self.config["otherSystems"]):
                continue
            is_runtime = any(fnmatchcase(path, pattern) for pattern in runtime)
            limits = MAX_VERSIONS_NODE if is_runtime else MAX_VERSIONS
            binary = binaries.read(data)
            if is_runtime:  # Electron's binaries load the frameworks in the app, and libraries beside themselves
                file = Path(folder) / path
                places = [p for p in file.parents if p.name == "Frameworks"] + [
                    p / "Frameworks" for p in file.parents if p.name == "Contents"] + [file.parent / "Libraries"]
                binary = binary._replace(needed=[n for n in binary.needed if not n.startswith("@rpath/")
                                                 or not any((p / n[len("@rpath/"):]).exists() for p in places)])
            found = binaries.problems(binary, target, limits)
            problems += ["{}: {}".format(path, text) for text in found]
            if name in expected:
                missing.discard(name)
                if not found and sha256(data) != expected[name]:
                    problems.append("{}: is not the file that was built for {}".format(path, target.name))
                if not executable and not name.endswith(".node"):
                    problems.append("{}: is not executable".format(path))
            elif not is_runtime and not found:
                problems.append("{}: natives.json does not list this binary for {} ({})".format(path, target.name, product))
        problems += ["{}: is missing".format(name) for name in sorted(missing)]
        if problems:
            raise MaintError("{} is not a good package for {}:\n  {}".format(folder, target.name, "\n  ".join(problems)))
        print("{}: {} native binaries in {} are right".format(target.name, count, folder))


def main():
    parser = argparse.ArgumentParser(prog="python3 -m lib.build.natives", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--vscode", default=str(WORK / "vscode"), help="the VSCode source with the lockfiles (default: work/vscode)")
    parser.add_argument("--offline", action="store_true", help="fail instead of downloading")
    commands = parser.add_subparsers(dest="command", metavar="command")
    commands.required = True
    build = commands.add_parser("build", help="get and compile the native modules")
    build.add_argument("targets", nargs="*", metavar="target", help="default: all of " + ", ".join(TARGETS))
    place = commands.add_parser("place", help="put them into a folder with node_modules, and remove those for other systems")
    check = commands.add_parser("check", help="check the native binaries in a packaged app or server")
    for command in (place, check):
        command.add_argument("target", choices=TARGETS)
        command.add_argument("folder")
    for command in (build, place, check):
        command.add_argument("--app", action="store_true", help="for the Mac app instead of the server" if command is not build
                             else "also those that only the Mac app has")
    commands.add_parser("lock", help="only compare natives.json with VSCode's lockfiles")
    args = parser.parse_args()

    natives = Natives(args.vscode, args.offline)
    if args.command == "lock":
        natives.check_lock()
        print("natives.json matches VSCode")
        return
    names = (args.targets or list(TARGETS)) if args.command == "build" else [args.target]
    unknown = [name for name in names if name not in TARGETS]
    if unknown:
        parser.error("unknown target {}, choose from {}".format(unknown[0], ", ".join(TARGETS)))
    if args.app and names != [APP_TARGET]:
        parser.error("--app needs the target " + APP_TARGET)
    if args.command == "build":
        natives.build([TARGETS[name] for name in names], PRODUCTS if args.app else ("reh",))
    else:
        getattr(natives, args.command)(TARGETS[args.target], args.folder, "app" if args.app else "reh")


if __name__ == "__main__":
    run_main(main)
