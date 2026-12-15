# OpenMarquee 1.3.0

## Security and operations hardening

- Removed source-level super-admin password fallback for new installations.
- Added generated bootstrap credentials and super-admin password rotation.
- Added MFA coverage for super-admin login when MFA is enabled.
- Added login throttling and trusted-proxy-aware client IP handling.
- Enforced upload size limits while streaming, before oversized files are fully stored.
- Added stronger browser isolation and HTTPS transport headers.
- Added live service, database, uptime, and security indicators in Settings.

This update also includes the earlier text-ad fixes from the 0.3.2 maintenance release.

## Fixes

- The Create text ad button now opens a new campaign instead of incorrectly treating the click event as an existing media record.
- Text ads can be created with a blank slide name and automatically use the name `Text slide`.
- Existing text campaigns can be saved after their name is cleared.
- Structured API validation errors now display readable field messages instead of `[object Object]`.
- Text create and edit flows were verified through both the API and the actual Media Library dialog.

## Downloads

- `OpenMarquee-Setup-v1.3.0.exe`: recommended Windows installer after the release build is published.
- `OpenMarquee-v1.3.0-portable.zip`: extract and run `OpenMarquee.exe` without installation.

The release build is scanned with Microsoft Defender and includes `SHA256SUMS.txt`. The binaries are not digitally signed; broad Windows SmartScreen reputation requires a recognized code-signing certificate.
