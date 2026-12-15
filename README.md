# OpenMarquee

OpenMarquee is a free, self-hosted digital signage platform for mixed fleets of
smart TVs, Android players, Raspberry Pi devices, and web browsers.

## Current build

- Upload images and videos
- Add YouTube, dashboards, RSS, IPTV, HTML, audio, PDF, and web URLs
- Create styled text-signage slides with backgrounds and animations
- Build ordered playlists with per-item durations
- Rotate one or many transition effects across each playlist
- Full-screen and split-screen playback modes
- Pair screens using a six-character code with 10-minute expiry before first successful pairing
- Add screens manually with brand, model, runtime, IP address, and notes
- Discover visible devices on the local network and add them to the fleet
- Organize media into folders and move assets between folders
- Edit screens, delete screens, stop playback, and assign playlists to one, many, or all screens
- Full-screen web player with smoother transitions and hidden control chrome
- Low-latency WebRTC screen sharing to one, selected, or all paired displays, with system audio when the browser provides it
- Direct local-file presentation for PowerPoint, Word, Excel, PDF, images, video, audio, and HTML; Office documents convert to PDF when Microsoft Office or LibreOffice is installed
- Windows source-monitor detection with separate source display and destination player selection
- Screen heartbeat and online/offline monitoring
- Admin authentication with password change and optional 10-second MFA TOTP codes
- Server-enforced 10-minute administrator inactivity logout
- Admin-only safe shutdown that stops live sharing and notifies connected players
- Rename media and rename or delete folders without deleting their contents
- Security headers and protected admin APIs
- Health endpoint, audit logs, and overview reports
- Docker, `.env` example, and Nginx reverse proxy sample config
- SQLite storage with no external cloud dependency
- Optional CyberOly License Hub validation with automatic renewal/revocation checks and offline grace caching

### CyberOly licensing

New installations include a 30-day trial. For live licensing, configure the
server-only `OPENMARQUEE_LICENSE_PROVIDER_TOKEN` when required. The current
CyberOly Worker uses `POST /api/v1/heartbeat`; OpenMarquee sends its installation
code, product name, app version, and runtime metadata. The response contains
`state.mode`, `state.status`, and `state.valid_until`, with signed payload and
update metadata. OpenMarquee also supports custom validate/activate paths for a
future multi-product API.
The server caches the last valid response for the configured offline grace
period and automatically rechecks renewal or revocation. Never put the token in
the browser, `.env.example`, or a public repository. The first installation
includes a 30-day evaluation period. Continued use requires a commercial
license; contact `info@cyberoly.com` for purchase or renewal inquiries.

## Run on Windows

### Recommended installer

The latest source update is `1.3.0`. The portable `OpenMarquee-v1.3.0-portable.zip` can be extracted and started with `OpenMarquee.exe`; writable data is stored under `%LOCALAPPDATA%\OpenMarquee`. A Setup EXE is published separately when the Windows packaging environment has Inno Setup 6 available.

The installer displays the OpenMarquee Terms and Conditions and requires acceptance before installation. Release assets include `SHA256SUMS.txt` for integrity verification. The current binaries are Microsoft Defender scanned but not digitally signed; broad Windows SmartScreen reputation requires a recognized publisher code-signing certificate.

### Run from source

```powershell
./Start-OpenMarquee.ps1
```

Open `http://localhost:8787`.

For a new installation, set the admin and super-admin passwords through the
environment before first start. If they are omitted, OpenMarquee generates
strong bootstrap credentials in the local `data/` directory; rotate them after
first login. Never publish bootstrap files or production secrets.

After the first login, change the admin password from the admin header and
enable MFA. Authenticator codes rotate every 10 seconds.

To use another computer or Raspberry Pi on the same network, open:

```text
http://YOUR-PC-IP:8787/player?code=ABC123
```

Use the screen pairing code in place of `ABC123`.

On every new installation, OpenMarquee sends a non-blocking registration
heartbeat when the server starts. Administrators can also use the heartbeat
icon in Settings to retry registration and refresh the live license status.
The first heartbeat may appear in the License Hub as an unnamed installation;
the installation code shown in Settings is the permanent identifier for that
machine.

The same paired code can be opened in multiple browsers or tabs. Every player receives the same assigned content, while only an authenticated administrator can stop sharing, change playback, or shut down OpenMarquee.

## Administrator controls

- The Admin Panel signs out after 10 minutes without keyboard, mouse, or touch activity.
- The header power button safely stops live sharing and shuts down OpenMarquee, not the computer.
- Restart the software from the OpenMarquee Desktop shortcut.
- Media names can be edited from each media card.
- Folder names and deletion are available from the folder-management button. Deleting a folder moves its media to Unfiled.

Managed player notes and Raspberry Pi autostart setup live in:

- `players/README.md`
- `players/raspberry-pi/install-kiosk.sh`
- `players/android-tv/README.md`

Production deployment guidance lives in:

- `PRODUCTION.md`
- `deploy/nginx/openmarquee.conf`
- `docker-compose.yml`
- `.env.example`

License issuance and renewal procedures live in `LICENSE_OPERATIONS.md`.

## Roadmap

Dedicated Android TV APK packaging, Raspberry Pi image, template designer,
advanced schedules, document-to-speech voice workflows, multilingual
administration, roles, approvals, emergency override, and bandwidth-aware media
variants.

## License

OpenMarquee is proprietary software. New installations include a 30-day free
evaluation period. Continued use requires a commercial license. Modification,
copying, redistribution, sublicensing, resale, and bypassing activation are not
permitted without written authorization. For licensing inquiries, contact
`info@cyberoly.com`. See [`LICENSE`](LICENSE) for the complete terms.
