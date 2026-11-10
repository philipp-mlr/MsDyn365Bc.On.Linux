# Clear failure messages for compile and publish

## Why

When `bc-test-from-source.yml` fails at compile or publish, the run page and
the PR show only `Process completed with exit code 1`.

- **Workspace compile:** altool prints `✗ <app> … Log: compile-logs/<app>_<ts>.log`.
  The `error ALxxxx` lines exist only in that file, which is neither printed
  nor uploaded. The cause is lost once the runner cleans up
  (fond-of/bc-apps run 42793014577, Apps-CH).
- **Publish:** `publish-app.sh` prints the response body into a 5,000-line
  log, but the run page doesn't show it (same run, Apps-DE: TableExtension
  50196 defined in two apps).

Goal: whoever opens a failed run or PR sees why it failed, without reading the log.

## Approaches

1. **Report the cause in the script that hits it (picked).** compile-workspace.py
   and publish-app.sh already know the error, so they emit it as an
   annotation plus a job-summary line.
2. A separate `if: failure()` step that explains the failure afterwards.
   This splits the knowledge: publish would have to write a file just for
   that step.
3. A GitHub problem matcher. Compiler paths are relative to the app folder,
   so annotations would point at the wrong file, and publish errors aren't covered.

## Design

**compile-workspace.py.** When a wave fails, for every app in the wave read
its newest log in `--log-dir` and collect the lines matching
`[OUT] <file>(<line>,<col>): error <code>: <msg>` or `[OUT] error <code>: <msg>`.

- Job log: per failed app, a block `compile errors in <app name>:` with the
  error lines (capped at 50 per app).
- Annotations: `::error file=<repo path>,line=<l>,col=<c>,title=<code>::<msg>`.
  The repo path is the app dir relative to `--name-root` joined with the
  file, so the annotation lands on the PR's "Files changed" tab. Errors
  without a file get `::error title=<code> (<app>)::<msg>`. GitHub shows at
  most 10 error annotations per step, so the job log block is the complete list.
- `$GITHUB_STEP_SUMMARY` (only when set): a `### Compile failed` section with
  one line per error: `` `<app>` `<file>:<line>` **<code>** <msg> ``.
- Only `error` lines. Warnings and analyzer info stay in the logs.

**publish-app.sh.** On every failing return, also emit
`::error title=Publish failed: <app file>::<message>`, where `<message>` is
the JSON `Message` field of the body (fallback: the first 500 characters of
the body, or the timeout text). Add the same line to `$GITHUB_STEP_SUMMARY`
under `### Publish failed`. `::error` output is only written when
`GITHUB_ACTIONS=true`, so local runs and bcdev aren't affected.
Messages are escaped per GitHub's workflow-command rules (`%`, `\r`, `\n`).

**Workflow.** Upload `compile-logs/` as artifact `compile-logs-<suffix>` with
`if: failure()`, `if-no-files-found: ignore`.

## Non-goals

- No PR comment (needs extra permissions and update-in-place logic).
- No change to the per-dir compile path (it already prints the compiler output).
- No change in what counts as a failure.

## Tests

- `scripts/test-compile-workspace.py`: the fake altool writes a log in
  altool's format for a failing folder. Assert that the job log block,
  annotation lines (repo-relative path) and summary appear.
- New `scripts/test-publish-app.sh`, or a Python test with curl stubbed via
  PATH: a 422 with the JSON body yields the `::error` line with the
  extracted message and a summary line.
- Real check: rerun the fond-of/bc-apps PR #2444 build against the bumped
  pin, and both causes should appear on the run page.

## Rollout

Branch `ci/clear-failure-messages` off `fork/ci/fond-of-combined`, merge into
it, then bump the pinned SHA in `fond-of/bc-apps/.github/workflows/LinuxBuild.yaml`.
Optional upstream PR to StefanMaron/MsDyn365Bc.On.Linux afterwards.
