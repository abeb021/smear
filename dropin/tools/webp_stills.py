#!/usr/bin/env python3
"""Check WebP stills from video frames, JPEG and WebP. Run webp_stills.py SMEAR."""
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

FF = shutil.which("ffmpeg")
PROBE = shutil.which("ffprobe")
if not FF or not PROBE:
    raise SystemExit("webp_stills.py needs ffmpeg and ffprobe")


def run_ff(root, *args):
    return subprocess.check_output([FF, "-v", "error", "-xerror", "-y", *args], cwd=root, timeout=60)


def rgb(path, fmt="rgb24"):
    return subprocess.check_output(
        [FF, "-v", "error", "-i", str(path), "-pix_fmt", fmt, "-f", "rawvideo", "-"], timeout=60)


def psnr(a, b):
    assert len(a) == len(b), (len(a), len(b))
    mse = sum((x - y) ** 2 for x, y in zip(a, b)) / len(a)
    return 99.0 if mse == 0 else 10 * math.log10(65025 / mse)


def probe(path):
    data = subprocess.check_output([
        PROBE, "-v", "error", "-show_entries",
        "stream=codec_name,width,height,pix_fmt:format=format_name,size",
        "-of", "json", path], timeout=30)
    result = json.loads(data)
    stream, = result["streams"]
    stream.update(result["format"])
    return stream


