# Aether

<p align="center">
  <img src="assets/icon.png" alt="Aether icon" height="128">
</p>

Aether is a fork of [Visual Studio Code OSS](https://github.com/microsoft/vscode) with my personal modifications, particularly tailored to significantly enhance the remote development experience. Additionally, it includes numerous quality-of-life improvements that cannot be implemented as an extension and are not approved by the upstream maintainers.

**NOTE:** CLI is now named `ae` instead of `code`. To use it in a terminal on the Mac, run **Shell Command: Install 'ae' command in PATH** from the command palette.

## Installation

Aether has a desktop app for Macs with Apple silicon, and a remote server, the REH (Remote Extension Host), for macOS and Linux. The app contains everything for connecting to a server. Download them from the [releases page](https://github.com/jamestut-vscode/aether/releases):

| Package | For |
| --- | --- |
| `Aether-darwin-arm64.tar.xz` | The app, for macOS 12 or later on Apple silicon |
| `aether-reh-darwin-arm64.tar.xz` | REH for macOS 13.5 or later on Apple silicon |
| `aether-reh-linux-x64.tar.xz` | REH for Linux x64 with glibc 2.28 or later (e.g., Enterprise Linux 8, Debian 10, Ubuntu 20.04) |
| `aether-reh-linux-arm64.tar.xz` | The same for Linux arm64 |
| `aether-reh-linux-alpine.tar.xz` | REH for Alpine Linux x64, which needs the package `libstdc++` |
| `aether-reh-alpine-arm64.tar.xz` | The same for Alpine Linux arm64 |
| `aether-reh-linux-portable-x64.tar.xz` | REH for Linux x64 with an older or unusual libc (e.g., Enterprise Linux 7, Ubuntu 18.04) |
| `aether-reh-linux-portable-arm64.tar.xz` | The same for Linux arm64 |

If you are not sure which Linux package fits, use the portable one. It brings its own system libraries.

### Mac app

The app is not signed. Extract the archive and run `macos-self-sign.command`, which is next to the app, before you start the app for the first time. It signs the app on your Mac:

```sh
tar xf Aether-darwin-arm64.tar.xz
./Aether-darwin-arm64/macos-self-sign.command
```

Then move `Aether.app` to your Applications folder. Do the same again after every update.

### Remote server

Extract the archive anywhere on the remote computer. There is nothing else to install. [Remote Development](#remote-development) explains how to start it and connect to it.

## Changes compared to commercial Visual Studio Code

While Aether is based on [Visual Studio Code](https://code.visualstudio.com), it differs from the commercial version in the following ways:

- **No GitHub extensions.** GitHub's official extensions will not be included in Aether.
- **Extensions come from Open VSX.** Aether uses [Open VSX](https://open-vsx.org) instead of Microsoft's marketplace, and does not verify the signatures of extensions.
- **Separate settings and extensions.** Aether does not share them with other installations of Visual Studio Code.
- **No Microsoft or GitHub sign-in.** The authentication providers for both are not included, so extensions that ask for a Microsoft or GitHub account cannot sign in.
- **No Copilot.** GitHub Copilot is not included, and the built-in AI features are turned off by default (`chat.disableAIFeatures`). The Agents window is not included, so `--agents` and links to it open a normal window.
- **No macOS managed preferences.** Policies that an organization sets with a configuration profile are ignored.
- **Legacy libc Linux REH support.** The REH package includes builds for Linux distributions with legacy libc (e.g., Enterprise Linux 7, Ubuntu 18.04).

### VSDA

VSDA (IYKYK 🙂) is no longer supported in Aether. Microsoft's extensions that expect it will refuse to work. Consider these alternatives:

- **PyLance** → [basedpyright](https://open-vsx.org/extension/detachhead/basedpyright)
- **Microsoft C++ Extension** → [clangd](https://open-vsx.org/extension/llvm-vs-code-extensions/vscode-clangd)

## Remote Development

Remote development is natively supported on this project, eliminating the need for additional extensions. Execute the REH on the remote computer you intend to use for development, then connect using one of the **REH Connector** commands from the command palette.

### Connecting over SSH

With `bin/launcher`, the REH starts when you connect. Use an address like this one, with the path where you extracted the package:

```
pipe+ssh james@example.com /home/james/aether-reh-linux-x64/bin/launcher
```

SSH must be able to log in without asking for a password. The server listens on a Unix socket in `~/.aether-server` and stops by itself 30 seconds after it is no longer in use. `bin/launcher --help` lists its options.

### Running the server yourself

Add `--daemonize` to keep the server running in the background:

```sh
aether-reh-linux-x64/bin/aether-server --daemonize --port 8000
```

It prints the PID of the server. By default the server only accepts connections from the same computer, so reach it through an SSH tunnel, for example with `ssh -L 8000:localhost:8000 james@example.com`, and connect to `tcp+localhost:8000`.

**The server does not ask for a connection token by default.** Everyone who can reach its port, including other users of the same computer, can use it with your permissions. Use `--socket-path <path>` to listen on a Unix socket instead of a port, or set a token with `--connection-token-file <path>`. `bin/aether-server --help` lists all options.

[This document](https://github.com/jamestut-vscode/vscode-remote-resolver) describes the other ways to connect and the format of addresses, including the one for a token.

### Compression

Connections to the REH are compressed, so `ssh -C` is not needed. Only forwarded ports are not compressed, and `ssh -C` can still help with those.

To turn compression off, for example on a fast network, start the server with `--disable-websocket-compression`. You can also add the option after `bin/launcher` in a `pipe+ssh` address. It then only applies when the launcher starts the server, not when the server is already running.

### Versions

The app and the REH must have the same **IPC version**, but not the same Aether version. The app shows it in its About dialog, and the REH shows it with `bin/aether-server --help`.

### Improvements

Some notable improvements to the remote development capabilities are:

- **Session persistence.**  
  The remote component of this project operates independently on the remote computer. Therefore, there is no need to reload your remote workspace's window after a disruption to the network's connectivity. Sessions are kept for 24 hours after a disconnection, which `--reconnection-grace-time` of the server changes.
- **Instant reconnection.**  
  Using operating system's native communication primitives instead of Chromium's, instantaneous and reliable reconnection can be achieved.
- **User interface optimized for reconnection.**  
  The user interface is optimized for this project's remote development capabilities. Reconnection prompts are now minimal and do not steal focus.
- **Clean closing of remote windows.**  
  Closing a remote window also ends its session on the server. If the connection is lost, the window reconnects first. To close it without waiting, click **Close Now** (or **Quit Now**) in the dialog. The session then stays on the server until the time for reconnecting has passed.
- **Multiple transport methods.**  
  It is possible to connect to the REH using several different connection methods. Refer to [this document](https://github.com/jamestut-vscode/vscode-remote-resolver) for more details.
- **Typing without delay in remote terminals.**  
  Characters appear dimmed as you type them, until the server's answer replaces them. When a program does not show what you type, such as at a password prompt, the characters are not drawn, or disappear with the server's answer. Full-screen programs such as `vim` and `tmux`, and `ssh` sessions to a computer that takes longer than about 20 ms to answer, show your typing at their usual speed. Set `terminal.integrated.localEchoEnabled` to `off` to turn it off.

  If characters flicker when you use `ssh` inside a remote terminal, it is because OpenSSH 9.5 and newer delay what you type to hide its rhythm. To turn that off, add this to `~/.ssh/config` on the computer where you run that `ssh`:

  ```
  Host *
      ObscureKeystrokeTiming no
  ```

  On computers that also have an older OpenSSH, put `IgnoreUnknown ObscureKeystrokeTiming` above it.
- **Legacy libc Linux REH support.**  
  The REH package includes builds that support Linux distributions with legacy libc (e.g., Enterprise Linux 7, Ubuntu 18.04).

## Other Changes

- **Updated built-in terminal.**  
  The built-in terminal uses [my modified version of xterm.js](https://github.com/jamestut-vscode/aether-xterm). The mouse always selects text and scrolls back, even in programs that use the mouse themselves, such as `tmux` and `vim`. Turn on `terminal.integrated.allowMouseReporting` to let those programs have the mouse. Selecting text in a link while you hold the key that opens links (Cmd, or Option if `editor.multiCursorModifier` is set to `ctrlCmd`) no longer opens the link.
- **Enable proposed API for all extensions.**  
  All extensions can now use proposed APIs without having to run this version of VSCode with a special command line argument.
- **Non intrusive autocomplete.**  
  Just type or copy-paste the file or folder path you want to open, even on high latency connections to Remote Extension Host! The auto-complete feature won't interfere with what you've already typed or pasted!
- **No automatic expansion of minimized editor group**  
  When an editor group is at its minimum size, focusing on it won't automatically expand it.
- **Unified recently opened list**  
  The "recently opened" list is unified across all remotes. Selecting an item from that list will open it on the remote that the current window is connected to.
- **Allow extensions to access large files**  
  Extensions can now access large files. Enable the **Large File Sync** setting (`editor.largeFileSync`) to activate this feature.
- **Hidden side bars and panel.**  
  Every window starts with the side bars and the panel hidden, even if they were open when you last used the folder or workspace. Only **Developer: Reload Window** keeps them open.
- **Copy file name actions.**  
  Context menu actions copy the name of a file, or its name or path with the current line number.

## Building

See [CONTRIBUTING.md](CONTRIBUTING.md) for how to change and build Aether.
