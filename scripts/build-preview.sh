#!/bin/sh
# docs/article-draft*.md をブラウザ確認用の HTML に変換する。
set -eu

cd "$(dirname "$0")/.."

HEADER_TMP=$(mktemp /tmp/article-preview-XXXXXX.html)
trap 'rm -f "$HEADER_TMP"' EXIT

cat << 'EOF' > "$HEADER_TMP"
<style>
body {
  max-width: 780px;
  margin: 0 auto;
  padding: 40px 20px 80px;
  font-family: -apple-system, BlinkMacSystemFont, "Hiragino Sans", "Noto Sans JP", sans-serif;
  color: #1e293b;
  background: #ffffff;
  line-height: 1.8;
  font-size: 16px;
}
h1 { font-size: 1.75rem; line-height: 1.4; border-bottom: 2px solid #e2e8f0; padding-bottom: 12px; margin-bottom: 24px; }
h2 { font-size: 1.35rem; margin-top: 2.4em; border-bottom: 1px solid #e2e8f0; padding-bottom: 6px; }
h3 { font-size: 1.12rem; margin-top: 1.8em; }
h4 { font-size: 1rem; margin-top: 1.5em; }
img {
  display: block;
  max-width: 100%;
  height: auto;
  margin: 16px auto 24px;
  border-radius: 8px;
  box-shadow: 0 2px 10px rgba(15, 23, 42, 0.08);
}
figcaption { display: none; }
pre {
  background: #0f172a;
  color: #f8fafc;
  padding: 14px 16px;
  border-radius: 8px;
  overflow-x: auto;
  line-height: 1.5;
  font-size: 0.88rem;
}
code {
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  font-size: 0.9em;
}
p code, li code, td code {
  background: #f1f5f9;
  color: #0f172a;
  padding: 2px 6px;
  border-radius: 4px;
}
table {
  width: 100%;
  border-collapse: collapse;
  margin: 20px 0;
  font-size: 0.92rem;
}
th, td {
  border: 1px solid #cbd5e1;
  padding: 8px 12px;
  text-align: left;
  vertical-align: top;
}
th { background: #f8fafc; font-weight: 600; }
hr { border: 0; border-top: 1px solid #e2e8f0; margin: 2.5em 0; }
</style>
EOF

for src in docs/article-draft*.md; do
  [ -e "$src" ] || continue
  dst="${src%.md}.html"
  base=$(basename "$src" .md)
  pandoc "$src" \
    -f gfm \
    -t html5 \
    --standalone \
    --metadata pagetitle="[$base] デジタルぬか漬け" \
    -H "$HEADER_TMP" \
    -o "$dst"
  echo "生成完了: $dst"
done
