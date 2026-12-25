#!/usr/bin/env bash
# Build arXiv submission zip (sources + 00README). Run after `make pdf`.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

ZIP_NAME="${1:-agents-unite-consensus-arxiv.zip}"
STAGING="$(mktemp -d)"
trap 'rm -rf "$STAGING"' EXIT

for f in main.tex extended.tex references.bib main.bbl; do
  [[ -f "$f" ]] || { echo "error: missing $f — run make pdf first" >&2; exit 1; }
  cp "$f" "$STAGING/"
done
if [[ -d figures ]]; then
  mkdir -p "$STAGING/figures"
  cp -a figures/. "$STAGING/figures/"
fi

cat > "$STAGING/00README" <<'EOF'
main.tex
extended.tex
references.bib
main.bbl
figures/pipeline.tex

To build locally:
  pdflatex main
  bibtex main
  pdflatex main
  pdflatex main

Uses IEEEtran document class (available on TeX Live and arXiv).
EOF

(
  cd "$STAGING"
  zip -q -r "$ROOT/$ZIP_NAME" .
)

echo "Wrote $ROOT/$ZIP_NAME"