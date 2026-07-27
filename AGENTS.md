# AGENTS.md

If you are viewing this repository from inside `work/vscode` (the upstream VSCode clone), ignore this AGENTS.md entirely and follow that subtree's own guidance instead.

If you are asked to rectify patch application failures (e.g. using `build-repo.sh`), refer to the full guide: → [docs/spm-patch-apply-guide.md](./docs/spm-patch-apply-guide.md)

Do not run automatic verification (builds, tests, patch reapplication, or similar) unless the user has explicitly approved it. Treat these as state-changing actions that require a separate, explicit go-ahead.
