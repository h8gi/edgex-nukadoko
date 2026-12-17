#!/bin/sh
# 漬ける前・漬けた後の写真をタイトルつきの横並び 1 枚画像に合成する(EXIF なし)。
set -eu

cd "$(dirname "$0")/.."

FONT="/System/Library/Fonts/ヒラギノ角ゴシック W6.ttc"

make_pair() {
  left_src="$1"
  left_title="$2"
  right_src="$3"
  right_title="$4"
  out="$5"

  magick \
    \( \
      \( "$left_src" -resize x920 -gravity center -crop 1140x920+0+0 +repage \) \
      -background white -fill "#0f172a" -font "$FONT" -pointsize 50 \
      -gravity north -splice 0x92 -annotate +0+22 "$left_title" \
    \) \
    \( -size 28x1012 xc:white \) \
    \( \
      \( "$right_src" -resize x920 -gravity center -crop 1140x920+0+0 +repage \) \
      -background white -fill "#0f172a" -font "$FONT" -pointsize 50 \
      -gravity north -splice 0x92 -annotate +0+22 "$right_title" \
    \) \
    +append \
    -bordercolor white -border 24x20 \
    -strip -quality 88 "$out"

  echo "生成完了: $out"
}

make_pair \
  "photos/2026-12-13-warm-before.jpg" "漬ける前" \
  "photos/2026-12-14-warm-after.jpg"  "10 時間後（常温）" \
  "photos/compare-warm-before-after.jpg"

make_pair \
  "photos/2026-12-14-cold-before.jpg" "漬ける前" \
  "photos/2026-12-15-cold-after.jpg"  "21.5 時間後（冷蔵庫）" \
  "photos/compare-cold-before-after.jpg"

make_pair \
  "photos/2026-12-14-warm-cut.jpg" "常温（10 時間）" \
  "photos/2026-12-15-cold-cut.jpg" "冷蔵庫（21.5 時間）" \
  "photos/compare-warm-cold-cut.jpg"
