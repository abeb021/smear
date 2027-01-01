#!/usr/bin/env python3
"""Check the default MP3 policy and fallback boundaries: mp3_policy.py SMEAR [--ffmpeg PATH] [--ffprobe PATH]

This is a routing and screening check, not an encoder quality benchmark. The measured
quality comparison is kept separately under libs/mp3/bench/.

With FFmpeg installed, the default policy uses smear's MP3 encoder for constant bit
rates and quality 0 at 44.1 and 48 kHz, and hands other settings and unsupported inputs
to FFmpeg. With FFmpeg absent from PATH, supported settings still run natively and
unsupported settings fail with status 127 without leaving an output. SMEAR_USE=ours
selects native MP3 for every setting the encoder supports.
"""
import argparse
import array
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import wave

BASE_ENV = {k: v for k, v in os.environ.items() if not k.startswith("SMEAR_") and k != "FFREPORT"}


def run(cmd, env=None, cwd=None):
    return subprocess.run(cmd, env=env, cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True, timeout=120)


def ff(*args, cwd=None):
    p = run(["ffmpeg", "-v", "error", "-nostdin", "-y", *args], cwd=cwd)
    if p.returncode:
        raise RuntimeError(f"ffmpeg failed: {p.stderr.decode(errors='replace')[-800:]}")


def probe(path, ffprobe="ffprobe"):
    import json
    p = run([ffprobe, "-v", "error", "-select_streams", "a:0", "-show_entries",
             "stream=codec_name,sample_rate,channels", "-of", "json", str(path)])
    if p.returncode:
        raise RuntimeError(p.stderr.decode(errors="replace")[-400:])
    return json.loads(p.stdout)["streams"][0]


