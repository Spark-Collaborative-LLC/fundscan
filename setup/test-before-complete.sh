#!/usr/bin/env bash
#
# test-before-complete.sh
#
# Runs on the TaskCompleted event. If the test suite fails, this exits 2,
# which Claude Code treats as a hard block: the task cannot be marked
# complete, and the failure output below is handed back to be fixed.
#
# The point of doing this in a hook rather than in CLAUDE.md is that a
# hook is code. It runs every time, identically, regardless of how the
# conversation has drifted. An instruction in CLAUDE.md is a prompt, and
# a prompt can be reinterpreted or skipped.
#
# Scope: this gates only work that touches the data pipeline. Answering a
# question, reading a report, or discussing findings runs no tests, so the
# extra usage lands where a silent error would actually be expensive.
#
# INSTALL: see setup/INSTALL.md

cat >/dev/null            # consume the hook's JSON payload on stdin

cd "$CLAUDE_PROJECT_DIR" || exit 2

# Only gate the pipeline. If nothing under fundscan/ or profiles/ has
# changed since the hook was installed, let the task complete without
# spending a test run. Set FUNDSCAN_ALWAYS_TEST=1 to test regardless.
RECENT=$(find fundscan profiles -newer .claude/settings.json \
         \( -name '*.py' -o -name '*.yaml' \) 2>/dev/null | head -1)
if [ -z "$RECENT" ] && [ "$FUNDSCAN_ALWAYS_TEST" != "1" ]; then
  exit 0
fi

OUTPUT_FILE="$(mktemp)"
trap 'rm -f "$OUTPUT_FILE"' EXIT

python3 -B -m fundscan.verify >"$OUTPUT_FILE" 2>&1
STATUS=$?

if [ "$STATUS" -eq 0 ]; then
  exit 0
fi

echo "The fundscan test suite is failing. Fix these before marking the task complete." >&2
echo "" >&2
tail -n 120 "$OUTPUT_FILE" >&2
exit 2
