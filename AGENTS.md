# AGENTS.md

If you are viewing this repository from inside `work/vscode` (the clone of the VSCode fork), ignore this AGENTS.md entirely and follow that subtree's own guidance instead.

Do not run automatic verification (builds, tests, rebuilding the custom branches, or similar) unless the user has explicitly approved it. Treat these as state-changing actions that require a separate, explicit go-ahead.

## Changing the VSCode source

Aether's changes to VSCode are commits on `custom/<area>/<feature>` branches in `work/vscode`. `sources/vscode/steps.list` lists every commit, and its header explains the format. Every command in `bin/` takes the source as its first argument and explains itself with `--help`.

- Every custom branch sits directly on the upstream commit in `sources/vscode/base`. Never put one on another custom branch; changes that depend on each other share a branch.
- Each commit ends with the trailer `Aether-Step: <area>/<feature> pick <step>`, matching its line in `steps.list`. Change a step by amending its commit, not by adding a fixup commit.
- A lockfile change belongs in the commit that causes it.
- Never commit to `integration`; `bin/integrate` replaces it. Never change a `release/*` branch.
- Change generated commits through `version.json`, `assets/` or `sources/vscode/steps/`. For another Electron version, also run `python3 sources/vscode/steps/versions.py --update-checksums`.
- The tools do not push. Push only when the user asks.

## Resolving conflicts in bin/rebuild

First find out why the commit no longer applies:

- Upstream moved, renamed or refactored the code: adapt the change to the new place. Search the whole tree before you conclude that something is gone.
- Upstream now does the same, or removed the feature: do not force the change in and do not drop it on your own. Tell the user and ask.

If you are not sure which of these it is, ask the user. Keep the commit message and its trailer.
