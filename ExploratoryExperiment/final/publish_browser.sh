#!/bin/bash
# Publish the stimulus browser into a subfolder of the disney-pages repo:
#   https://lingqi000809.github.io/disney-pages/stimuli/
#
# Only $SUBDIR/ is replaced; everything else in the repo (e.g. the pilot
# survey at the root) is left alone. The page needs the NAMED audio
# (excerpts_8s/, gated/), which is git-ignored in DisneyFormula, so this runs
# locally instead of as a GitHub Action.
#
# Usage (from anywhere):  bash ExploratoryExperiment/final/publish_browser.sh
set -euo pipefail

SITE_REPO="${SITE_REPO:-disney-pages}"
SUBDIR="${SUBDIR:-stimuli}"
GH_USER="LingQi000809"
REMOTE="git@github.com:${GH_USER}/${SITE_REPO}.git"

HERE="$(cd "$(dirname "$0")" && pwd)"
BUILD="$HERE/.site_build"            # git-ignored working copy of the site repo

rm -rf "$BUILD"
git clone -q --depth 1 "$REMOTE" "$BUILD"
cd "$BUILD"

rm -rf "$SUBDIR"
mkdir -p "$SUBDIR/audio/excerpts" "$SUBDIR/audio/gated"
cp "$HERE/browser/data.json" "$SUBDIR/"
cp "$HERE"/excerpts_8s/*.mp3 "$SUBDIR/audio/excerpts/"
cp "$HERE"/gated/*.mp3 "$SUBDIR/audio/gated/"
sed -e 's#const AUDIO_BASE = "../excerpts_8s/";#const AUDIO_BASE = "audio/excerpts/";#' \
    -e 's#const GATE_BASE  = "../gated/";#const GATE_BASE  = "audio/gated/";#' \
    "$HERE/browser/index.html" > "$SUBDIR/index.html"
grep -q 'audio/excerpts/' "$SUBDIR/index.html" || { echo "AUDIO_BASE rewrite failed" >&2; exit 1; }

git add -A "$SUBDIR"
if git diff --cached --quiet; then
  echo "Site already up to date."
else
  git commit -qm "Update stimulus browser"    # neutral message: the repo is public
  git push -q origin HEAD
  echo "Pushed. Live in ~1 min at https://lingqi000809.github.io/${SITE_REPO}/${SUBDIR}/"
fi
