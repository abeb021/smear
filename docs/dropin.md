# FFmpeg-compatible CLI

The [smear CLI](../README.md#install) accepts FFmpeg arguments. It inspects
the requested operation, input streams, options and output container. If a
command needs FFmpeg, smear passes the full command to that executable.
It can still process supported inputs without FFmpeg installed.

## Check the route

```sh
SMEAR_SAY=1 smear -i film.mkv -c copy film.mp4
```

Look for `done by smear` or `ffmpeg does it` on standard error. The latter
includes a reason for the handoff. Diagnostics stay separate from media on
standard output. `-smear_say` also enables routing diagnostics.

| Setting | Effect |
| --- | --- |
| `SMEAR_USE=best` | Use the [default rules](../dropin/rules.blood). |
| `SMEAR_USE=ours` | Prefer native implementations, including optional encoders. Unsupported combinations can still go to FFmpeg. |
| `SMEAR_USE=ffmpeg` | Send the command to FFmpeg. |
| `SMEAR_FFMPEG=/path/to/ffmpeg` | Select a specific fallback executable. |
| `SMEAR_FFPROBE=/path/to/ffprobe` | Select the fallback for [smear-probe](ffprobe.md). |

The default policy prefers FFmpeg for some encodes, including Opus and MP3
settings outside the measured native range. See [MP3](mp3.md#default-route-in-smear).
Encoder names select compatible options. Different encoders can produce
different files and quality at the same settings.

## Choose a video track

For an MP4 or MOV with several video tracks, select one HEVC stream for
raw video or PNG output. In a file with HEVC, AAC and HEVC in that order,
`0:v:1` selects stream 2. The number counts all video codecs from zero.

```sh
SMEAR_SAY=1 smear -i dual.mp4 -map 0:v:0 -f rawvideo first.yuv
SMEAR_SAY=1 smear -i dual.mov -map 0:v:1 -frames:v 1 -vf scale=384:-2 second.png
```

With several video tracks, the default choice, `-map 0:v`, multiple maps
and selection of another codec still go to FFmpeg for these outputs.

## HTTPS on Linux

The Linux archive includes `smear-tls`. For a source build, install the
OpenSSL 3 development headers and place both executables in the same directory.

```sh
mkdir -p build
blood build dropin --release -o build/smear
blood build dropin.tls.main --release -o build/smear-tls
```

If the helper is unavailable, FFmpeg handles HTTPS inputs.

## Windows

See [smear on Windows](windows.md).

## Use a different executable name

The archive installer supports `--link-ffmpeg` and `--link-ffprobe`. It
leaves existing commands in place. To isolate the change to one application,
see the [yt-dlp example](yt-dlp.md).

For more examples, see [everyday commands](everyday.md) or run
`smear --skill` to print the [agent skill](../.agents/skills/smear/SKILL.md).
