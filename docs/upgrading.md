# Upgrading and releasing

- [Upgrading VSCode](#upgrading-vscode)
- [Publishing xterm.js](#publishing-xtermjs)
- [Switching VSCode to a new xterm.js](#switching-vscode-to-a-new-xtermjs)
- [Releasing](#releasing)

All commands run from the root of this repository unless stated otherwise. `1.128.0` stands for the new VSCode version.

## Upgrading VSCode

### 1. Rebuild the branches

`work/vscode` has to be clean. Then:

```sh
bin/rebuild vscode 1.128.0
```

This fetches the tag from upstream and makes every custom branch again on it. No branch moves until all of them are done.

When a commit conflicts, the command stops and leaves the conflict in `work/vscode`. Resolve it there, stage the files with `git add`, and continue:

```sh
bin/rebuild vscode --resume
```

Do not commit by hand. To give up and leave all branches as they were, use `bin/rebuild vscode --abort`. Git remembers your resolutions and applies them again when you repeat the rebuild.

Before resolving, find out why the commit no longer applies:

- **Upstream moved or changed the code.** Adapt the change to the new place.
- **Upstream now does the same.** Take upstream's version. A commit that changes nothing is dropped, and the command names it at the end.
- **Upstream removed the feature.** Decide whether the step is still wanted.

#### Lockfiles

VSCode has a `pnpm-lock.yaml` in its root, for the app and the extensions, and others in `build` and `remote`. Do not merge a lockfile by hand. Take the one of the new version, resolve the conflicts in the other files, and let pnpm update it. [Using the downloaded Node.js and pnpm](building.md#using-the-downloaded-nodejs-and-pnpm) explains how to get the right version.

```sh
cd work/vscode
git checkout HEAD -- pnpm-lock.yaml
pnpm install --lockfile-only --ignore-scripts
git add pnpm-lock.yaml
```

This is for the root. If the commit also changes `remote/package.json`, do the same in `remote`. When a commit only removes packages, its lockfile should only lose entries.

For the step `custom-xterm`, take `package.json` of the new version too, and use this instead of `pnpm install`, with the URL that the old commit has in `package.json`:

```sh
pnpm add --workspace-root --lockfile-only --ignore-scripts --save-exact "@xterm/xterm@<URL>"
```

### 2. Remove steps that are no longer needed

For each step that `bin/rebuild` reports as dropped, delete its line from `sources/vscode/steps.list`. If that was the only step of its branch, also delete the branch with `git -C work/vscode branch -D custom/<area>/<feature>`.

[Removing a step](branches.md#removing-a-step) explains how.

### 3. Set the versions

In `version.json`:

- `productVersion`: the new VSCode version with `-m1`.
- `ipcVersion`: the new VSCode version with `-m1`, because the protocol may have changed.
- `electronVersion`: at least the `target` under `nativeBuild` in `package.json` of the new version, which this shows:

```sh
git -C work/vscode show 1.128.0:package.json | grep -A 3 '"nativeBuild"'
```

If you changed `electronVersion`, get the checksums of that release:

```sh
python3 sources/vscode/steps/versions.py --update-checksums
```

Then make `integration` and check everything:

```sh
bin/integrate vscode --lock
bin/check vscode
```

### 4. Update the native modules

With `integration` checked out in `work/vscode`, compare `natives/natives.json` with VSCode's lockfiles:

```sh
git -C work/vscode switch integration
python3 -m lib.build.natives lock
```

It lists every difference. For npm packages, the message has the new version and checksum. Repeat the command until it reports a match.

- **npm packages:** update `version` under `modules`, and the entry with the checksum under `packages`.
- **Platform packages**, such as `@parcel/watcher-linux-x64-glibc`: update their entries under `packages` too.
- **Node.js:** update `nodeVersion`, and the URL and checksum of every `node-*` download. The checksums are in `SHASUMS256.txt` next to the files, on `nodejs.org/dist/v<version>/` and, for the musl builds, on `unofficial-builds.nodejs.org/download/release/v<version>/`. Write them as `sha256-<hex>`.
- **pnpm:** update the URL and checksum of every `pnpm-*` download to the version under `packageManager` in `package.json`. The checksums are at the start of `pnpm-lock.yaml`, in the entries `@pnpm/exe.<system>`.
- **kerberos:** the macOS and glibc builds are downloads from the project's GitHub releases, with an entry for each system under `downloads`.
- **Modules with a recipe** in `natives/recipes`: compare the recipe with the `binding.gyp` of the new version, and update sources, defines, and the version of `node-addon-api`, which is the one in `remote/pnpm-lock.yaml`.
- **A native package that is not listed:** add it to `modules` when Aether ships it, or to `notShipped` with the reason when it does not.

### 5. Follow with xterm.js

VSCode may use another version of xterm.js now. `bin/check` tells you:

```sh
bin/check xterm
```

If it reports a difference, rebuild the branches of xterm.js on the version that VSCode uses. Conflicts work as in step 1.

```sh
bin/rebuild xterm
```

Set `xtermVersion` in `version.json` to the new base version with `-m1`. Then [publish xterm.js](#publishing-xtermjs) and [switch VSCode to it](#switching-vscode-to-a-new-xtermjs).

### 6. Build and test

Commit the changes in this repository, and build:

```sh
bin/build
```

Every package is checked, and the servers that can run on your machine are started. [Building](building.md#checking-packages) explains how to check the others. If native modules changed, also run the load tests on each system you can, with the server's own Node.js:

```sh
work/out/aether-reh-linux-x64/node natives/load-test.cjs work/out/aether-reh-linux-x64
```

Then start the app and connect it to a new server.

### 7. Publish

Push the branches, then this repository. [Publishing branches](branches.md#publishing-branches) explains what to do when GitHub rejects the push.

```sh
git -C work/vscode push --force-with-lease origin 'refs/heads/custom/*' integration
```

Then continue with [Releasing](#releasing).

## Publishing xterm.js

1. Set `xtermVersion` in `version.json`. A version that was published is never changed, so every change needs a new number after `-m`.
2. Make and check `integration`, and commit:

   ```sh
   bin/integrate xterm
   bin/check xterm
   git commit -m "Set the xterm.js version to <version>" version.json sources/xterm
   ```

3. Make the release branch, and commit the lock file it writes:

   ```sh
   bin/release xterm
   git commit -m "Release xterm.js <version>" sources/xterm/source.lock
   ```

4. Run the two push commands that `bin/release` prints. The first one publishes the release branch, the second one a tag:

   ```sh
   git -C work/xterm push origin release/<version>
   git -C work/xterm push origin release/<version>:refs/tags/<version>
   ```

5. Make the tarball, with the Node.js version of the build. [Using the downloaded Node.js and pnpm](building.md#using-the-downloaded-nodejs-and-pnpm) explains how to get it.

   ```sh
   git -C work/xterm switch release/<version>
   work/xterm/bin/release_tarball.sh
   ```

6. Upload it to a new GitHub release:

   ```sh
   gh release create <version> work/xterm/build/xtermjs.tar.gz --repo jamestut-vscode/aether-xterm --verify-tag --title <version> --notes ""
   ```

GitHub can answer with an error 404 for the new file for a minute or two. Wait until it can be downloaded before you switch VSCode to it.

Publish the custom branches and `integration` of xterm.js as well:

```sh
git -C work/xterm push --force-with-lease origin 'refs/heads/custom/*' integration
```

## Switching VSCode to a new xterm.js

The step `custom-xterm`, the first commit of `custom/workbench/terminal`, has the URL of the release and its checksum. Run this in `work/vscode`, with [the Node.js and pnpm of the build](building.md#using-the-downloaded-nodejs-and-pnpm) and with a branch checked out. Replace both occurrences of `<version>`:

```sh
git checkout --detach custom/workbench/terminal~1
pnpm add --workspace-root --lockfile-only --ignore-scripts --save-exact "@xterm/xterm@https://github.com/jamestut-vscode/aether-xterm/releases/download/<version>/xtermjs.tar.gz"
git commit --amend --no-edit --no-verify package.json pnpm-lock.yaml
git cherry-pick custom/workbench/terminal
git branch -f custom/workbench/terminal HEAD
git checkout -
```

The last command returns to the branch that was checked out before. `git show custom/workbench/terminal~1` should only change `package.json` and `pnpm-lock.yaml`, and only the entries of `@xterm/xterm`.

Then, from the root of this repository:

```sh
bin/integrate vscode --lock
bin/check vscode
git commit -m "Use xterm.js <version>" sources/vscode/source.lock
```

## Releasing

A complete release has all packages. The Mac app needs macOS, so make it on a Mac.

1. Set `productVersion` in `version.json` to a version that has not been released. If the app and the server are no longer compatible with the last release, set `ipcVersion` to the same version.
2. Make and check the source, and commit everything. `bin/release` refuses to run with uncommitted changes here.

   ```sh
   bin/integrate vscode --lock
   bin/check vscode
   git commit -m "Set the version to <version>" version.json sources/vscode
   ```

3. Make the release branch, and commit the lock file it writes:

   ```sh
   bin/release vscode
   git commit -m "Release <version>" sources/vscode/source.lock
   ```

4. Build all packages. If you already built the same source from `integration`, it has the same commit and nothing is compiled again.

   ```sh
   bin/build
   ```

5. Publish the source, then this repository:

   ```sh
   git -C work/vscode push origin release/<version>
   git push
   ```

6. Create a GitHub release in this repository, with `<version>` as the tag, and upload the eight `.tar.xz` files from `work/out`.
