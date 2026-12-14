# Security Policy

Please report security concerns privately to the repository owner rather than
publishing an exploit in an issue.

## Current hardening

- authenticated admin APIs
- password-change flow
- optional TOTP MFA with a 10-second rotation window
- signed session cookies
- browser hardening headers and content security policy
- optional trusted host allow-list with `OPENMARQUEE_TRUSTED_HOSTS`
- configurable upload size limit with `OPENMARQUEE_MAX_UPLOAD_BYTES`
- login throttling after repeated failures
- streamed upload enforcement so oversized files are rejected before they are fully stored
- separate super-admin credential rotation and MFA coverage
- signed installation-bound license keys
- optional CyberOly live license validation with cached offline grace
- vendor portal password recovery with one-time, 10-minute email OTPs

## Production guidance

- set `OPENMARQUEE_ADMIN_PASSWORD` and `OPENMARQUEE_SUPER_ADMIN_PASSWORD` before first production start, or protect the generated bootstrap files and rotate both passwords immediately
- enable MFA for the admin account
- keep the super-admin account private and use it only for licensing and security administration
- configure `OPENMARQUEE_LICENSE_PROVIDER_TOKEN` only on the server; never place it in browser code or GitHub
- configure the exact CyberOly validate/activate API paths supplied by the license portal owner
- use a short-lived, product-scoped CyberOly API token where supported and rotate it if it is exposed
- keep the provider response authoritative: `valid`, `status`, and `expires_at` are required; revocation must return `valid: false`
- protect the vendor recovery mailbox and Authenticator account; recovery OTPs are single-use and should never be shared
- understand that no local license can be made impossible to copy; live validation, installation binding, server-side secrets, and revocation are the protection layers
- place OpenMarquee behind TLS if exposed outside the local network
- keep managed players on a restricted VLAN where possible
- prefer dedicated kiosk runtimes for Raspberry Pi, Android TV, Fire TV, or mini PCs
