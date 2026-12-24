# Aether

<p align="center">
  <img src="assets/icon.png" alt="Aether icon" height="128">
</p>

Aether is a fork of [Visual Studio Code OSS](https://github.com/microsoft/vscode) with my personal modifications, particularly tailored to significantly enhance the remote development experience. Additionally, it includes numerous quality-of-life improvements that cannot be implemented as an extension and are not approved by the upstream maintainers.

**NOTE:** CLI is now named `ae` instead of `code`.

## Changes compared to commercial Visual Studio Code

While Aether is based on [Visual Studio Code](https://code.visualstudio.com), it differs from the commercial version in the following ways:

- **No GitHub extensions.** GitHub's official extensions will not be included in Aether.
- **No Microsoft authentication support.** Microsoft's authentication provider is not included: you will not be able to sign in with a Microsoft account.
- **No Copilot chat support.** GitHub Copilot chat integration is not available.
- **Legacy libc Linux REH support.** The REH package includes builds for Linux distributions with legacy libc (e.g., Enterprise Linux 7, Ubuntu 18.04).

### VSDA

VSDA (IYKYK 🙂) is no longer supported in Aether. Microsoft's extensions that expects them will refuse to work. Consider these alternatives:

- **PyLance** → [basedpyright](https://marketplace.visualstudio.com/items?itemName=detachhead.basedpyright)
- **Microsoft C++ Extension** → [clangd](https://marketplace.visualstudio.com/items?itemName=llvm-vs-code-extensions.vscode-clangd)

## Remote Development

Remote development is natively supported on this project, eliminating the need for additional extensions. Simply execute the REH component of this project on the remote computer you intend to use for development. Then, connect using one of the **REH Connector** commands from the command palette. For more detailed information on its usage, refer to [this document](https://github.com/jamestut-vscode/vscode-remote-resolver).

Some notable improvements to the remote development capabilities are:

- **Session persistence.**  
  The remote component of this project operates independently on the remote computer. Therefore, There is no need to reload your remote workspace's window after a disruption to the network's connectivity as all sessions are persisted.
- **Instant reconnection.**  
  Using operating system's native communication primitives instead of Chromium's, instantenous and reliable reconnection can be achieved.
- **User interface optimized for reconnection.**  
  The user interface is optimized for this project's remote development capabilities. Reconnection prompts are now minimal and do not steal focus.
- **Multiple transport method.**  
  It is possible to connect to the REH using several different connection methods. Refer to [this document](https://github.com/jamestut-vscode/vscode-remote-resolver) for more details.
- **Legacy libc Linux REH support.**  
  The REH package includes builds that support Linux distributions with legacy libc (e.g., Enterprise Linux 7, Ubuntu 18.04).

## Other Changes

- **Updated built-in terminal.**  
  The built-in terminal uses [my fork of xterm.js](https://github.com/jamestut/xterm.js). The differences are described there.
- **Enable proposed API for all extensions.**  
  All extensions can now use proposed APIs without having to run this version of VSCode with a special command line argument.
- **Increase input polling to max 250 Hz.**  
  The maximum input polling rate has been increased to 250 Hz (up from 120 Hz previously). However, this change only affects the maximum polling rate; if your device has a 120 Hz display, it will still be capped at 120 Hz.
- **Non intrusive autocomplete.**  
  Just type or copy-paste the file or folder path you want to open, even on high latency connections to Remote Extension Host! The auto-complete feature won't interfere with what you've already typed or pasted!
- **No automatic expansion of minimized editor group**  
  When an editor group is at its minimum size, focusing on it won't automatically expand it.
- **Unified recently opened list**  
  The "recently opened" list is unified across all remotes. Selecting an item from that list will open it in the current window.
- **Allow extensions to access large files**  
  Extensions can now access large files. Enable the **Large File Sync** settings to activate this feature.
- **Server Daemon Support.**  
  Simply add the `--daemonize` option to start the REH server as a daemon.

## Build Instructions

This repo assumes that the host system is macOS arm64. Follow these instructions:

- Ensure that either Xcode or Command Line Developer Tools are installed.
- Run `bin/setup vscode`. It clones Aether's fork of VSCode to `work/vscode` and checks out the `integration` branch, which has all of Aether's changes.
- Proceed with the usual [VSCode's build instructions](https://github.com/microsoft/vscode/wiki/How-to-Contribute).

## Packaging Instructions

`bin/build` makes the packages and a `.tar.xz` archive of each in `work/out`. It runs on macOS arm64 and on Linux arm64 or x64, after `bin/setup vscode`. It needs Python 3.9 or newer, Git 2.38 or newer, and an internet connection. Everything else, including Node.js, is downloaded to `work`.

```sh
bin/build                      # everything this machine can build
bin/build reh-linux-x64-gnu    # only one package
```

`bin/build --help` lists the packages and options. Every host can build all REH packages. The Mac app needs a macOS host with Xcode or the Command Line Developer Tools.

The Mac app is not signed. Before you start it for the first time, run `macos-self-sign.command`, which is next to the app.
