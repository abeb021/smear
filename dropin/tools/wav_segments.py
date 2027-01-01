"""Run with python3 dropin/tools/wav_segments.py build/smear."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import wave

ff = os.getenv("SMEAR_FFMPEG", "ffmpeg")


# FFmpeg 6 and 7 read other packets, so there the job must go to them.
version = subprocess.run([ff, "-version"], check=True, capture_output=True).stdout
older = version.startswith((b"ffmpeg version 6.", b"ffmpeg version 7."))


def run(program, *args):
    return subprocess.run([program, "-loglevel", "error", *args], check=True,
                          env=dict(os.environ, SMEAR_SAY="1"), capture_output=True).stderr


def samples(path):
    with wave.open(str(path)) as f:
        return f.readframes(f.getnframes())


with tempfile.TemporaryDirectory() as work:
    root = Path(work)
    for rate, channels, time in [(8000, 1, "0.01"), (16000, 2, "0.32"),
                                 (44100, 1, "0.3"), (48000, 2, "0.51")]:
        src = root / f"{rate}.wav"
        run(ff, "-f", "lavfi", "-i", f"sine=r={rate}:d=1.31", "-ac", str(channels), src)
        args = ["-i", src, "-f", "segment", "-segment_time", time, "-c", "copy"]
        outputs = []
        for program, name in [(ff, "ref"), (sys.argv[1], "ours")]:
            folder = root / f"{rate}-{name}"
            folder.mkdir()
            (folder / "part001.wav").write_bytes(b"old")
            log = run(program, "-n", *args, folder / "part%03d.wav")
            if name == "ours":
                assert (b"ffmpeg does it" if older else b"done by smear") in log, log
            outputs.append({p.name: samples(p) for p in sorted(folder.iterdir())})
        assert outputs[0] == outputs[1], rate
        assert b"".join(outputs[1].values()) == samples(src)
    log = run(sys.argv[1], *args, "-segment_start_number", "3", root / "extra%d.wav")
    assert b"ffmpeg does it" in log and (root / "extra3.wav").exists()
    log = run(sys.argv[1], *args[:-1], "pcm_s16le", root / "encoded%d.wav")
    assert b"ffmpeg does it" in log
