#!/bin/sh
# Compare the picture at a time between two pictures of an MKV with sound against FFmpeg.
set -eu
smear=${1:-build/smear}
export SMEAR_FFMPEG=${SMEAR_FFMPEG:-$(command -v ffmpeg)} SMEAR_SAY=1
d=$(mktemp -d)
trap 'rm -rf "$d"' EXIT
bad=0
for audio in aac libopus; do
    "$SMEAR_FFMPEG" -v error -nostdin -f lavfi -i testsrc2=s=320x240:r=25:d=4 \
        -f lavfi -i sine=440:r=48000:d=4 -c:v libx264 -c:a "$audio" "$d/$audio.mkv"
    for at in 2 2.01 2.02 2.03 2.04 2.05 3.33; do
        set -- -v error -nostdin -y -ss "$at" -i "$d/$audio.mkv" -frames:v 1
        "$SMEAR_FFMPEG" "$@" "$d/ref.png"
        "$smear" "$@" "$d/out.png" 2>"$d/log"
        grep -q 'done by smear' "$d/log" || { cat "$d/log"; exit 1; }
        for name in ref out; do
            "$SMEAR_FFMPEG" -v error -nostdin -i "$d/$name.png" -f rawvideo "$d/$name.raw" -y
        done
        cmp -s "$d/ref.raw" "$d/out.raw" || { echo "$audio at $at: another picture"; bad=1; }
    done
done
exit $bad