def check(tool, root):
    fake_dir = root / "fake"
    empty = root / "empty"
    fake_dir.mkdir()
    empty.mkdir()
    fake = fake_dir / "ffmpeg"
    fake.write_text('#!/bin/sh\nprintf "%s\\0" "$@" > argv\nexit 42\n')
    fake.chmod(0o755)
    base_env = {k: v for k, v in os.environ.items() if not k.startswith("SMEAR_") and k != "FFREPORT"}

    def smear(*args, fallback=False, env_extra=None, no_ffmpeg=False):
        record = root / "argv"
        record.unlink(missing_ok=True)
        env = dict(base_env)
        env.update(PATH=str(empty if no_ffmpeg else fake_dir), SMEAR_SAY="1")
        if not no_ffmpeg:
            env["SMEAR_FFMPEG"] = str(fake)
        if env_extra is None:
            env["SMEAR_USE"] = "ours"
        else:
            env.update(env_extra)
        p = subprocess.run([tool, *args], cwd=root, env=env, capture_output=True, timeout=60)
        err = p.stderr.decode()
        if fallback:
            assert p.returncode == 42 and "ffmpeg does it" in err and "done by smear" not in err, (args, err)
            assert record.read_bytes() == b"".join(os.fsencode(a) + b"\0" for a in args), args
            assert not (root / args[-1]).exists(), args
        else:
            assert p.returncode == 0 and not record.exists(), (args, err)
            assert "done by smear" in err and "ffmpeg does it" not in err, (args, err)
        return err

    # Fixtures: a short film with sound, a rotated copy, full-range BT.709 and
    # narrow BT.709 clips, a JPEG, a lossy WebP, transparent WebP and PNG.
    run_ff(root, "-f", "lavfi", "-i", "testsrc2=s=320x180:r=25:d=6", "-f", "lavfi", "-i", "sine=frequency=440:d=6",
           "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", "film.mp4")
    run_ff(root, "-display_rotation", "90", "-i", "film.mp4", "-map", "0", "-c", "copy", "turned.mp4")
    run_ff(root, "-f", "lavfi", "-i", "testsrc2=s=320x180:r=25:d=1", "-vf", "scale=out_range=full:out_color_matrix=bt709",
           "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-color_range", "pc",
           "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "full.mp4")
    run_ff(root, "-f", "lavfi", "-i", "testsrc2=s=320x180:r=25:d=1", "-c:v", "libx264", "-preset", "veryfast",
           "-pix_fmt", "yuv420p", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
           "-color_range", "tv", "bt709.mp4")
    run_ff(root, "-ss", "1", "-i", "film.mp4", "-frames:v", "1", "-q:v", "2", "-update", "1", "photo.jpg")
    run_ff(root, "-i", "photo.jpg", "-c:v", "libwebp", "-quality", "80", "-update", "1", "photo.webp")
    run_ff(root, "-i", "photo.jpg", "-pix_fmt", "rgb24", "-update", "1", "photo.png")
    run_ff(root, "-f", "lavfi", "-i", "color=red@0.5:s=64x48,format=rgba", "-frames:v", "1", "-update", "1", "alpha.png")
    run_ff(root, "-i", "alpha.png", "-c:v", "libwebp", "-update", "1", "alpha_lossy.webp")
    run_ff(root, "-i", "alpha.png", "-c:v", "libwebp", "-lossless", "1", "-update", "1", "alpha_ll.webp")
    run_ff(root, "-f", "lavfi", "-i", "testsrc2=s=64x48:r=5:d=0.6", "-loop", "0", "anim.webp")
    run_ff(root, "-f", "lavfi", "-i", "testsrc2=s=64x48", "-frames:v", "1", "-pix_fmt", "yuvj444p", "-update", "1", "full.jpg")
    run_ff(root, "-f", "lavfi", "-i", "testsrc2=s=64x48", "-frames:v", "1", "-pix_fmt", "gray", "-update", "1", "gray.jpg")
    # The orientation tag of Exif is 6; this reader leaves rotation to FFmpeg.
    jpeg = (root / "photo.jpg").read_bytes()
    tiff = b"MM\x00\x2a" + (8).to_bytes(4, "big") + (1).to_bytes(2, "big") + (0x0112).to_bytes(2, "big")
    tiff += (3).to_bytes(2, "big") + (1).to_bytes(4, "big") + (6).to_bytes(2, "big") + b"\0\0" + (0).to_bytes(4, "big")
    app1 = b"\xff\xe1" + (len(tiff) + 8).to_bytes(2, "big") + b"Exif\0\0" + tiff
    (root / "oriented.jpg").write_bytes(jpeg[:2] + app1 + jpeg[2:])

    # Reference frame at five seconds and lossless source images.
    for source, out in [("film.mp4", "src_film.png"), ("turned.mp4", "src_turned.png")]:
        run_ff(root, "-ss", "5", "-i", source, "-frames:v", "1", "-update", "1", out)
    run_ff(root, "-ss", "0.5", "-i", "full.mp4", "-frames:v", "1", "-update", "1", "src_full.png")
    run_ff(root, "-ss", "0.5", "-i", "bt709.mp4", "-frames:v", "1", "-update", "1", "src_bt709.png")
    run_ff(root, "-i", "photo.jpg", "-update", "1", "src_jpg.png")
    run_ff(root, "-i", "photo.webp", "-update", "1", "src_webp.png")

    # The three commands of issue #2, and their output size and quality next to FFmpeg.
    cases = [
        ("film", "-y -ss 5 -i film.mp4 -frames:v 1".split(), "out_film.webp", "src_film.png"),
        ("jpeg", "-y -i photo.jpg".split(), "out_jpg.webp", "src_jpg.png"),
        ("webp", "-y -i photo.webp".split(), "out_webp.webp", "src_webp.png"),
        ("png", "-y -i photo.png".split(), "out_png.webp", "photo.png"),
    ]
    for name, args, output, source in cases:
        err = smear(*args, output)
        info = probe(root / output)
        assert info["codec_name"] == "webp" and info["pix_fmt"] == "yuv420p", (name, info)
        assert (info["width"], info["height"]) == (320, 180), (name, info)
        if name == "film":
            run_ff(root, "-ss", "5", "-i", "film.mp4", "-frames:v", "1", "-update", "1", "ref_film.webp")
            ref = root / "ref_film.webp"
        elif name == "jpeg":
            run_ff(root, "-i", "photo.jpg", "-update", "1", "ref_jpg.webp")
            ref = root / "ref_jpg.webp"
        elif name == "webp":
            run_ff(root, "-i", "photo.webp", "-update", "1", "ref_webp.webp")
            ref = root / "ref_webp.webp"
            assert (root / output).read_bytes() != (root / "photo.webp").read_bytes(), "WebP was not re-encoded"
        else:
            run_ff(root, "-i", "photo.png", "-update", "1", "ref_png.webp")
            ref = root / "ref_png.webp"
        source_rgb = rgb(root / source)
        ours = rgb(root / output)
        theirs = rgb(ref)
        assert psnr(ours, source_rgb) >= 32.0, (name, psnr(ours, source_rgb))
        if name != "png":
            assert psnr(ours, source_rgb) >= psnr(theirs, source_rgb) - 0.2, name
        ratio = (root / output).stat().st_size / ref.stat().st_size
        assert ratio <= 1.30, (name, ratio)
        if name == "film":
            assert "Duration: 00:00:06.00" in err

    # Frame selection: the same command at another time is a different picture.
    smear("-y", "-ss", "1", "-i", "film.mp4", "-frames:v", "1", "other_film.webp")
    assert psnr(rgb(root / "out_film.webp"), rgb(root / "other_film.webp")) < 25.0

    # Dimensions, scaling, rotation and color conversion.
    smear("-y", "-ss", "5", "-i", "film.mp4", "-frames:v", "1", "-vf", "scale=160:-1", "scaled.webp")
    info = probe(root / "scaled.webp")
    assert (info["width"], info["height"]) == (160, 90), info
    run_ff(root, "-ss", "5", "-i", "film.mp4", "-frames:v", "1", "-vf", "scale=160:90", "-update", "1", "src_scaled.png")
    assert psnr(rgb(root / "scaled.webp"), rgb(root / "src_scaled.png")) >= 20.0

    smear("-y", "-ss", "5", "-i", "turned.mp4", "-frames:v", "1", "turned.webp")
    info = probe(root / "turned.webp")
    assert (info["width"], info["height"]) == (180, 320), info
    assert psnr(rgb(root / "turned.webp"), rgb(root / "src_turned.png")) >= 32.0

    for name, source in [("full", "src_full.png"), ("bt709", "src_bt709.png")]:
        smear("-y", "-ss", "0.5", "-i", name + ".mp4", "-frames:v", "1", name + ".webp")
        assert psnr(rgb(root / (name + ".webp")), rgb(root / source)) >= 30.0, name

    # Alpha is kept for PNG, lossless WebP and lossy WebP inputs.
    alpha_src = rgb(root / "alpha.png", "rgba")
    for source, output in [("alpha.png", "a_png.webp"), ("alpha_ll.webp", "a_ll.webp"), ("alpha_lossy.webp", "a_lossy.webp")]:
        smear("-y", "-i", source, output)
        got = rgb(root / output, "rgba")
        assert got[3::4] == alpha_src[3::4], source
        assert psnr(got, alpha_src) >= 30.0, source

    # Lossless pictures keep the decoded pixels, as the PNG path does.
    for source, args, output, ref in [
        ("film.mp4", ["-ss", "5", "-frames:v", "1"], "film_ll.webp", "src_film.png"),
        ("photo.jpg", [], "jpg_ll.webp", "src_jpg.png"),
        ("photo.webp", [], "webp_ll.webp", "src_webp.png"),
    ]:
        smear("-y", "-i", source, *args, "-lossless", "1", output)
        assert probe(root / output)["codec_name"] == "webp"
        minimum = 60.0 if source == "photo.jpg" else 50.0
        assert psnr(rgb(root / output), rgb(root / ref)) >= minimum, source

    # Real FFmpeg copies a WebP only when stream copy is asked for.
    smear("-y", "-i", "photo.webp", "-c:v", "copy", "copy.webp", fallback=True)

    # Unsupported pictures keep the original command for FFmpeg.
    for args in [
        ["-y", "-i", "full.jpg", "bad.webp"],
        ["-y", "-i", "gray.jpg", "bad.webp"],
        ["-y", "-i", "oriented.jpg", "bad.webp"],
        ["-y", "-i", "anim.webp", "bad.webp"],
        ["-y", "-i", "anim.webp", "-frames:v", "1", "bad.webp"],
        ["-y", "-i", "film.mp4", "-frames:v", "3", "bad%02d.webp"],
        ["-y", "-i", "film.mp4", "-frames:v", "2", "bad.webp"],
        ["-y", "-i", "film.mp4", "bad.webp"],
    ]:
        smear(*args, fallback=True)

    # The same commands work with no FFmpeg on PATH, even with the default policy.
    for args, output in [
        (["-y", "-ss", "5", "-i", "film.mp4", "-frames:v", "1"], "alone_film.webp"),
        (["-y", "-i", "photo.jpg"], "alone_jpg.webp"),
        (["-y", "-i", "photo.webp"], "alone_webp.webp"),
    ]:
        for extra in [{}, {"SMEAR_USE": "ours"}]:
            err = smear(*args, output, env_extra=extra, no_ffmpeg=True)
            assert "done by smear" in err
            assert probe(root / output)["codec_name"] == "webp"

    print("WebP still checks passed")


if __name__ == "__main__":
    binary = Path(sys.argv[1]).resolve()
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        check(binary, root)
