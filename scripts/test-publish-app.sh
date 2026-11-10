#!/usr/bin/env bash
# Unit tests for the failure reporting of scripts/publish-app.sh.
# Run: bash scripts/test-publish-app.sh
#
# A fake curl on PATH answers with FAKE_CODE and the body in FAKE_BODY; no BC needed.
set -u
here=$(cd "$(dirname "$0")" && pwd)
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

mkdir "$tmp/bin"
cat > "$tmp/bin/curl" <<'EOF'
#!/usr/bin/env bash
out=""
while [ $# -gt 0 ]; do
  case "$1" in -o) out="$2"; shift ;; esac
  shift
done
printf '%s' "$FAKE_BODY" > "$out"
printf '%s' "$FAKE_CODE"
EOF
chmod +x "$tmp/bin/curl"
touch "$tmp/My.App.app"

fail=0
# run <code> <body> [GITHUB_ACTIONS value]; sets rc, out, summary
run() {
  : > "$tmp/summary.md"
  out=$(PATH="$tmp/bin:$PATH" FAKE_CODE="$1" FAKE_BODY="$2" GITHUB_ACTIONS="${3-true}" \
        GITHUB_STEP_SUMMARY="$tmp/summary.md" \
        bash -c '. "$1/publish-app.sh"; bc_publish_app "$2" http://x/BC/dev u:p' _ "$here" "$tmp/My.App.app" 2>&1)
  rc=$?
  summary=$(cat "$tmp/summary.md")
}
check() { # check <description> <condition...>
  local what="$1"; shift
  if "$@"; then echo "ok   $what"; else echo "FAIL $what"; fail=1; fi
}
# shellcheck disable=SC2329  # called through check
has() { [[ "$1" == *"$2"* ]]; }
# shellcheck disable=SC2329
lacks() { [[ "$1" != *"$2"* ]]; }

dup='{"Message":"Publishing failed due to '"'"'The application object of type '"'"'TableExtension'"'"' with the ID '"'"'50196'"'"' is defined in multiple apps.'"'"'. The original extensions have been restored.\n\n","ErrorType":"InvalidOperation"}'
run 422 "$dup"
check "a failed publish returns 1" [ "$rc" -eq 1 ]
check "the annotation carries BC's message" has "$out" \
  "::error title=Publish failed: My.App.app::Publishing failed due to 'The application object of type 'TableExtension' with the ID '50196' is defined in multiple apps.'. The original extensions have been restored."
check "the job summary names the app and the message" has "$summary" \
  "- \`My.App.app\` (HTTP 422): Publishing failed due to 'The application object"
check "the job summary has the heading" has "$summary" "### Publish failed"
check "the body is still printed in full" has "$out" '"ErrorType":"InvalidOperation"'

run 500 'Internal error: 100% broken'
check "a body that is not JSON is used as is, escaped" has "$out" \
  "::error title=Publish failed: My.App.app::Internal error: 100%25 broken"

run 422 "$dup" ""
check "no annotation outside GitHub Actions" lacks "$out" "::error"
check "no summary outside GitHub Actions" [ -z "$summary" ]

run 422 '{"Message":"The extension is already deployed"}'
check "an already-deployed 422 still succeeds" [ "$rc" -eq 0 ]
check "and reports nothing" lacks "$out" "::error"

run 200 ''
check "HTTP 200 reports nothing" lacks "$out$summary" "failed"

exit $fail