def write_wav(path, rate, channels):
    n = int(rate * 1.5)
    frames = bytearray()
    for i in range(n):
        t = i / rate
        l = 0.35 * math.sin(2 * math.pi * 440 * t) + 0.15 * math.sin(2 * math.pi * 1000 * t) + 0.05 * math.sin(2 * math.pi * 3000 * t + 0.2)
        r = 0.35 * math.sin(2 * math.pi * 554.37 * t + 0.4) + 0.15 * math.sin(2 * math.pi * 997 * t) + 0.05 * math.sin(2 * math.pi * 2500 * t)
        vals = (l,) if channels == 1 else (l, r)
        for v in vals:
            frames += int(max(-32768, min(32767, round(v * 32767)))).to_bytes(2, "little", signed=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(frames)


def pcm(path, channels, force_mp3=False):
    cmd = ["ffmpeg", "-v", "error", "-nostdin"]
    if force_mp3:
        cmd += ["-f", "mp3"]
    cmd += ["-i", str(path), "-map", "0:a:0", "-f", "f32le", "-"]
    p = run(cmd)
    if p.returncode:
        raise RuntimeError(f"decoder failed for {path}: {p.stderr.decode(errors='replace')[-500:]}")
    if len(p.stdout) % (4 * channels):
        raise RuntimeError(f"decoded bytes for {path} are not whole frames")
    a = array.array("f")
    a.frombytes(p.stdout)
    return a


def screened(ref, deg, channels):
    if len(ref) != len(deg):
        raise AssertionError(f"decoded samples differ: {len(deg) // channels} not {len(ref) // channels}")
    for c in range(channels):
        r = ref[c::channels]
        d = deg[c::channels]
        if any(not math.isfinite(x) for x in d):
            raise AssertionError("nonfinite samples")
        peak = max((abs(x) for x in d), default=0.0)
        rms = math.sqrt(sum(x * x for x in d) / max(1, len(d)))
        if not (-100 < 20 * math.log10(max(rms, 1e-12)) <= 20 * math.log10(max(peak, 1e-12)) <= 3):
            raise AssertionError(f"peak or level out of range: peak {peak}, rms {rms}")
        noise = sum((a - b) ** 2 for a, b in zip(r, d))
        signal = sum(a * a for a in r)
        snr = 99.0 if noise == 0 else 10 * math.log10(max(signal, 1e-30) / noise)
        if snr < 6:
            raise AssertionError(f"audio SNR {snr:.1f} dB below 6")


def smear_env(ffmpeg_path=None, use="best", empty_path=False, empty_dir=None):
    env = dict(BASE_ENV)
    env["SMEAR_SAY"] = "1"
    env["SMEAR_USE"] = use
    if ffmpeg_path:
        env["SMEAR_FFMPEG"] = str(ffmpeg_path)
    if empty_path:
        env.pop("SMEAR_FFMPEG", None)
        env["PATH"] = str(empty_dir)
    return env


def route(stderr):
    s = stderr.decode(errors="replace")
    if "smear: done by smear:" in s:
        return "native"
    if "smear: ffmpeg does it" in s:
        return "ffmpeg"
    return None


def check_default_case(smear, root, src, args, channels, ffmpeg_path, ffprobe_path, tag):
    work = root / tag
    work.mkdir()
    inp = work / ("in" + Path(src).suffix)
    shutil.copy(src, inp)
    out = work / "out.mp3"
    ref_out = work / "ref.mp3"
    p = run([str(smear), "-y", "-i", inp.name, *args, out.name], env=smear_env(ffmpeg_path), cwd=work)
    if p.returncode or route(p.stderr) != "native":
        raise AssertionError(f"{tag}: expected native default route, rc={p.returncode}, {p.stderr.decode(errors='replace')[-500:]}")
    if not out.is_file() or out.stat().st_size == 0:
        raise AssertionError(f"{tag}: no native output")
    q = run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-i", inp.name, *args, ref_out.name], cwd=work)
    if q.returncode:
        raise AssertionError(f"{tag}: ffmpeg reference failed: {q.stderr.decode(errors='replace')[-500:]}")
    meta = probe(out, str(ffprobe_path))
    smeta = probe(src, str(ffprobe_path))
    if (meta["channels"], int(meta["sample_rate"])) != (channels, int(smeta["sample_rate"])):
        raise AssertionError(f"{tag}: output format {meta}, source {smeta}")
    ref_src = pcm(src, channels)
    got = pcm(out, channels, force_mp3=True)
    ref = pcm(ref_out, channels, force_mp3=True)
    if len(got) != len(ref_src) or len(ref) != len(ref_src):
        raise AssertionError(f"{tag}: sample counts source {len(ref_src)//channels}, native {len(got)//channels}, ffmpeg {len(ref)//channels}")
    screened(ref_src, got, channels)
    # Also screen against FFmpeg's encode, as in compat_check.
    screened(ref, got, channels)
    print(f"native  {tag}")


def check_fallback(smear, root, src, args, ffmpeg_path, ffprobe_path, tag, expect_rc=0):
    work = root / tag
    work.mkdir()
    inp = work / ("in" + Path(src).suffix)
    shutil.copy(src, inp)
    out = work / "out.mp3"
    p = run([str(smear), "-y", "-i", inp.name, *args, out.name], env=smear_env(ffmpeg_path), cwd=work)
    if p.returncode != expect_rc or route(p.stderr) != "ffmpeg":
        raise AssertionError(f"{tag}: expected ffmpeg fallback rc={expect_rc}, got rc={p.returncode}, {p.stderr.decode(errors='replace')[-600:]}")
    if expect_rc == 0 and (not out.is_file() or out.stat().st_size == 0):
        raise AssertionError(f"{tag}: fallback left no output")
    print(f"ffmpeg  {tag}")


def check_ours(smear, root, src, args, channels, ffmpeg_path, ffprobe_path, tag):
    work = root / tag
    work.mkdir()
    inp = work / ("in" + Path(src).suffix)
    shutil.copy(src, inp)
    out = work / "out.mp3"
    p = run([str(smear), "-y", "-i", inp.name, *args, out.name], env=smear_env(ffmpeg_path, "ours"), cwd=work)
    if p.returncode or route(p.stderr) != "native":
        raise AssertionError(f"{tag}: expected native with SMEAR_USE=ours, rc={p.returncode}, {p.stderr.decode(errors='replace')[-500:]}")
    ref_src = pcm(src, channels)
    got = pcm(out, channels, force_mp3=True)
    if len(got) != len(ref_src):
        raise AssertionError(f"{tag}: sample counts differ")
    screened(ref_src, got, channels)
    print(f"ours    {tag}")


def check_no_ffmpeg(smear, root, src, args, channels, ffmpeg_path, empty_dir, tag, native, expect_rc=None):
    work = root / tag
    work.mkdir()
    inp = work / ("in" + Path(src).suffix)
    shutil.copy(src, inp)
    out = work / "out.mp3"
    p = run([str(smear), "-y", "-i", inp.name, *args, out.name],
            env=smear_env(None, "best", empty_path=True, empty_dir=empty_dir), cwd=work)
    if native:
        if p.returncode or route(p.stderr) != "native":
            raise AssertionError(f"{tag}: expected standalone native, rc={p.returncode}, {p.stderr.decode(errors='replace')[-600:]}")
        ref_src = pcm(src, channels)
        got = pcm(out, channels, force_mp3=True)
        if len(got) != len(ref_src):
            raise AssertionError(f"{tag}: standalone sample count differs")
        screened(ref_src, got, channels)
        print(f"alone   {tag}")
    else:
        rc = expect_rc if expect_rc is not None else 127
        if p.returncode != rc or out.exists():
            raise AssertionError(f"{tag}: expected standalone failure rc={rc} without output, got rc={p.returncode}, {p.stderr.decode(errors='replace')[-600:]}")
        print(f"alone   {tag} (refused)")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("smear", type=Path)
    ap.add_argument("--ffmpeg", default="ffmpeg")
    ap.add_argument("--ffprobe", default="ffprobe")
    a = ap.parse_args()
    smear = a.smear.resolve(strict=True)
    ffmpeg = shutil.which(a.ffmpeg) or a.ffmpeg
    ffprobe = shutil.which(a.ffprobe) or a.ffprobe
    if not os.path.isfile(ffmpeg) or not os.path.isfile(ffprobe):
        raise SystemExit("need ffmpeg and ffprobe for the default policy checks")
    # Keep helper ffmpeg calls on the selected binaries by prepending their folder.
    old_path = os.environ.get("PATH", "")
    os.environ["PATH"] = str(Path(ffmpeg).parent) + os.pathsep + old_path
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        empty = root / "empty"
        empty.mkdir()
        wav = root / "wav"
        wav.mkdir()
        s48, s44, m48, m44, s32, s8 = [wav / n for n in ("s48.wav", "s44.wav", "m48.wav", "m44.wav", "s32.wav", "s8.wav")]
        write_wav(s48, 48000, 2); write_wav(s44, 44100, 2)
        write_wav(m48, 48000, 1); write_wav(m44, 44100, 1)
        write_wav(s32, 32000, 2); write_wav(s8, 8000, 2)
        # Six source containers for the affected-source check.
        cdir = root / "containers"
        cdir.mkdir()
        ff("-i", s48, cdir / "song.flac")
        ff("-i", s48, "-c:a", "aac", "-b:a", "192k", cdir / "song.m4a")
        ff("-f", "lavfi", "-i", "testsrc2=size=160x90:rate=10:duration=1.5", "-i", s48,
           "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k",
           "-shortest", cdir / "song.mp4")
        ff("-i", s48, "-c:a", "libmp3lame", "-b:a", "192k", cdir / "song.mp3")
        ff("-i", s48, "-c:a", "libopus", "-b:a", "96k", cdir / "song.opus")
        try:
            # Default CBR and quality 0 at 44.1/48 kHz route to smear.
            for rate_name, src in (("48k", s48), ("44.1k", s44)):
                check_default_case(smear, root, src, [], 2, ffmpeg, ffprobe, f"default_{rate_name}_stereo")
                check_default_case(smear, root, src, ["-b:a", "192k"], 2, ffmpeg, ffprobe, f"cbr192_{rate_name}_stereo")
                check_default_case(smear, root, src, ["-q:a", "0"], 2, ffmpeg, ffprobe, f"vbr0_{rate_name}_stereo")
            for bitrate in (128, 160, 192, 224, 256, 320):
                check_default_case(smear, root, s48, ["-b:a", f"{bitrate}k"], 2, ffmpeg, ffprobe, f"cbr{bitrate}_48k")
            check_default_case(smear, root, s48, ["-codec:a", "libmp3lame", "-b:a", "320k"], 2, ffmpeg, ffprobe, "cbr320_codec_name")
            check_default_case(smear, root, m48, [], 1, ffmpeg, ffprobe, "default_48k_mono")
            check_default_case(smear, root, m48, ["-b:a", "64k"], 1, ffmpeg, ffprobe, "cbr64_48k_mono")
            check_default_case(smear, root, m44, [], 1, ffmpeg, ffprobe, "default_44k_mono")
            check_default_case(smear, root, m44, ["-q:a", "0"], 1, ffmpeg, ffprobe, "vbr0_44k_mono")
            # Affected source containers, including video and MP4 mapping.
            for ext in ("flac", "m4a", "mp4", "mp3", "opus"):
                check_default_case(smear, root, cdir / f"song.{ext}", [], 2, ffmpeg, ffprobe, f"source_{ext}_default")
            check_default_case(smear, root, cdir / "song.mp4", ["-vn", "-b:a", "192k"], 2, ffmpeg, ffprobe, "source_mp4_vn_192k")
            check_default_case(smear, root, cdir / "song.mp4", ["-q:a", "0", "-map", "a"], 2, ffmpeg, ffprobe, "source_mp4_vbr0_map")
            # Measured-out and unsupported settings stay with FFmpeg when available.
            for name, src, args in (
                ("fallback_32k", s32, []),
                ("fallback_vbr5", s48, ["-q:a", "5"]),
                ("fallback_vbr1", s44, ["-q:a", "1"]),
                ("fallback_64k_stereo", s48, ["-b:a", "64k"]),
                ("fallback_96k", s48, ["-b:a", "96k"]),
                ("fallback_8k", s8, []),
                ("fallback_write_xing", s48, ["-write_xing", "0", "-b:a", "192k"]),
            ):
                check_fallback(smear, root, src, args, ffmpeg, ffprobe, name)
            # 5.1 channels are outside the native MP3 writer.
            surround = root / "surround.wav"
            ff("-i", s48, "-ac", "6", "-channel_layout", "5.1", surround)
            check_fallback(smear, root, surround, [], ffmpeg, ffprobe, "fallback_5_1")
            # SMEAR_USE=ours still enables native 32 kHz and VBR outside the default set.
            check_ours(smear, root, s32, [], 2, ffmpeg, ffprobe, "ours_32k")
            check_ours(smear, root, s48, ["-q:a", "5"], 2, ffmpeg, ffprobe, "ours_vbr5")
            # Without FFmpeg, supported settings run natively and unsupported ones refuse.
            check_no_ffmpeg(smear, root, s48, [], 2, ffmpeg, empty, "alone_48k", native=True)
            check_no_ffmpeg(smear, root, s32, [], 2, ffmpeg, empty, "alone_32k", native=True)
            check_no_ffmpeg(smear, root, s48, ["-b:a", "96k"], 2, ffmpeg, empty, "alone_96k", native=False)
            check_no_ffmpeg(smear, root, s48, ["-b:a", "64k"], 2, ffmpeg, empty, "alone_64k_stereo", native=False)
            check_no_ffmpeg(smear, root, s8, [], 2, ffmpeg, empty, "alone_8k", native=False)
            # SMEAR_USE=ffmpeg always hands the job over.
            work = root / "forced"
            work.mkdir()
            shutil.copy(s48, work / "in.wav")
            p = run([str(smear), "-y", "-i", "in.wav", "out.mp3"], env=smear_env(ffmpeg, "ffmpeg"), cwd=work)
            if p.returncode or route(p.stderr) != "ffmpeg":
                raise AssertionError(f"forced ffmpeg route failed: rc={p.returncode}, {p.stderr.decode(errors='replace')[-500:]}")
            print("ffmpeg  forced_use_ffmpeg")
        finally:
            os.environ["PATH"] = old_path
    print("MP3 default policy checks passed")


if __name__ == "__main__":
    main()
