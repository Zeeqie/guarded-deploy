#!/usr/bin/env bash
# Turn a screen recording into a README GIF (macOS: ffmpeg + osascript; no other tools).
#
# usage: COLORS=128 docs/demo/make_gif.sh <in.mp4> <out.gif> <crop|none> <seg>...
#   crop = ffmpeg crop w:h:x:y in source pixels, or "none"
#   seg  = start:end:speed in source seconds; speed 1 = real time, anything else = sped up
#
# Each segment: trim -> speed (setpts) -> crop -> scale to 1000 px wide -> burned-in label
# ("real time" or "<speed>x speed", so a viewer can never mistake sped-up footage for real
# timings) -> concat -> 12 fps -> one shared palette (palettegen/paletteuse, no dithering).
# Labels are drawn with AppKit via label.js because this ffmpeg build has no drawtext.
set -euo pipefail

in=$1 out=$2 crop=$3
shift 3
here=$(cd "$(dirname "$0")" && pwd)
labels=$(mktemp -d)
trap 'rm -rf "$labels"' EXIT

osascript -l JavaScript "$here/label.js" "real time" "$labels/real.png" >/dev/null
inputs=(-i "$in" -i "$labels/real.png")
fc="" n=0 cat_in="" extra=2
for seg in "$@"; do
  IFS=: read -r a b sp <<<"$seg"
  if [[ "$sp" == 1 ]]; then
    lbl=1
  else
    osascript -l JavaScript "$here/label.js" "${sp}x speed" "$labels/speed$n.png" >/dev/null
    inputs+=(-i "$labels/speed$n.png")
    lbl=$extra
    extra=$((extra + 1))
  fi
  cf=""
  [[ "$crop" != none ]] && cf="crop=$crop,"
  fc+="[0:v]trim=start=$a:end=$b,setpts=(PTS-STARTPTS)/$sp,${cf}scale=1000:-2:flags=lanczos[v$n];"
  fc+="[v$n][$lbl:v]overlay=x=W-w-12:y=12[o$n];"
  cat_in+="[o$n]"
  n=$((n + 1))
done
fc+="${cat_in}concat=n=$n:v=1:a=0,fps=12,split[s1][s2];"
fc+="[s1]palettegen=max_colors=${COLORS:-128}:stats_mode=diff[p];"
fc+="[s2][p]paletteuse=dither=none:diff_mode=rectangle"

ffmpeg -v error -y "${inputs[@]}" -filter_complex "$fc" -an "$out"
ls -l "$out"
