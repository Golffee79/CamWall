"""Check exact codec configuration and real synthetic decode, no NVR access."""
import ctypes
import os
from pathlib import Path
import sys
import av

def main():
    root = Path(sys.argv[1]).resolve()
    pattern = "avcodec-*.dll" if os.name == "nt" else "libavcodec.so.*"
    candidates = sorted(root.glob(pattern))
    if len(candidates) != 1:
        raise RuntimeError(f"Expected exactly one codec library in {root}")
    handle = ctypes.CDLL(str(candidates[0]))
    info = {}
    for name in ("avcodec_license", "avcodec_configuration"):
        fn = getattr(handle, name)
        fn.restype = ctypes.c_char_p
        info[name] = fn().decode()
    print(info)
    config = info["avcodec_configuration"]
    if not info["avcodec_license"].startswith("LGPL"):
        raise RuntimeError("Unexpected codec license")
    for flag in ("--enable-gpl", "--enable-nonfree", "--enable-libx264", "--enable-libx265"):
        if flag in config:
            raise RuntimeError(f"Unexpected configuration: {flag}")
    if av.library_versions["libavcodec"] != (62, 11, 103):
        raise RuntimeError(f"Unexpected PyAV FFmpeg version: {av.library_versions}")
    for codec in ("h264", "hevc", "mjpeg"):
        av.CodecContext.create(codec, "r")
    with av.open("testsrc2=size=320x180:rate=6", format="lavfi") as stream:
        frame = next(stream.decode(video=0)).reformat(format="rgb24")
        if (frame.width, frame.height, frame.format.name) != (320, 180, "rgb24"):
            raise RuntimeError("Unexpected synthetic frame")
    print("PASS: LGPL codec, decoder initialization and synthetic decode")

if __name__ == "__main__":
    main()
