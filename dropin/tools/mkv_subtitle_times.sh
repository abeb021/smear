#!/bin/sh
# Compare cue times against FFmpeg, including the text track written to MP4.
set -eu
smear=${1:-build/smear}
export SMEAR_FFMPEG=${SMEAR_FFMPEG:-$(command -v ffmpeg)} SMEAR_SAY=1
d=$(mktemp -d)
trap 'rm -rf "$d"' EXIT
printf '1\n00:00:00,500 --> 00:00:02,000\nHello\n' >"$d/sub.srt"
for audio in aac libopus; do
    "$SMEAR_FFMPEG" -v error -f lavfi -i testsrc2=s=320x240:r=30:d=3 \
        -f lavfi -i sine=440:r=48000:d=3 -i "$d/sub.srt" \
        -c:v libx264 -c:a "$audio" -c:s srt "$d/$audio.mkv"
    for ext in srt vtt ass mp4; do
        set -- -v error -i "$d/$audio.mkv"
        if [ "$ext" = mp4 ]; then set -- "$@" -c:v copy -c:a copy -c:s mov_text; fi
        "$SMEAR_FFMPEG" "$@" "$d/ref-$audio.$ext"
        "$smear" "$@" "$d/out-$audio.$ext" 2>"$d/log"
        grep 'done by smear' "$d/log"
        for name in ref out; do
            "$SMEAR_FFMPEG" -v error -i "$d/$name-$audio.$ext" -map 0:s:0 -f srt - >"$d/$name"
        done
        diff -u "$d/ref" "$d/out"
    done
done
