# CamWall performance & stability — 30 NVR / 450+ inventory

**Status:** Software performance improvements landed on an isolated feature
branch. All tests/benchmarks described below are local, offline and read-only
to the NVR estate. **Hardware decoding and 24-hour live NVR soak have not been
certified.** Do not claim that all 450 live feeds have been validated.

## Scope

CamWall can list up to 1000 camera profiles. The GUI currently renders at most
16 live tiles (4×4) on a given page; rotating through approximately 29 pages
does NOT open 450 NVR channels at once. No recording, PTZ, NVR configuration or
credential writes are required.

## Changes in this branch

1. **Actual viewer telemetry.** The wall's top-right status reports mean
   delivered/displayed FPS and number of stale video inputs. Hover to inspect
   frame age, status and per-channel FPS; the tooltip also reports combined
   CamWall/child decoder process CPU percentage and RSS. CPU 100% refers to
   **one logical CPU**, not all system cores. Samples are local only and do
   not contain or save images, stream URLs, or credentials.
2. **Adaptive output target.** For 1×1: 1280×720 at up to 15 FPS; 2×2:
   640×360 at up to 12 FPS; 3×3: 480×270 at up to 10 FPS; 4×4: 480×270
   at up to 8 FPS. These are **output caps, not guaranteed rates**. The
   decoder must still decode incoming compressed frames, so this alone
   does not reduce source bit-rate or hardware demand.
3. **DVRIP Extra1 opt-in.** To pilot a verified compatible Hi-View/Xiongmai
   recorder, start CamWall with `CAMWALL_DVRIP_SUBSTREAM=1`. The DVRIP
   2×2/3×3/4×4 grid requests `Extra1`; a focused 1×1 still uses `Main`.
   Default remains `Main` for backwards compatibility. Certain DVRIP
   devices reject `Extra1` or implement their sub-stream differently.
   A rejection is safe (read-only), but it will not display until reverting
   to Main or verifying a working substream. The environment variable is
   intentionally an explicit operator pilot switch, not a silent change to
   all 30 recorders.
4. **Dahua standard RTSP already uses** `subtype=1` in grids and
   `subtype=0` in 1×1. No login, NVR settings or camera firmware changes.
5. **Staged manual and automatic connection establishment.** Maximum four
   concurrently starting streams across the viewer and maximum two per NVR,
   with manual starts paced at least 400 ms and the existing auto-start
   pacing preserved. These limits count *unconfirmed handshakes*; a
   successfully displaying stream releases its handshake slot without
   stopping live video. This is distinct from the maximum 16 live streams.
   Other NVRs can continue while one host is busy or cooling down.
6. **Capacity-sensitive failures.** `MONITOR REJECTED`,
   `NVR MONITOR REJECTED`, `NVR CLAIM FAILED` and
   `NVR MONITOR START FAILED` trigger a conservative 30-second minimum
   retry pause. Such failures MAY indicate too many sessions but are not
   proof of a particular NVR limit. Explicit authentication failures stop
   retries immediately; normal recoverable failures remain bounded.
7. **Avoidable RGB memory copy eliminated.** DVRIP decoder uses the
   VideoPlane buffer protocol when letterboxing RGB frames. QImage still
   detaches the final frame to preserve memory safety. Old frames are dropped
   by the worker's single-latest-frame buffer to avoid UI backlog.

## Repeatable, safe offline benchmarking

```bash
cd ~/projects/camwall-py
QT_QPA_PLATFORM=offscreen .venv/bin/python -m unittest discover -s tests -q
.venv/bin/python scripts/benchmark_offline.py --seconds 8 --streams 16
# Optional overnight synthetic-only trial; run explicitly under operator control
.venv/bin/python scripts/benchmark_offline.py --seconds 86400 --streams 16
```

The benchmark uses synthetic `testsrc2` in the local machine only and
creates an in-memory inventory of 30 fictitious recorders / 450 cameras.
It does **not** measure NVR interoperability, network throughput, real codec
distribution, real device connection limits, or the full Qt live rendering
path. It never opens any network socket.

On a Linux development workstation, 2026-11-25:
- 4 synthetic workers, 5.05 s: 40/40 frames delivered to UI reader on each.
- 16 synthetic workers, 8.07 s: 64/64 frames delivered to UI reader on each,
  all stopped cleanly.
- Qt offline 450-camera UI with 4 synthetic active streams: about 7.9
  displayed FPS average, 0 stale, combined CPU/RAM diagnostics populated.
  These numbers reflect synthetic inputs, NOT real surveillance feeds.
- AMD Vega VAAPI supports H.264/H.265 per local `vainfo`. A 3-second local
  H.264 file decoded successfully with FFmpeg VAAPI (0.27 s) and the
  regular software path (0.18 s). This micro-benchmark is too small for
  a performance claim and does not include GPU-to-Qt frame transfer.
  Therefore **no unverified hardware decode path was enabled by default**.

## Live deployment acceptance checklist (not yet executed)

Run only against administrator-approved cameras and with a designated NVR
maintenance/testing window if needed.

- Compare 5 authorized working cameras in CMS/Smart viewer and CamWall,
  including Dahua RTSP and Hi-View DVRIP. Verify mainstream and substream,
  channel mapping, H.264/H.265, aspect ratio and image completeness.
- Start with one NVR / 2 channels, expand to 4, 9 and 16 while watching
  FPS, age, process CPU/RSS, connection errors, live session counts and
  NVR's own load/status. If `MONITOR REJECTED` rises, reduce concurrent
  sessions and review limits rather than raising retry counts.
- Pilot `CAMWALL_DVRIP_SUBSTREAM=1` only with supported Hi-View devices;
  immediately revert to Main if any channel fails to start or is distorted.
- Exercise 1×1 focus, 4×4 grid, drag reassign, Auto Rotate, startup and
  Stop; confirm no secret leakage, no duplicate workers and no NVR writes.
- Verify network outages, power-cycled NVRs, wrong credentials, delayed
  keyframes and timeouts with a safe mock environment first.
- Perform an 8–24-hour supervised **real-feed** soak after a short pilot,
  recording delivered FPS, stale counts, reconnect frequency and RAM growth.
  The synthetic overnight benchmark does not replace this test.
- Only then expand to 30 NVR / 450+ inventory. Run no more than 16 actual
  video streams per viewer at once unless a separate design is approved.

## Motion detection

Not part of this release. Client-side pixel-difference or ML analysis would
require decoding frames from many additional channels, increasing load.
Use device/NVR metadata events later only where verified read-only APIs
permit it; do not interpolate or fabricate surveillance video frames.

## Limitations still open

- Hardware-accelerated decode for live RTSP/DVRIP and zero-copy GPU/Qt
  rendering need an independent tested backend, supported on Linux/Windows.
- DVRIP still has one subprocess/session per displayed channel; the viewer
  cannot assume a recorder supports 16 simultaneous monitor sessions.
- True real-feed FPS, capacity and decoder reliability across all 30 physical
  NVRs remain unknown until authorized live testing.
