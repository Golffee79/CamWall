# CamWall

[![GitHub Sponsors](https://img.shields.io/badge/Sponsor-GitHub%20Sponsors-ea4aaa?logo=githubsponsors&logoColor=white)](https://github.com/sponsors/Golffee79)

**A lightweight, local-first CCTV wall viewer for Windows and Linux.**

Manage multiple NVRs, watch up to 16 cameras at once, arrange custom presets, and rotate through camera pages on a dedicated monitoring display.

**Version:** 0.1.0-rc.1 · Source-only distribution candidate · No binary downloads



![CamWall monitor showing a 4x4 grid of synthetic video streams](docs/screenshots/monitor.png)

## Features

- Multi-recorder monitoring: Dahua RTSP and experimental DVRIP/Xiongmai support.
- 1×1, 2×2, 3×3 and 4×4 grids, fullscreen and single-camera focus.
- Drag-and-drop camera arrangement, named presets and rotation playlists.
- Camera search, local camera names and per-tile FPS.
- Excel import/export of recorders, camera names, presets and rotation.
- Optional login persistence using the operating system credential vault.
- Local playback only: no recording, cloud upload, network discovery or device configuration writes.

## Installation

You need Python 3.12 (recommended), Git, and authorized access to your NVRs.

### Windows — run from source

Install [Python](https://www.python.org/downloads/windows/) and [Git](https://git-scm.com/downloads/win). Open PowerShell:

```powershell
cd camwall
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m camwall
```

### Linux — run from source

For Debian/Ubuntu-based systems, install Python 3, venv, Git and Qt runtime libraries:

```bash
sudo apt install git python3 python3-venv libegl1 libopengl0 libxkbcommon-x11-0
cd camwall
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m camwall
```

For other distributions, install equivalent Qt runtime dependencies. Remembered credentials require a supported desktop Secret Service/libsecret vault on Linux.

### Build a standalone Windows application

From the cloned repository, with Python 3.12 installed:

```powershell
powershell -ExecutionPolicy Bypass -File scripts/build_windows.ps1
```

The script installs build dependencies, runs regression tests, builds the application and checks the frozen decoder and GUI. Open `dist\CamWall\CamWall.exe`. Keep the entire CamWall directory together, including the decoder and bundled libraries.

For a local Linux build:

```bash
.venv/bin/python -m pip install -r requirements-build.txt
.venv/bin/python -m PyInstaller --noconfirm --clean packaging/CamWall.spec
./dist/CamWall/CamWall
```

No installer or binary is publicly published at this stage.

## Quick start

### 1. Add a recorder

Open **Recorders → Add NVR**. Enter the recorder IP or hostname (without a URL or port), select its protocol, enter your authorized account credentials, and specify the first channel and channel count.


![Add NVR dialog](docs/screenshots/add-nvr.png)

Use **Test connection** to check service reachability. This does not verify login or video playback. Enable the remember-password option only on a trusted computer if you want credentials restored after restarting.

### 2. Manage your recorders


![Recorder management screen with demonstration recorders](docs/screenshots/recorders.png)

Use **Edit** to update a recorder or **Monitor** to view its channels. Search and bulk selection help manage larger inventories. Deleting a recorder removes it from the local configuration only.

### 3. Watch your cameras

Return to **Monitor** and click **Connect**. Choose a grid size, use the page arrows to browse cameras, or click a tile to focus on one camera. Use **Back to grid** to return. The fullscreen button is at the upper right.

Camera Sources supports search, collapsing recorder groups and dragging channels onto tiles. Camera names can be edited locally. Click **Stop** to disconnect.

### 4. Create a preset

In the Monitor sidebar, select **Presets → New**. Choose a grid, arrange camera channels from the source list, name the preset and save it. Presets can contain cameras from different recorders.


![Inline preset editor](docs/screenshots/preset.png)

### 5. Set up automatic rotation

Open **Playlist** in the Monitor toolbar. Select the current view, all cameras or selected presets, configure their order and choose an interval (5–30 minutes). Enable **Auto rotate** to start paging automatically.


![Rotation playlist dialog](docs/screenshots/playlist.png)

### 6. Import or export configuration

Open **Recorders → Import → Excel template** to get an editable workbook. Fill in the Recorders sheet and optional camera names. Import the workbook, review the changes and optionally save the imported logins in the local credential vault.


Use **Recorders → Export** to save recorders/cameras and presets/rotation as an Excel workbook. Credentials are excluded unless explicitly selected. **Excel passwords are plaintext:** keep these files private. Legacy .camwall backups remain importable with their original passphrase.

| Import configuration | Export Excel |
| --- | --- |
| ![Import configuration dialog](docs/screenshots/import.png) | ![Export Excel dialog](docs/screenshots/export.png) |

If Windows refuses to overwrite a workbook, close it in Excel and click **Retry**, or choose **Save As**.

## Supported protocols and limitations

| Protocol | Status |
| --- | --- |
| Dahua RTSP (TCP 554) | Supported adapter; compatibility varies by recorder |
| DVRIP/Xiongmai (TCP 34567) | Experimental; real hardware validation remains necessary |

The largest grid opens up to 16 streams per page. More configured cameras are available through paging. CamWall uses adaptive preview quality and bounded reconnection attempts; actual FPS and loading times depend on the recorder, network and host computer.

Use only devices you own or are authorized to access. Do not expose NVRs directly to the public Internet or rely on CamWall as the sole safety-monitoring system.

## Testing and development

Linux:

```bash
QT_QPA_PLATFORM=offscreen .venv/bin/python -m unittest discover -s tests -v
```

Windows PowerShell:

```powershell
$env:QT_QPA_PLATFORM = "offscreen"
$env:CAMWALL_SOAK = "0"
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

See [performance](docs/PERFORMANCE.md), [stream recovery](docs/STREAM_RECOVERY.md) and [reliability](docs/RELIABILITY.md) for technical details. Regenerate the documentation screenshots with `python scripts/capture_readme.py` from an environment with project dependencies installed; it uses isolated temporary settings and synthetic streams.

## License and release status

See [third-party notices](THIRD_PARTY_NOTICES.md) and [codec build instructions](docs/CODEC_BUILD.md). Frozen/offline binary distribution remains blocked pending license and native-component review. Source-based online installers are available as previews.

Frozen/offline binary redistribution and long-duration hardware validation remain separate release gates.


CamWall original source is licensed under GPL-3.0-only; see [LICENSE](LICENSE). Dependencies are installed separately from their upstream package repositories and retain their own terms. No third-party wheel, runtime, installer or AppImage is distributed with this source package. Local builds are not approved for redistribution.

## Online installers (preview)

See [online package instructions](packaging/online/README.md). Online packages require Python 3.12/3.13 and internet on first launch. Linux also requires squashfs-tools and system Qt prerequisites. Frozen/offline distributions remain under review.

## Support development

CamWall is free and open source. If you find it useful, you can support its continued development, maintenance, testing and documentation through [GitHub Sponsors](https://github.com/sponsors/Golffee79).

Sponsorship is entirely optional. All CamWall features remain available to everyone without payment.
