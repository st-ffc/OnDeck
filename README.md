# OnDeck — Self-Hosted Digital Signage Platform

Self-hosted digital signage CMS, scheduler, emergency-alert controller, and Raspberry Pi 4B / 5 kiosk player with drop-in Yodeck API v2 compatibility.

## Features

- **Server (`server/`):** FastAPI + SQLite (WAL) + WebSockets
  - Clean dashboard with screen status, dynamic screen-group overview map, media library with thumbnails & dayparting, drag-and-drop playlist builder, WYSIWYG layout editor (with inline text editing, partial word formatting, shapes, layers, and 4K scaling), weekly calendar scheduler, emergency alerts, and audit log.
  - Fullscreen browser player (`/player/{screen_id}`) supporting looping video/image playlists, transitions (`fade`, `dip_to_black`, `slide_left`, `slide_right`, `slide_up`, `zoom`), standalone top-level web apps via loopback CDP, and multi-region HTML overlays.
  - HTTP Range streaming (`/media/{media_id}`) and `ffmpeg`-generated thumbnails (`/media/{media_id}/thumb`).
  - Optional Active Directory (LDAPS) authentication with two roles (full admin vs. content/schedule editor).
  - **Yodeck API v2 compatibility** (`/api/v2/...`) for automated emergency broadcasts and integrations.
- **Pi Player Agent (`player/`):** Stdlib-only Python 3.7+ compatible agent
  - **Tear-free Wayland kiosk** on Raspberry Pi OS Bookworm / Trixie using `cage` + `seatd` + `wlr-randr` + `grim` + Chromium (`--ozone-platform=wayland`, GLES/V4L2 zero-copy hardware video decode).
  - Automatic **Xorg (`xinit`) fallback** for legacy Raspberry Pi OS Buster devices (with `omxplayer` hardware decode when available).
  - Caches SHA-256 verified media locally for offline playback and serves them over `127.0.0.1:8787`.
  - Unattended auto-updates with SHA-256 verification and atomic swap.
  - Frame-0 transition curtain masking for external/alert web app loads via CDP `MutationObserver`.
- **Windows SD Card Provisioner (`provisioner/`):**
  - Generates downloadable zero-touch Windows 10/11 flasher ZIP bundles (DHCP, Wi-Fi/Ethernet, Sound OFF by default, SSH key + SNMP, `cage` + `seatd` Wayland stack).
- **Reversible Switcher (`player/ondeck-switch` & `scripts/switch_player.py`):**
  - Cleanly toggles existing Raspberry Pi players between `yodeck` and `ondeck` without deleting Yodeck files.

## Quick Start (Local Development)

```bash
cp .env.example .env
# Edit .env (set ONDECK_AUTH_ENABLED=false for quick local testing)
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/uvicorn server.main:app --host 0.0.0.0 --port 8080
```

## Configuration

All configuration is environment-driven (see [`.env.example`](.env.example)):

| Variable | Default | Description |
| --- | --- | --- |
| `ONDECK_ORG_NAME` | `Digital Signage` | Subtitle shown in sidebar brand area |
| `ONDECK_PUBLIC_URL` | `http://localhost:8080` | External server URL embedded in player configs & bundles |
| `ONDECK_AUTH_ENABLED` | `true` | Enable Active Directory (LDAPS) login |
| `ONDECK_API_TOKEN` | _(empty)_ | Bearer/Token secret for `/api/v2/...` |
| `ONDECK_JUMP_HOST` | _(empty)_ | Optional SSH jump host (`user@host`) for remote fleet actions |
| `ONDECK_ADMIN_SSH_PUBKEY` | _(empty)_ | Public SSH key authorized in provisioned Pi SD cards |
| `ONDECK_DEFAULT_WIFI_SSID` | _(empty)_ | Optional default Wi-Fi SSID in provisioning wizard |
| `ONDECK_WIFI_PSK` | _(empty)_ | Optional default Wi-Fi PSK secret |

## Raspberry Pi Kiosk Setup (Tear-Free Wayland)

On Raspberry Pi OS Bookworm / Trixie (64-bit recommended for Pi 4B / 5):

```bash
sudo apt-get update && sudo apt-get install -y --no-install-recommends \
  chromium xserver-xorg xinit x11-xserver-utils xdotool snmpd curl \
  cage wlr-randr grim seatd
sudo systemctl enable --now seatd
```

The agent automatically chooses Wayland (`cage`) when `cage` and `/run/seatd.sock` are present (and falls back cleanly to Xorg if Wayland fails to start or on legacy Buster hardware).

## Reversible Player Switching (Optional Jump Host)

```bash
# Check status
python3 scripts/switch_player.py status --host 192.0.2.50 --jump-host ops@jumphost.example.com

# Install side-by-side (does not stop existing player)
python3 scripts/switch_player.py install --host 192.0.2.50 --server https://ondeck.example.com --jump-host ops@jumphost.example.com

# Switch modes
python3 scripts/switch_player.py switch --host 192.0.2.50 --mode ondeck --jump-host ops@jumphost.example.com
python3 scripts/switch_player.py switch --host 192.0.2.50 --mode yodeck --jump-host ops@jumphost.example.com
```

## Kubernetes Deployment

Sanitized templates are provided under `k8s/`:

```bash
cp k8s/10-pvc.example.yaml k8s/10-pvc.yaml
cp k8s/20-deployment.example.yaml k8s/20-deployment.yaml
cp k8s/40-ingress.example.yaml k8s/40-ingress.yaml
cp k8s/deploy.example.sh k8s/deploy.sh
chmod +x k8s/deploy.sh
# Customize image registry, hostnames, TLS secret, and env vars, then run:
./k8s/deploy.sh
```

## Running Tests

```bash
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/pytest -q tests/test_ondeck.py
```

The test suite generates a self-contained synthetic catalog in a temporary directory and requires no external data or credentials.

## License

Released under the [MIT License](LICENSE).
