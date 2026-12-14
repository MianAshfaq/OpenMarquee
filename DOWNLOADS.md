# Download OpenMarquee

Compiled applications are published under GitHub Releases rather than committed to the source-code tree.

## Windows

- [Portable ZIP](https://github.com/MianAshfaq/OpenMarquee/releases/latest/download/OpenMarquee-v0.3.3-portable.zip)
- [SHA-256 checksums](https://github.com/MianAshfaq/OpenMarquee/releases/latest/download/SHA256SUMS.txt)
- [Release page](https://github.com/MianAshfaq/OpenMarquee/releases/latest)

The portable ZIP must be extracted before `OpenMarquee.exe` is started. The `0.3.3` source update is ready; the Setup EXE will be published after the Windows build machine has Inno Setup 6 available.

The `release` directory is intentionally excluded from source control because it contains generated binary files. Release downloads are attached to the GitHub release so users receive versioned files with published SHA-256 digests.

The release build runs Microsoft Defender against the installer and portable archive. Windows may still display a SmartScreen warning because the project does not yet have a commercial publisher code-signing certificate.
