# Third-party notices — source-only distribution

This is a preliminary source-only notice, not a certificate of binary
redistribution compliance. Dependencies retain their own licenses. Version
ranges in requirements.txt are not a verified binary bill of materials.

| Component | Upstream license / notes | Upstream |
| --- | --- | --- |
| PyQt6 | GPL-3.0-only or commercial | https://www.riverbankcomputing.com/software |
| Qt 6 (PyQt6-Qt6 wheel) | LGPL-3.0, GPL or commercial, depending on module; verify bundled components | https://www.qt.io/licensing |
| PyQt6-sip | BSD-2-Clause | https://pypi.org/project/PyQt6-sip/ |
| PyAV 16.1.0 source | BSD-3-Clause; does not establish wheel license | https://github.com/PyAV-Org/PyAV |
| FFmpeg | LGPL/GPL depending on exact configuration and linked libraries | https://ffmpeg.org/legal.html |
| x264 / x265 | GPL or commercial licensing; no commercial grant established | https://www.videolan.org/developers/x264.html / https://bitbucket.org/multicoreware/x265_git |
| python-dvr 0.0.1 | MIT declared in source package metadata; original copyright notice not located | https://pypi.org/project/python-dvr/ |
| keyring | MIT (upstream; verify installed version) | https://github.com/jaraco/keyring |
| psutil | BSD-3-Clause | https://github.com/giampaolo/psutil |
| openpyxl / et-xmlfile | MIT | https://pypi.org/project/openpyxl/ |
| cryptography | Apache-2.0 OR BSD-3-Clause; bundled native code requires separate review | https://github.com/pyca/cryptography |
| PyInstaller | GPL-2.0-or-later with bootloader exception | https://pyinstaller.org/en/stable/license.html |
| Python | PSF license and bundled component terms | https://docs.python.org/3/license.html |
| NSIS | zlib/libpng license, with component-specific terms | https://nsis.sourceforge.io/License |

## Binary distribution hold

The existing Windows payload contains FFmpeg DLLs and x264/x265 DLLs.
Reported FFmpeg license and build flags must be reconciled against the exact
build inputs, corresponding source, and upstream license terms before
redistribution. See https://github.com/PyAV-Org/PyAV/issues/2270 (upstream
issue; not a determination of legal status).

Do not publish either the existing Windows installer or Linux AppImage.
Before a public binary release, inventory every bundled native and Python
component, collect the applicable copyright/license texts, verify exact
versions, build flags, modifications, corresponding source and distribution
obligations, and review Qt, Microsoft runtime, OpenSSL and codec terms.
Rebuild and rerun regression and installer smoke tests after remediation.

## Source-only boundary
This archive contains CamWall source and build instructions only. Third-party packages are not included and are installed independently by the user. The binary distribution hold remains in effect.
