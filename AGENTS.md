# AGENTS.md

If you are viewing this repository from inside `work/vscode` (the clone of the VSCode fork), ignore this AGENTS.md entirely and follow that subtree's own guidance instead.

Do not run automatic verification (builds, tests, rebuilding the custom branches, or similar) unless the user has explicitly approved it. Treat these as state-changing actions that require a separate, explicit go-ahead.

## Changing the VSCode source

Aether's changes to VSCode are commits on `custom/<area>/<feature>` branches in `work/vscode`. `sources/vscode/steps.list` lists every commit, and its header explains the format. Every command in `bin/` except `bin/build` takes the source as its first argument, and all explain themselves with `--help`.

- Every custom branch sits directly on the upstream commit in `sources/vscode/base`. Never put one on another custom branch; changes that depend on each other share a branch.
- Each commit ends with the trailer `Aether-Step: <area>/<feature> pick <step>`, matching its line in `steps.list`. Change a step by amending its commit, not by adding a fixup commit.
- A lockfile change belongs in the commit that causes it.
- Never commit to `integration`; `bin/integrate` replaces it. Never change a `release/*` branch.
- Change generated commits through `version.json`, `assets/` or `sources/vscode/steps/`. For another Electron version, also run `python3 sources/vscode/steps/versions.py --update-checksums`.
- The tools do not push. Push only when the user asks.

## Changing xterm.js

The xterm.js that VSCode's terminal uses is the source `xterm`: `sources/xterm`, `work/xterm`, and branches named `custom/<feature>`. The same rules apply, with these differences.

- Its base is the version of `@xterm/xterm` that VSCode uses at its own base. After VSCode moves, `bin/check xterm` reports a difference and `bin/rebuild xterm` without a version follows it.
- `xtermVersion` in `version.json` is the base version with `-m<number>`. Every published change needs a new number.
- VSCode installs a published release, named in the step `custom-xterm` of `custom/workbench/terminal`, not what is in `work/xterm`.

## Resolving conflicts in bin/rebuild

First find out why the commit no longer applies:

- Upstream moved, renamed or refactored the code: adapt the change to the new place. Search the whole tree before you conclude that something is gone.
- Upstream now does the same, or removed the feature: do not force the change in and do not drop it on your own. Tell the user and ask.

If you are not sure which of these it is, ask the user. Keep the commit message and its trailer.

## Building packages

`bin/build` builds the commit in `sources/vscode/source.lock` in its own worktree, `work/build/vscode`. Do not edit files there; change the source as described above, then run `bin/integrate vscode --lock`.

- `lib/build/targets.py` lists the packages, and `natives/natives.json` every download and native module. Each download needs a checksum.
- Build steps are skipped by a digest of their inputs. When a step gets a new input, add it to the inputs of `steps.run`.
- Every package is verified before it reaches `work/out`. `python3 -m lib.build.verify <package>` checks one again.
- The code has to run on Python 3.9 with only the standard library, on macOS and Linux.
