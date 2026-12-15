#!/bin/bash
# Weekly refresh: scrape -> build -> check -> publish.
#
#   ./weekly.sh            full run, pushes docs/ if every check passes
#   ./weekly.sh --no-push  same, but leaves the result uncommitted
#
# Order matters:
#   1. Athletics site (box scores, roster, photos). No login. Required.
#   2. Synergy (team dashboard + shot locations). Optional: if the session can't
#      be renewed without an email 2FA code, this step is skipped and the cards
#      are still published with last week's shots. Never waits for a code.
#   3. Build both pages, run the data audit and both browser check suites.
#      Any failure -> nothing is pushed, yesterday's site stays up.
# Every request to either site waits 3-6 s. Log: logs/weekly-YYYY-MM-DD.log

set -u
cd "$(dirname "$0")"
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:$PATH"
export SYNERGY_NO_2FA_WAIT=1
mkdir -p logs
LOG="logs/weekly-$(date +%F).log"
exec > >(tee -a "$LOG") 2>&1
echo "=== weekly refresh $(date) ==="

notify() { osascript -e "display notification \"$1\" with title \"Waterloo Warriors refresh\"" 2>/dev/null || true; }
fail() { echo "FAILED: $1"; notify "Failed: $1 (see $LOG)"; exit 1; }

python3 src/scrape_athletics.py || fail "athletics scrape"

SYNERGY=ok
if python3 -c "import sys; sys.path.insert(0,'src'); import synergy_auth as A; A.ensure()"; then
  python3 src/scrape_usports.py || SYNERGY="scrape failed"
  [ "$SYNERGY" = ok ] && { python3 src/scrape_shots.py || SYNERGY="shots failed"; }
else
  SYNERGY="no session (email 2FA needed? run: python3 src/do_auth.py)"
fi
echo "synergy: $SYNERGY"

python3 src/build_dashboard.py || fail "dashboard build"
python3 src/waterloo_report.py || fail "Waterloo report"
python3 src/build_tracker.py   || fail "tracker build"
python3 tools/audit.py         || fail "data audit"
./tools/check_dashboard.sh     || fail "dashboard checks"
./tools/check_dashboard.sh tracker || fail "tracker checks"

if [ "${1:-}" = "--no-push" ]; then
  echo "checks passed; --no-push, leaving docs/ uncommitted"
else
  git add docs
  if git diff --cached --quiet; then
    echo "no changes to publish"
  else
    git -c user.name=jordanngo205 commit -qm "Weekly data refresh $(date +%F)" && git push -q || fail "git push"
    echo "published"
  fi
fi

if [ "$SYNERGY" = ok ]; then notify "Done. Site updated."
else notify "Cards updated; Synergy skipped: $SYNERGY"; fi
echo "=== done $(date) ==="
