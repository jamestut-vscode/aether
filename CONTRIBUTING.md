# Contributing

This repository holds the tools, versions and build settings of Aether. Aether's changes to VSCode and to xterm.js are commits on Git branches in two forks, which the tools clone to `work/`:

| Source | Fork | Clone |
| --- | --- | --- |
| `vscode` | [jamestut-vscode/aether-vscode](https://github.com/jamestut-vscode/aether-vscode) | `work/vscode` |
| `xterm` | [jamestut-vscode/aether-xterm](https://github.com/jamestut-vscode/aether-xterm) | `work/xterm` |

## Prerequisites

- macOS on Apple silicon, or Linux on arm64 or x64 with glibc.
- Python 3.9 or newer. No packages are needed.
- Git 2.38 or newer.
- For the Mac app: a Mac with Xcode or the Command Line Developer Tools.
- An internet connection, and about 15 GB of free space to build all packages.

`bin/build` downloads everything else, including Node.js and pnpm, to `work/`.

## First setup

```sh
bin/setup vscode
bin/setup xterm     # only to work on xterm.js
bin/check vscode
```

`bin/setup` clones a fork, adds upstream as a second remote, and checks out the branch `integration`, which has all of Aether's changes. To build the packages for your machine's system and all others it supports:

```sh
bin/build
```

The packages are then in `work/out`. See [docs/building.md](docs/building.md).

## Layout

| Path | Contents |
| --- | --- |
| `bin/` | The commands. Each one explains itself with `--help`. |
| `sources/<source>/` | The upstream version, the list of Aether's commits, the scripts that generate some of them, and the commit to build |
| `version.json` | The versions of Aether, its IPC protocol, Electron and xterm.js |
| `natives/` | Where every native module and other download comes from, with checksums, and the source of Aether's own module |
| `runtime/` | Files that only the portable REH has |
| `assets/` | The icon, and the script that signs the Mac app |
| `lib/` | The code behind the commands: `maint` for the branches, `build` for the packages |
| `docs/` | Developer documentation |
| `work/` | Clones, downloads, build files and packages. Git ignores it. |

## Everyday tasks

| Task | Guide |
| --- | --- |
| Change, add or remove a change to VSCode or xterm.js | [docs/branches.md](docs/branches.md) |
| Change the version, the icon, the product name or the Electron version | [docs/branches.md](docs/branches.md#generated-commits) |
| Move to a new version of VSCode, publish xterm.js, or make a release | [docs/upgrading.md](docs/upgrading.md) |
| Build and check packages | [docs/building.md](docs/building.md) |

To run and debug VSCode from source, follow [VSCode's own guide](https://github.com/microsoft/vscode/wiki/How-to-Contribute) in `work/vscode`, from the step that installs the dependencies. It needs pnpm, and the Node.js version in `work/vscode/.nvmrc`. After the first build, you can use [the ones that `bin/build` downloaded](docs/building.md#using-the-downloaded-nodejs-and-pnpm).

After a change, run `bin/check` for its source, and commit what changed in this repository. The tools never push. They print the command to run when there is something to publish.
