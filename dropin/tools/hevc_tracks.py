#!/usr/bin/env python3
"""Check HEVC video ordinals with FFmpeg, libx264 and libx265. Run hevc_tracks.py SMEAR."""
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile


def check(binary, root):
    def ff(*args):
        return subprocess.check_output(["ffmpeg", "-nostdin", "-v", "error", "-xerror", *args],
                                       cwd=root, timeout=60)

    # No FFmpeg or ffprobe for native runs. For handoffs, record every argument.
    env = {"PATH": str(root), "SMEAR_SAY": "1"}
    other = root / "other"
    other.write_bytes(b'#!/bin/sh\nprintf "%s\\0" "$@"\nexit 73\n')
    other.chmod(0o700)

    def native(*args, stream=None):
        r = subprocess.run([binary, *args], cwd=root, env=env, capture_output=True, timeout=30)
        assert r.returncode == 0 and b"done by smear" in r.stderr, (args, r.stderr)
        if stream is not None:
            assert f"Stream #0:{stream} -> #0:0".encode() in r.stderr, r.stderr
        return r.stdout

    def fallback(*args):
        r = subprocess.run([binary, *args], cwd=root, env=dict(env, SMEAR_FFMPEG=str(other)),
                           capture_output=True, timeout=30)
        assert r.returncode == 73 and b"ffmpeg does it" in r.stderr, (args, r.stderr)
        assert r.stdout == b"".join(os.fsencode(a) + b"\0" for a in args), args

    # Two moving pictures with the same dimensions. A size check alone
    # would miss a decoder that always opens the first HEVC track.
    src = "two tracks.mp4"
    ff("-f", "lavfi", "-i", "testsrc2=size=192x128:rate=12:duration=3",
       "-f", "lavfi", "-i", "sine=duration=3",
       "-f", "lavfi", "-i", "testsrc2=size=192x128:rate=12:duration=3,negate",
       "-map", "0:v", "-map", "1:a", "-map", "2:v", "-c:a", "aac", "-c:v", "libx265",
       "-tag:v", "hvc1", "-x265-params", "log-level=error:pools=2:keyint=12:bframes=3:open-gop=0", src)
    ff("-i", src, "-map", "0", "-c", "copy", "two.mov")
    ff("-i", src, "-map", "0:a", "-map", "0:v:1", "-c", "copy", "one.mov")
    ff("-i", src, "-map", "0", "-c", "copy", "-c:v:0", "libx264", "mixed.mp4")
    raw = ["-f", "rawvideo", "-"]
    frame = 192 * 128 * 3 // 2
    refs = [ff("-i", src, "-map", f"0:v:{i}", *raw) for i in range(2)]
    assert refs[0] != refs[1] and all(len(r) == 36 * frame for r in refs)
    for i, ref in enumerate(refs):
        select = ["-map", f"0:v:{i}"]
        for path in (src, "two.mov"):
            assert native("-i", path, *select, *raw, stream=2 * i) == ref
            args = ["-ss", "2.25", "-i", path, *select, "-frames:v", "1"]
            assert native(*args, *raw) == ref[27 * frame:28 * frame]
            out = f"{path}-{i}.png"
            native(*args, out)
            assert ff("-i", out, "-pix_fmt", "rgb24", *raw) == ff(*args, "-pix_fmt", "rgb24", *raw)

    for select in ([], ["-map", "0:v"], ["-map", "0:v:0"]):
        assert native("-i", "one.mov", *select, *raw) == refs[1]
    assert native("-i", "mixed.mp4", "-map", "0:v:1", *raw) == refs[1]
    fallback("-i", "mixed.mp4", "-map", "0:v:0", *raw)
    fallback("-i", "one.mov", "-map", "0:v:1", *raw)
    for flags in ([], ["-map", "0:v"], ["-map", "0:v:2"], ["-map", "0:v:1?"],
                  ["-map", "0:v:0", "-map", "0:v:1"], ["-map", "0:v:1", "-vf", "hflip"]):
        fallback("-i", src, *flags, *raw)
        fallback("-i", src, *flags, "-frames:v", "1", "unused.png")
        assert not (root / "unused.png").exists()
    fallback("-i", src, "-map", "0:v:1", "-frames:v", "1", "unused.jpg")
    fallback("-i", src, "-map", "0:v:1", "-f", "yuv4mpegpipe", "-")

    # ISO/IEC 14496-12, Sync Sample Box. Remove the second video's
    # table or move its second key to a dependent picture. A seek must
    # never return a frame from the next group in its place.
    data = (root / src).read_bytes()
    assert data.count(b"stss") == 2
    at = data.rindex(b"stss")
    assert struct.unpack_from(">I", data, at + 8)[0] >= 2
    wrong = bytearray(data)
    key, = struct.unpack_from(">I", data, at + 16)
    struct.pack_into(">I", wrong, at + 16, key + 1)
    for broken in (data[:at] + b"free" + data[at + 4:], wrong):
        (root / "bad.mp4").write_bytes(broken)
        fallback("-i", "bad.mp4", "-map", "0:v:1", "-ss", "1.5", "-frames:v", "1", *raw)
        assert native("-i", "bad.mp4", "-map", "0:v:0", *raw) == refs[0]
    print("HEVC track selection, seeks, PNG pixels and fallback passed")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        check(Path(sys.argv[1]).resolve(), Path(folder))
