"""Run with python3 dropin/tools/wav_bitexact.py build/smear."""
import array
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ff = os.getenv("SMEAR_FFMPEG", "ffmpeg")


def run(program, *args):
    return subprocess.run([program, "-loglevel", "error", *args], check=True,
                          env=dict(os.environ, SMEAR_SAY="1"), capture_output=True).stderr


with tempfile.TemporaryDirectory() as work:
    root = Path(work)
    mux = ["-fflags", "+bitexact"]
    codec = ["-flags:a", "+bitexact"]
    strip = ["-map_metadata", "-1"]
    banner = subprocess.check_output([ff, "-version"]).splitlines()[0]
    legacy = banner.startswith((b"ffmpeg version 6.", b"ffmpeg version 7."))
    for ext, rate in [("wav", "48000"), ("mp4", "48000"), ("mp4", "16000")]:
        src = root / f"tagged-{rate}.{ext}"
        video = ["-f", "lavfi", "-i", "testsrc2=s=96x64:r=5:d=5"] if ext == "mp4" else []
        run(ff, *video, "-f", "lavfi", "-i", "sine=r=48000:d=5", "-metadata", "title=Tagged", src)
        for i, flags in enumerate([mux + codec + strip, mux + strip, mux, codec, strip]):
            args = ["-i", src, "-vn", "-ac", "1", "-ar", rate,
                    "-c:a", "pcm_s16le", *flags]
            ref = root / f"ref-{ext}-{rate}-{i}.wav"
            out = root / f"out-{ext}-{rate}-{i}.wav"
            run(ff, *args, ref)
            log = run(sys.argv[1], *args, out)
            a, b = ref.read_bytes(), out.read_bytes()
            if i >= 2 or (legacy and video and rate != "48000"):
                assert b"ffmpeg does it" in log and a == b, log
                continue
            assert b"done by smear" in log, log
            assert a[:44] == b[:44] and a[36:40] == b"data" and len(a) == len(b)
            if not video:
                assert a == b
            else:
                x, y = array.array("h", a[44:]), array.array("h", b[44:])
                error = sum((u-v)**2 for u, v in zip(x, y))
                snr = 10 * math.log10(sum(u*u for u in x) / max(1, error))
                print(f"AAC SNR {snr:.2f} dB")
                assert snr > 35
