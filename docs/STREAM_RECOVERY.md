# Stream recovery pilot — 2026-11-25

Baseline stays running in the original worktree. This candidate is separate.
Observed python-dvr implementation: TCP receives may be short; socket exceptions
are swallowed; keep_alive starts a timer that reads the same socket used by
monitor reassembly; send(wait_response=False) leaves its condition acquired.
These are plausible code-level defects, not proof of the live outage cause.

Experimental transport is opt-in via CAMWALL_DVRIP_SAFE_TRANSPORT=1.
It uses exact bounded reads, bounded connect, single reader, and explicit EOF
and timeout diagnostics. It does not send periodic KeepAlive; some recorders
may require this, so do not deploy it before a supervised real-device pilot.
A protocol-aware keepalive dispatcher may be needed after verification.
Legacy transport remains default. Decoder tolerates up to 29 consecutive
InvalidDataError packets; valid decoded output resets the counter. Existing
14-second no-frame watchdog and bounded retries remain unchanged.
No device configuration changes. No production rollout or push.

Next: controlled comparison against CMS on approved affected channels, compare
baseline and candidate under identical grid/stream settings; verify session
lifetime exceeds several advertised keepalive intervals, then retest recovery.
