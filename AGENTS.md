# AGENTS.md

If you are viewing this repository from inside `work/vscode` or `work/xterm` (the clones of the forks of VSCode and xterm.js), ignore this AGENTS.md entirely and follow that subtree's own guidance instead.

Do not run automatic verification (builds, tests, rebuilding the custom branches, or similar) unless the user has explicitly approved it. Treat these as state-changing actions that require a separate, explicit go-ahead.

Do not run VSCode's unit tests, even when builds and tests are approved. The fork has diverged too far from them for the results to be useful. Everything else still applies: the checks of `bin/build`, `natives/load-test.cjs`, testing the built packages (for example on another Mac or in Podman), and testing the app by hand.

[CONTRIBUTING.md](CONTRIBUTING.md) has the layout of the repository. Read the guide for your task before you start:

- [docs/branches.md](docs/branches.md): change, add or remove a change to VSCode or xterm.js, or change versions and names.
- [docs/upgrading.md](docs/upgrading.md): move to a new VSCode version, publish xterm.js, make a release.
- [docs/building.md](docs/building.md): build and check packages, native modules and downloads.

Every command in `bin/` explains itself with `--help`.

## Changing the sources

- Every custom branch sits directly on the upstream commit in `sources/<source>/base`, never on another custom branch.
- Change a step by amending its commit, not by adding a fixup commit to the branch. Keep its `Aether-Step` trailer, which has to match `steps.list`.
- A lockfile change belongs in the commit that causes it.
- Never commit to `integration`, and never change a `release/*` branch.
- Never edit files in `work/build`.
- The tools do not push. Push only when the user asks.

## Resolving conflicts in bin/rebuild

First find out why the commit no longer applies:

- Upstream moved, renamed or refactored the code: adapt the change to the new place. Search the whole tree before you conclude that something is gone.
- Upstream now does the same, or removed the feature: do not force the change in and do not drop it on your own. Tell the user and ask.

If you are not sure which of these it is, ask the user. Keep the commit message and its trailer.

## Releases

If the user asks for a release without naming packages, build all of them, which is what `bin/build` does on a Mac without arguments. The Mac app needs macOS, so a complete release needs a Mac. On Linux, tell the user that the app will be missing before you start.

## Changing the tools

- The code has to run on Python 3.9 with only the standard library, on macOS and Linux.
- When a build step gets a new input, add it to the inputs of `steps.run`.
- Every download needs a checksum.
