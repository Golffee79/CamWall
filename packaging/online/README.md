# Online packages
These packages contain CamWall source, not Python/Qt/FFmpeg or Python wheels.
Python 3.12 or 3.13 and Internet access are required on the first launch.
Windows: run setup and open the CamWall desktop shortcut. The Python Launcher (py) must be installed.
Linux x86-64: install python3, python3-venv, squashfs-tools and Qt system dependencies, make the AppImage executable, and run it. This type-2 AppImage uses a CamWall-authored extraction-only runtime (no FUSE mount; system unsquashfs is required). It is not a self-contained offline AppImage.
Dependencies download from PyPI directly to a local virtual environment; their own terms apply. Only direct dependency versions are pinned. No offline/frozen distribution is approved.
Windows installer uses the unmodified NSIS zlib stub; NSIS notices are included. The Linux launcher source is runtime.c, GPL-3.0-only; it links the host libc dynamically and calls host tools.
