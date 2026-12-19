# Vendored apps

This folder holds third-party macOS apps that GhostDesk can use in a monitor. Each app keeps its own license and is not modified.

## TinyRecorder 1.9.0

- App: `tinyrecorder/TinyRecorder.app`
- Source: [Aaru1801/TinyTask-macOS](https://github.com/Aaru1801/TinyTask-macOS), tag `v1.9.0`
- Release file: `TinyRecorder-1.9.0.zip`
- SHA-256 of the release file: `57f7ab1aa769f46bcddb9ec89303b1b831a17faeb599dcc70d84be98ee9f629d`
- License: MIT, see `tinyrecorder/LICENSE`

This is an archival copy of the unmodified release build from the zip above. The `__MACOSX` metadata folder from the zip is not included. The GhostDesk installer still downloads the official release from GitHub and checks the same SHA-256; it does not read this folder.

The bundle has no user data and no credentials. Like the public upstream release, the compiled binary embeds the upstream author's build metadata (name, email address and build path).
