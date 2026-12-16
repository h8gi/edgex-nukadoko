#!/bin/sh
# photos/ 内の .HEIC / .heic を EXIF 除去・sRGB 変換済みの .jpg に変換し、元の HEIC を消す。
set -eu

cd "$(dirname "$0")/.."
mkdir -p photos

found=0
for src in photos/*.HEIC photos/*.heic; do
  [ -e "$src" ] || continue
  found=1
  dst="${src%.*}.jpg"
  magick "$src" -auto-orient -colorspace sRGB -strip -quality 88 "$dst"
  rm -f "$src"
  echo "変換完了(EXIF除去済み): $dst"
done

if [ "$found" = "0" ]; then
  echo "変換対象の HEIC ファイルはありません。"
fi
