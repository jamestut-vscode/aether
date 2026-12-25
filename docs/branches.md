# Branches and commits

Aether's changes to a source are kept as small branches that are independent of each other. The tools merge them into one tree, which is then built. The examples here use `vscode`. For `xterm`, replace the name, and see [xterm.js](#xtermjs) for the differences.

## Branches in the forks

| Branch | Contents |
| --- | --- |
| `custom/<area>/<feature>` | One feature, as a straight line of commits on the upstream version in `sources/vscode/base` |
| `integration` | The upstream version, all custom branches merged, and the generated commits. `bin/integrate` replaces it. Never commit to it. |
| `release/<version>` | The same for a release. `bin/release` makes it, and it never changes afterwards. |

A custom branch never sits on another custom branch. Changes that depend on each other, or that conflict, share a branch.

## Files in sources/

| File | Contents |
| --- | --- |
| `config.json` | The URLs of the fork and of upstream |
| `base` | The upstream version and its commit |
| `steps.list` | Every commit on every custom branch, in order |
| `steps/<step>.py` | A script that generates a commit |
| `source.lock` | The branch and commit that `bin/build` builds |

## Steps

A step is one commit. Each has a line in [steps.list](../sources/vscode/steps.list):

```
<area>/<feature> <pick|script> <step>
```

- `pick` is a commit made by hand. Its message ends with a trailer that repeats the line, for example `Aether-Step: server/launcher pick daemonize-option`.
- `script` is a commit that `sources/vscode/steps/<step>.py` generates. The docstring of the script is the commit message. `bin/rebuild` runs it when it makes the branch again.
- `@final script <step>` is a generated commit that comes after all branches are merged.

The order of the lines is the order of the commits in a branch, and the order in which the branches are merged.

`bin/check vscode` compares the branches with this list. Run it whenever you have changed either.

## Changing a step

Change a step by changing its commit, not by adding another one. All commands from here on run in `work/vscode` unless they start with `bin/`. `1.127.0` stands for the version in `sources/vscode/base`.

For the last commit of a branch:

```sh
git switch custom/server/launcher
# edit the files
git commit -a --amend
```

For an earlier commit, find its hash, record the change as a fixup, and let Git fold it in:

```sh
git switch custom/server/launcher
git log --oneline 1.127.0..
# edit the files
git commit -a --fixup=<commit>
GIT_SEQUENCE_EDITOR=true git rebase -i --autosquash 1.127.0
```

Keep the trailer. If the commit message no longer describes the change, update it too. If the change needs another npm package, put the change to `pnpm-lock.yaml` in the same commit. [Upgrading](upgrading.md#lockfiles) explains how to make it.

Then, from the root of this repository, make `integration` again and record it as the commit to build:

```sh
bin/integrate vscode --lock
bin/check vscode
git commit -m "Pick up <the change>" sources/vscode/source.lock
```

`bin/integrate` leaves you on the branch that was checked out before. If two branches conflict, it stops and names them and the files.

## Adding a step

To add a step to an existing branch, commit it there with its trailer:

```sh
git switch custom/server/launcher
# edit the files
git commit -a -m "Title" -m "What it does and why." --trailer "Aether-Step: server/launcher pick my-step"
```

Use `git add` first for new files. Add the line `server/launcher pick my-step` to `sources/vscode/steps.list` after the other lines of the branch.

For a new branch, start from the upstream version instead of an existing branch, and add the line to the end of the group that fits:

```sh
git switch -c custom/workbench/my-feature 1.127.0
```

Then run `bin/integrate` and `bin/check` as after a change, and commit `steps.list` together with `source.lock`.

## Removing a step

Remove its commit from the branch and its line from `steps.list`:

```sh
git rebase --onto <commit>~1 <commit> custom/server/launcher
```

To remove a whole branch, delete it and all its lines. The branch must not be checked out:

```sh
git switch integration
git branch -D custom/workbench/my-feature
git push origin --delete custom/workbench/my-feature    # if it was published
```

Then run `bin/integrate` and `bin/check` as after a change.

## Generated commits

The `@final` steps take their input from this repository. Change it there, and run `bin/integrate vscode --lock`.

| To change | Edit |
| --- | --- |
| Icon | `assets/icon.icns` |
| Product, command and folder names, bundle ID, extension gallery | `sources/vscode/steps/product-identity.py` |
| Aether's version | `productVersion` in `version.json` |
| Which apps and servers can connect to each other | `ipcVersion` in `version.json` |
| Electron | `electronVersion` in `version.json` |

- `productVersion` is the VSCode version with `-m<number>`. Every release needs a new one.
- An app and a server only connect when they have the same `ipcVersion`. Change it when a change to the source makes them incompatible, and set it to the first `productVersion` that has the change. For example, a change that is first released in `1.127.0-m6` makes `ipcVersion` `1.127.0-m6`. Releases that stay compatible keep it.
- `electronVersion` cannot be older than the one upstream uses. After changing it, update the checksums, and commit the changed file:

```sh
python3 sources/vscode/steps/versions.py --update-checksums
```

## The commit to build

`bin/build` only builds the commit in `source.lock`:

- `bin/integrate vscode --lock` records the commit of `integration`, for development.
- `bin/release vscode` makes a release branch and records its commit. [Upgrading](upgrading.md#releasing) has the whole procedure.

The same branches, scripts and versions always give the same commit.

## xterm.js

`xterm` works in the same way, with these differences:

- Branches are named `custom/<feature>`, without an area.
- The base is the version of `@xterm/xterm` that VSCode itself uses at its base. Beta versions have no tag, so use the commit from `sources/xterm/base` where the examples have `1.127.0`.
- The version is `xtermVersion` in `version.json`: the base version with `-m<number>`, such as `6.1.0-beta.285-m1`. Every published change needs a new number.
- `bin/build` does not use `work/xterm`. VSCode installs a published release of xterm.js. See [Publishing xterm.js](upgrading.md#publishing-xtermjs).

## Publishing branches

The tools do not push. After changes to custom branches:

```sh
git -C work/vscode push --force-with-lease origin 'refs/heads/custom/*' integration
```

Push the fork before this repository. Otherwise others get a `source.lock` with a commit that they cannot fetch.

If GitHub answers `shallow update not allowed`, the fork does not have the upstream version that the branches are built on, and your clone does not have its history to send. Fetch the full history, which is a large download for VSCode, and push again:

```sh
git -C work/vscode fetch --unshallow upstream tag 1.127.0
```

For `xterm`, sync the fork's `master` with upstream on GitHub instead.

## Setting up the forks

This is only needed once:

1. Create `jamestut-vscode/aether-vscode` as a fork of `microsoft/vscode`, and `jamestut-vscode/aether-xterm` as a fork of `xtermjs/xterm.js`.
2. Turn off Actions in the settings of both. Aether does not use them, and they would run the workflows of upstream.
3. Publish the upstream version of VSCode, and then the branches:

```sh
git -C work/vscode push origin refs/tags/1.127.0
git -C work/vscode push origin 'refs/heads/custom/*' integration
git -C work/xterm push origin 'refs/heads/custom/*' integration
```
