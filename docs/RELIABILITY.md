# CamWall reliability contract (pilot, 2026-11-23)

This document describes behavior implemented in the Python UI. It does **not** certify physical NVR compatibility or production readiness.

## Current stream lifecycle

- Explicit operator action is required before connecting to imported NVR sources. Demo video is local-only.
- A live view has at most **16 active workers**, including during retry. The maximum layout is 4x4; camera inventories above 16 entries are split into pages rather than requesting additional workers.
- Each worker has a one-frame mailbox: slow UI rendering drops old frames rather than building an unbounded video queue.
- If a worker produces no frame for **14 seconds** since its last frame, or since startup before its first frame, the UI shows `STALLED` and clears its last image; the worker is asked to stop.
- When a worker exits unexpectedly, the UI schedules at most **3 additional attempts**, after **2, 5 and 15 seconds**. They are not simultaneous. A subsequent failure shows `RETRY LIMIT REACHED` and requires an operator restart.
- Explicit login rejection from a DVRIP worker stops retries so an invalid account is not hammered. RTSP currently reports generic stream errors, so RTSP authentication failures cannot yet be distinguished reliably; at most 3 retries occur.
- The worker must have exited before a replacement for that tile can start. If a worker hangs and refuses cancellation, CamWall does **not** start a duplicate for that tile.
- Pressing Stop, changing a page, changing layout, filtering the camera browser, importing a new inventory and closing the window cancel pending retries. Rotation stops while a single tile is focused and when there is only one page.
- A failed or stale tile **must not continue displaying the last image as if it were live**.
- Connection details are never placed in UI error messages. The application has no recording and no database/NVR write path.

## Offline smoke result (Linux workstation, 2026-11-23)

A 5-second local 16-camera synthetic run created 16 workers, all 16 produced frames, and the preview pipeline processed 648 frames across the workers. Following Stop, 0 retiring workers remained. This measures the synthetic rendering path only; it does **not** validate NVR sockets, hardware decoding, channel identity, or sustained production load.

## Known limitations

- A frozen decoder thread that does not honor timeouts can delay shutdown. A full process-isolated decoder for every network protocol remains a future hardening item.
- Preview dimensions now scale with the selected grid (up to 1280×720 for focused 1×1 at 8 FPS; 480×270/6 FPS on 4×4). Dahua selects Main stream for 1×1 and Substream for grids; DVRIP requests Main and downsizes bounded raw frames. Existing external DVRIP worker specifications still define their own fixed frame resolution. NVR output resolution, connection stability, 16-stream performance and 55-inch display quality **remain unverified on real hardware**.
- This is a per-page retry budget, not an unlimited 24/7 recovery engine. Production requires soak tests, circuit breakers at NVR level and diagnostics across network outages.
- Protocol-to-vendor mapping, authenticated RTSP error classification and channel numbering must be verified against each vendor's working viewer.
- Do not publish this repository without documented employer ownership/licensing permission. Do not reuse internal Git history or site-specific adapters in any public release.

## Verification

Offline tests:

```sh
QT_QPA_PLATFORM=offscreen .venv/bin/python -m unittest discover -s tests -v
```

Physical verification is separate and requires authorized access and a planned maintenance window:

1. Validate one known-good channel for each supported NVR protocol; compare frame and channel with the vendor viewer.
2. Start 1, 4, 9 then 16 streams; measure first-frame latency, sustained FPS, CPU, RAM and NVR session counts.
3. Simulate network interruption without changing NVR settings; verify stale image removal, retry timing and resumed video.
4. Verify intentional Stop, page switch, focus toggle, window close and rotation release old sockets/workers.
5. Leave a 16-camera wall running for 24 hours; record leaks, stalls, retry exhaustion, false alarms and NVR-side load.

Until physical validation passes, mark the application as **pilot / not production-certified**.

## Physical validation

Device-specific operational records are excluded from this repository.
Live recorder interoperability and long-duration reliability remain separate acceptance gates.
