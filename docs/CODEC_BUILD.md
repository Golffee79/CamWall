# Linux LGPL codec candidate

Use a clean directory and run `scripts/build_lgpl_ffmpeg_linux.sh /path/to/new/build`.
Use GCC, make, nasm, pkg-config, Python development headers and a fresh
Python virtual environment. The script pins the SHA-256 observed for the
upstream FFmpeg 8.0.3 archive; validate upstream authenticity independently
before a public release.

Set PKG_CONFIG_PATH to the resulting prefix/lib/pkgconfig and LD_LIBRARY_PATH
to prefix/lib. Build PyAV 16.1.0 from source using:

    python -m pip wheel --no-deps --no-binary=av av==16.1.0 -w wheels
    python -m pip install --no-deps wheels/av-16.1.0-*.whl

Install other CamWall dependencies without replacing the custom PyAV.
Inspect the loaded libraries and avcodec_configuration, and run regression
and frozen smoke tests. Do not redistribute the upstream PyAV wheel or an
unreviewed frozen build. A custom wheel still requires exact source,
copyright notices and a review of the complete distribution.

The Linux candidate configuration was exercised with PyAV 16.1.0,
FFmpeg 8.0.3 and Python 3.13.5: 320 regression cases, one skipped, no failures.
Synthetic lavfi decoding and RGB24 conversion passed. No real recorder
was tested in this run. Windows requires a separate build and verification.

See https://ffmpeg.org/legal.html for FFmpeg's redistribution checklist.
