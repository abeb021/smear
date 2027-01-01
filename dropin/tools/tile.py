#!/usr/bin/env python3
"""Compare the first tiled sheet with FFmpeg. Run tile.py SMEAR with ffmpeg and ffprobe."""
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


def ffmpeg(*args):
    return subprocess.check_output(["ffmpeg", "-v", "error", *args])


def probe(path):
    return subprocess.check_output(["ffprobe", "-v", "error", "-show_entries",
                                    "stream=width,height,sample_aspect_ratio,pix_fmt", path])


def check(tool):
    env = dict(os.environ, SMEAR_FFMPEG=shutil.which("ffmpeg"), SMEAR_SAY="1")
    ffmpeg("-f", "lavfi", "-i", "testsrc2=s=642x362:r=10:d=36", "-c:v", "libx264",
           "-threads", "3", "film.mp4")
    ffmpeg("-i", "film.mp4", "-t", "7", "-c", "copy", "short.mp4")
    chain = "fps=1/2,scale=240:-2,tile=8x2"

    def run(src, vf, ext, minimum=None):
        opts = ["-q:v", "3"] if ext == "jpg" else []
        args = ["-i", src, "-vf", vf, "-frames:v", "1", *opts]
        ours, ref = Path("ours." + ext), Path("ref." + ext)
        ours.unlink(missing_ok=True)
        ref.unlink(missing_ok=True)
        result = subprocess.run([tool, *args, ours], env=env, capture_output=True, timeout=30)
        assert result.returncode == 0 and b"done by smear" in result.stderr, result.stderr
        ffmpeg(*args, ref)
        assert probe(ref) == probe(ours), vf
        a, b = [ffmpeg("-i", p, "-pix_fmt", "rgb24", "-f", "rawvideo", "-") for p in (ref, ours)]
        assert len(a) == len(b) > 0
        if minimum is None:
            assert a == b, vf
        else:
            mse = sum((x - y)**2 for x, y in zip(a, b)) / len(a)
            psnr = 10 * math.log10(65025 / mse) if mse else math.inf
            assert psnr >= minimum, (vf, psnr)
            print(src, vf, ext, round(psnr, 2), "dB")

    for ext, minimum in [("png", 35), ("jpg", 30)]:
        run("film.mp4", chain, ext, minimum)
        run("short.mp4", chain + ":padding=4:margin=2:color=white", ext, minimum)
    run("short.mp4", "fps=1/2,scale=642:362,tile=3x2:padding=3:margin=1", "png")
    run("short.mp4", "fps=20,scale=642:362,tile=2x2", "png")

    # A bad packet far past the first sheet must never reach the decoder.
    packets = subprocess.check_output(["ffprobe", "-v", "error", "-show_entries",
                                       "packet=pos", "-of", "csv=p=0", "film.mp4"]).splitlines()
    data = bytearray(Path("film.mp4").read_bytes())
    at = int(packets[200])
    data[at:at+4] = bytes([255]) * 4
    Path("bad.mp4").write_bytes(data)
    for src in ["film.mp4", "bad.mp4"]:
        p = subprocess.run([tool, "-i", src, "-vf", "fps=1,scale=240:-2,tile=2x2",
                            "-frames:v", "1", src + ".png"], env=env, capture_output=True, timeout=30)
        assert p.returncode == 0 and b"done by smear" in p.stderr, p.stderr
    assert Path("film.mp4.png").read_bytes() == Path("bad.mp4.png").read_bytes()

    fake = Path("other").resolve()
    fake.write_text('#!/bin/sh\nprintf "%s\\0" "$@" > argv\nexit 42\n')
    fake.chmod(0o755)
    env.update(SMEAR_FFMPEG=str(fake), PATH=str(fake.parent))
    for vf in [chain + ":overlap=1", chain + ":nb_frames=2", chain + ":color=random",
               chain + ",hflip", chain + ":margin=1025", chain.replace("8x2", "0x2"),
               chain.replace("240", "241"), chain.replace("8x2", "5000x2"),
               "scale=240:-2,fps=1,tile=8x2", "tile=8x2"]:
        args = ["-i", "film.mp4", "-vf", vf, "-frames:v", "1", "bad.png"]
        p = subprocess.run([tool, *args], env=env, capture_output=True, timeout=30)
        assert p.returncode == 42 and b"ffmpeg does it" in p.stderr, (vf, p.stderr)
        assert Path("argv").read_bytes() == b"".join(os.fsencode(a) + b"\0" for a in args)
        assert not Path("bad.png").exists() and not list(Path().glob(".*smear*"))


if __name__ == "__main__":
    binary = Path(sys.argv[1]).resolve()
    with tempfile.TemporaryDirectory() as directory:
        os.chdir(directory)
        check(binary)
    print("Tile checks passed")
