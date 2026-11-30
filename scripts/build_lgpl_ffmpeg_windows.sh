#!/usr/bin/env bash
# Windows x64 FFmpeg candidate, run in MSYS2 MINGW64 with GCC, nasm, make.
# Builds a codec candidate; this does not authorize binary redistribution.
set -euo pipefail
root="$(realpath -m "${1:?Provide a new build directory}")"
mkdir -p "$root"
version=8.0.3
archive="ffmpeg-$version.tar.xz"
cd "$root"
if [[ -e source || -e prefix ]]; then
  echo "Use a new build directory" >&2
  exit 1
fi
curl --fail --location --retry 2 "https://ffmpeg.org/releases/$archive" -o "$archive"
printf '%s  %s\n' 6136812ea6d4e68bdba27e33c2a94382711cdf4f8602ffef056ff792bd6f9818 "$archive" > SHA256SUMS.txt
sha256sum --check SHA256SUMS.txt
mkdir source
tar -xf "$archive" --strip-components=1 -C source
cd source
./configure --prefix="$root/prefix" --target-os=mingw32 --arch=x86_64 --enable-shared --disable-static \
  --disable-gpl --disable-nonfree --disable-autodetect --disable-programs \
  --disable-doc --disable-debug --disable-everything --enable-network \
  --enable-decoder=h264,hevc,mjpeg,mpeg4,rawvideo,wrapped_avframe,aac,pcm_alaw,pcm_mulaw \
  --enable-encoder=wrapped_avframe,rawvideo \
  --enable-parser=h264,hevc,mjpeg,mpeg4video,aac \
  --enable-demuxer=rtsp,rtp,sdp,h264,hevc,mjpeg,m4v,mpegts,mov,matroska,rawvideo \
  --enable-protocol=tcp,udp,rtp,file,pipe,http \
  --enable-bsf=extract_extradata,h264_mp4toannexb,hevc_mp4toannexb \
  --enable-filter=testsrc2,buffer,buffersink,abuffer,abuffersink,scale,format,null,anull \
  --enable-indev=lavfi --enable-muxer=null,rawvideo | tee "$root/configure.log"
make -j"${JOBS:-4}"
make install
cp COPYING.LGPLv2.1 "$root/"
printf 'Windows DLLs: %s/prefix/bin\n' "$root"
