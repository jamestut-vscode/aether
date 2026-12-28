# Building

```sh
bin/build                      # everything this machine can build
bin/build reh-linux-x64-gnu    # only one package
```

`bin/build` needs `bin/setup vscode` first. [CONTRIBUTING.md](../CONTRIBUTING.md#prerequisites) lists what has to be installed.

## Packages

| Name for `bin/build` | Folder and archive in `work/out` |
| --- | --- |
| `app-darwin-arm64` | `Aether-darwin-arm64` |
| `reh-darwin-arm64` | `aether-reh-darwin-arm64` |
| `reh-linux-x64-gnu` | `aether-reh-linux-x64` |
| `reh-linux-arm64-gnu` | `aether-reh-linux-arm64` |
| `reh-linux-x64-musl` | `aether-reh-linux-alpine` |
| `reh-linux-arm64-musl` | `aether-reh-alpine-arm64` |
| `reh-linux-x64-portable` | `aether-reh-linux-portable-x64` |
| `reh-linux-arm64-portable` | `aether-reh-linux-portable-arm64` |

The build runs on macOS arm64, and on Linux arm64 or x64 with glibc. Every one of these hosts can build all REH packages. The Mac app can only be built on a Mac, because `native-keymap` needs Apple's SDK. Without package names, a Mac builds all eight packages, and Linux builds the seven REH packages.

`lib/build/targets.py` defines the packages, and the oldest systems they support.

## Options

| Option | Effect |
| --- | --- |
| `--integration` | Build the `integration` branch of `work/vscode` instead of the commit in `source.lock` |
| `--no-archive` | Only make the folders, without the `.tar.xz` archives |
| `--clean` | Remove `work/build` and `work/out`, and stop. Native modules and downloads stay. |

## What is built

The source is the commit in `sources/vscode/source.lock`. `bin/build` checks it out in its own worktree, `work/build/vscode`. Uncommitted changes in `work/vscode` are not built, and files in the worktree are reset on every build.

To try a change before recording it, commit it to its branch, then:

```sh
bin/integrate vscode
bin/build --integration reh-linux-x64-gnu
```

Everything that is already there and still matches is kept. After an interruption or an error, run the same command again. The output of each step is in `work/build/logs`. The steps for the sources and the packages run one after the other, to keep the load on the machine low.

When you add an input to a build step in `lib/build`, also add it to the inputs of its `steps.run`. Otherwise the step is skipped when only that input has changed.

## Downloads

Files are downloaded to `work/cache/downloads`, and their checksums are compared on every use.

| Download | Pinned in |
| --- | --- |
| Node.js and its headers, pnpm, the Zig compiler, prebuilt native modules, headers of krb5, the libraries of the portable REH | `natives/natives.json` |
| npm packages | VSCode's lockfiles. pnpm keeps these in `work/cache/pnpm`. The extensions `vscode-remote-resolver` and `vscext-copy-path` have lockfiles for npm, which uses its own cache. |
| Electron and its types | `sources/vscode/electron-checksums.txt`, for `electronVersion` in `version.json` |
| Extensions that VSCode bundles, such as the JavaScript debugger | `product.json` of VSCode |

Alpine Linux removes old versions of its packages. When the build stops with `missing download` for one of them, [update the Alpine packages](#portable-reh).

### Using the downloaded Node.js and pnpm

After the first build, the Node.js and pnpm of the build are in `work/cache/unpacked`. To use them in a shell, run this from the root of this repository. Replace `linux-x64` with `linux-arm64` or `darwin-arm64` as needed:

```sh
export PATH="$(echo "$PWD"/work/cache/unpacked/*-node-v24.22.3-linux-x64.tar.gz/bin):$(echo "$PWD"/work/cache/unpacked/*-exe.linux-x64-12.26.0.tgz):$PATH"
export PNPM_CONFIG_STORE_DIR="$PWD/work/cache/pnpm/store"
node --version
pnpm --version
```

## Native modules

The build runs no install scripts of npm packages. All native modules come from `natives/natives.json`, which has one method for each module and system:

| Method | Meaning |
| --- | --- |
| `npm` | The prebuilt file from the npm package |
| `download` | A prebuilt file from an entry under `downloads` |
| `zig` | Compiled with Zig from the npm package, with a recipe in `natives/recipes`. This works on every host. |
| `xcode` | Compiled with Apple's compiler, on a Mac only |
| `none` | Not needed on this system |

| Module | macOS | Linux, glibc | Linux, musl |
| --- | --- | --- | --- |
| `@parcel/watcher`, `@vscode/ripgrep-universal` | npm | npm | npm |
| `node-pty` | npm | npm | zig |
| `kerberos` | download | download | zig |
| `@vscode/sqlite3`, `@vscode/spdlog`, `@vscode/native-watchdog` | zig | zig | zig |
| `aether-pty-input`, servers only | zig | zig | zig |
| `@vscode/fs-copyfile` | zig | none | none |
| `@vscode/sandbox-runtime` | none | npm, x64 only | npm, x64 only |
| `native-keymap`, app only | xcode | | |
| `@vscode/os-proxy-resolver-darwin-arm64`, app only | npm | | |

`aether-pty-input` is Aether's own module, and is in no npm registry. It tells the server how much input of a terminal is unread, and whether the terminal hides what is typed. In `natives.json` it has a `source`, the folder in `natives/` with its files, instead of a `version`. The build adds the whole package to the servers, because VSCode's lockfiles do not have it.

Native packages that VSCode depends on but Aether does not ship are listed under `notShipped`, each with a reason. The build stops when VSCode's lockfiles have another version than `natives.json`, or a native package that it does not list.

These commands work on the native modules alone. `--help` explains the others:

```sh
python3 -m lib.build.natives lock                      # compare natives.json with the lockfiles in work/vscode
python3 -m lib.build.natives build linux-x64-musl      # get and compile the modules for one system
```

To use every module of a server once, run this on the system that the server is for:

```sh
<server>/node natives/load-test.cjs <server>
```

## Portable REH

The portable packages are for Linux systems whose libc is too old for the others. They are the musl server with its own copy of the loader and the libraries it needs, unmodified from Alpine Linux, in `sysroot`. `node` is a shell script there that starts the real binary, `node.bin`, with that loader. The host only has to provide `/bin/sh`, `dirname` and `pwd`.

To update the Alpine packages:

1. Find the current versions of `musl`, `libgcc` and `libstdc++` in the folder that the URLs in `natives.json` point to.
2. Replace the version in each URL, for both architectures, and the `sha256` checksum of each file.
3. Update the versions and the source links in `runtime/licenses/README`.

## Checking packages

Every package is checked before it reaches `work/out`: its files are complete, and each native binary is for the right system and does not need a newer one than Aether supports. A server that can run on the build machine is also started, and has to run an extension host, a terminal and the launcher. The Mac app is not started.

To check a package again:

```sh
python3 -m lib.build.verify reh-linux-x64-gnu
```

This also takes a folder as a second argument, for a package that is somewhere else.

### Linux servers in a container

With `--podman`, the check starts a Linux server in a container. This is the way to test one on a Mac, or to test the musl server on a system with glibc. Podman has to be running already, and the image has to be there, because the check neither starts Podman nor downloads images:

```sh
podman pull --platform linux/arm64 docker.io/library/debian:12
python3 -m lib.build.verify reh-linux-arm64-gnu --podman docker.io/library/debian:12
```

- The glibc server needs an image with glibc 2.28 or newer and libstdc++.
- The musl server needs an image of Alpine Linux with the package `libstdc++`, which the standard image does not have.
- The portable server runs in any image that has a shell and `dirname`.
- An image for another processor than the host's only works when Podman can emulate it.

## Known limits

- The packages do not include the Copilot agent, its SDK or its runtime. The agent host itself is still there, but it does not start while `chat.disableAIFeatures` is on.
- The app does not include the Agents window, and no package has source maps.
- The Mac app is only built on macOS, only for arm64, and is not signed. `macos-self-sign.command` next to the app signs it on the user's Mac.
- There is no app for Linux or Windows, and no build on Intel Macs.
