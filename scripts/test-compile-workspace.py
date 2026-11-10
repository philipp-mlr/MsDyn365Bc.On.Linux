#!/usr/bin/env python3
"""Tests for scripts/compile-workspace.py. Run: python3 scripts/test-compile-workspace.py

A fake altool stands in for the compiler: per workspace folder it writes an
.app into --outfolder, and fails a folder whose dependency is not in
--packagecachepath yet, the way altool fails with AL1022.
"""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest

SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "compile-workspace.py")

FAKE_ALTOOL = r'''#!/usr/bin/env python3
import json, os, sys
args = sys.argv[1:]
if args[:2] != ["workspace", "compile"] or os.environ.get("FAKE_NO_WORKSPACE"):
    print("ERROR(S):\n  Verb 'workspace' is not recognized.")
    sys.exit(1)
if "--help" in args:
    print("Usage:\n  altool workspace compile <workspaceFile> [options]")
    sys.exit(0)
ws = json.load(open(args[2]))
opt = {args[i]: args[i + 1] for i in range(3, len(args) - 1, 2)}
with open(os.environ["FAKE_ALTOOL_CALLS"], "a") as log:
    log.write(json.dumps({"folders": [f["path"] for f in ws["folders"]], "opt": opt,
                          "stdin_is_null": os.path.samefile("/dev/stdin", "/dev/null"),
                          "term": os.environ.get("TERM")}) + "\n")
def write_log(folder, name, lines):
    # the shape of a real altool project log (AL 17)
    log_dir = opt.get("--logdirectory")
    if not log_dir:
        return
    os.makedirs(log_dir, exist_ok=True)
    with open(os.path.join(log_dir, name + "_20261110_094535.log"), "w") as log:
        log.write(f"Compilation started at: 2026-11-10 09:45:35\nProject: {name}\n"
                  f"Path: {folder}\nCommand: alc -project:\"{folder}\"\n{'=' * 80}\n\n"
                  "[OUT] Microsoft (R) AL Compiler version 17.0.34.45391\n")
        for line in lines:
            log.write("[OUT] " + line + "\n")
        log.write(f"\n{'=' * 80}\nExit code: {1 if lines else 0}\n")
failed = False
for f in ws["folders"]:
    app = json.load(open(os.path.join(f["path"], "app.json")))
    missing = [d["name"] for d in app.get("dependencies", [])
               if not os.path.exists(os.path.join(opt["--packagecachepath"], d["name"] + ".app"))]
    if missing or app["name"] in os.environ.get("FAKE_FAIL", ""):
        failed = True
        write_log(f["path"], app["name"], json.loads(os.environ.get("FAKE_LOG_LINES", "[]")))
        continue
    write_log(f["path"], app["name"], [])
    import zipfile
    with zipfile.ZipFile(os.path.join(opt["--outfolder"], app["name"] + ".app"), "w") as z:
        z.writestr("NavxManifest.xml",
                   f'<Package><App Id="{app["id"]}" Name="{app["name"]}" Publisher="P" '
                   f'Version="1.0.0.0" /></Package>')
sys.exit(1 if failed else 0)
'''


class CompileWorkspaceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        self.altool = os.path.join(self.root, "altool")
        with open(self.altool, "w") as f:
            f.write(FAKE_ALTOOL)
        os.chmod(self.altool, os.stat(self.altool).st_mode | stat.S_IEXEC)
        self.calls = os.path.join(self.root, "calls.jsonl")
        self.cache = os.path.join(self.root, "symbols")
        os.mkdir(self.cache)
        self.out = os.path.join(self.root, "build")
        # Core <- Sales <- Sales Test, and Shipping independent
        self.core = self.app("Core")
        self.sales = self.app("Sales", deps=("Core",))
        self.test = self.app("Sales Test", deps=("Sales", "Core"))
        self.shipping = self.app("Shipping")

    def app(self, name, deps=()):
        folder = os.path.join(self.root, "apps", name.replace(" ", "_"))
        os.makedirs(folder)
        with open(os.path.join(folder, "app.json"), "w") as f:
            json.dump({"id": name.lower(), "name": name, "publisher": "P", "version": "1.0.0.0",
                       "dependencies": [{"id": d.lower(), "name": d, "publisher": "P",
                                         "version": "1.0.0.0"} for d in deps]}, f)
        return folder

    def run_script(self, *dirs, flags=(), altool_options=(), env=None):
        e = dict(os.environ, FAKE_ALTOOL_CALLS=self.calls, **(env or {}))
        cmd = [sys.executable, SCRIPT, "--altool", self.altool, "--package-cache", self.cache,
               "--out-dir", self.out, *flags, *dirs]
        if altool_options:
            cmd += ["--", *altool_options]
        return subprocess.run(cmd, capture_output=True, text=True, env=e)

    def altool_calls(self):
        if not os.path.exists(self.calls):
            return []
        with open(self.calls) as f:
            return [json.loads(line) for line in f]

    def test_dependencies_compile_in_an_earlier_wave(self):
        r = self.run_script(self.test, self.sales, self.core, self.shipping)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        waves = [sorted(os.path.basename(p) for p in c["folders"]) for c in self.altool_calls()]
        self.assertEqual(waves, [["Core", "Shipping"], ["Sales"], ["Sales_Test"]])

    def test_altool_never_writes_into_the_package_cache(self):
        self.run_script(self.core, self.sales)
        for call in self.altool_calls():
            self.assertEqual(call["opt"]["--packagecachepath"], self.cache)
            self.assertNotEqual(os.path.realpath(call["opt"]["--outfolder"]),
                                os.path.realpath(self.cache))

    def test_every_app_ends_up_in_out_dir_and_package_cache(self):
        self.run_script(self.core, self.sales, self.test)
        for name in ("Core", "Sales", "Sales Test"):
            self.assertTrue(os.path.isfile(os.path.join(self.out, name + ".app")), name)
            self.assertTrue(os.path.isfile(os.path.join(self.cache, name + ".app")), name)

    def test_options_after_double_dash_reach_every_wave(self):
        self.run_script(self.core, self.sales, flags=("--max-cpu", "3"),
                        altool_options=("--ruleset", "r.json"))
        self.assertEqual({c["opt"]["--maxcpucount"] for c in self.altool_calls()}, {"3"})
        self.assertEqual({c["opt"]["--ruleset"] for c in self.altool_calls()}, {"r.json"})

    def test_without_max_cpu_altool_picks_its_default(self):
        self.run_script(self.core)
        self.assertNotIn("--maxcpucount", self.altool_calls()[0]["opt"])

    def test_altool_gets_no_stdin(self):
        self.run_script(self.core)
        self.assertTrue(self.altool_calls()[0]["stdin_is_null"])

    def test_altool_gets_a_term_when_the_caller_has_none(self):
        # altool's progress display crashes (ArgumentOutOfRangeException) when
        # TERM is unset, as it is for a CI runner service
        env = {k: v for k, v in os.environ.items() if k != "TERM"}
        env["FAKE_ALTOOL_CALLS"] = self.calls
        r = subprocess.run([sys.executable, SCRIPT, "--altool", self.altool, "--package-cache",
                            self.cache, "--out-dir", self.out, self.core],
                           capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.altool_calls()[0]["term"], "dumb")

    def test_a_term_the_caller_set_is_kept(self):
        self.run_script(self.core, env={"TERM": "xterm"})
        self.assertEqual(self.altool_calls()[0]["term"], "xterm")

    def test_failed_wave_stops_and_fails(self):
        r = self.run_script(self.core, self.sales, self.test, env={"FAKE_FAIL": "Sales"})
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(len(self.altool_calls()), 2)
        self.assertIn("Sales", r.stdout + r.stderr)

    LOG_LINES = [
        "src/Sales/Orders.Codeunit.al(5,9): error AL0118: The name 'Foo' does not exist in the current context.",
        "src/Sales/Orders.Codeunit.al(7,1): warning AL0432: Method 'Bar' is marked for removal.",
        "error AL1022: A package with publisher 'Microsoft', name 'System' could not be found",
    ]

    def fail_sales(self, *, gha=True, lines=None, summary=None):
        log_dir = os.path.join(self.root, "compile-logs")
        env = {"FAKE_FAIL": "Sales", "FAKE_LOG_LINES": json.dumps(lines or self.LOG_LINES)}
        if gha:
            env["GITHUB_ACTIONS"] = "true"
        else:
            env["GITHUB_ACTIONS"] = ""
        env["GITHUB_STEP_SUMMARY"] = summary or ""
        r = self.run_script(self.core, self.sales,
                            flags=("--log-dir", log_dir, "--name-root", self.root), env=env)
        self.assertNotEqual(r.returncode, 0)
        return r

    def test_failed_wave_prints_the_compiler_errors_of_the_failed_app(self):
        r = self.fail_sales(gha=False)
        out = r.stdout + r.stderr
        self.assertIn("compile errors in Sales", out)
        self.assertIn("src/Sales/Orders.Codeunit.al(5,9): error AL0118: The name 'Foo'", out)
        self.assertIn("error AL1022: A package with publisher 'Microsoft'", out)
        self.assertNotIn("warning AL0432", out)
        self.assertNotIn("compile errors in Core", out)

    def test_failed_wave_annotates_errors_at_their_repo_path(self):
        r = self.fail_sales()
        self.assertIn("::error file=apps/Sales/src/Sales/Orders.Codeunit.al,line=5,col=9,"
                      "title=AL0118 (Sales)::The name 'Foo' does not exist in the current context.",
                      r.stdout)
        self.assertIn("::error title=AL1022 (Sales)::A package with publisher 'Microsoft', "
                      "name 'System' could not be found", r.stdout)

    def test_no_annotations_outside_github_actions(self):
        r = self.fail_sales(gha=False)
        self.assertNotIn("::error", r.stdout + r.stderr)

    def test_annotation_text_is_escaped(self):
        r = self.fail_sales(lines=["a.al(1,1): error AL0001: 100% sure, no: really"])
        self.assertIn("::error file=apps/Sales/a.al,line=1,col=1,title=AL0001 (Sales)"
                      "::100%25 sure, no: really", r.stdout)

    def test_failed_wave_writes_the_errors_to_the_job_summary(self):
        summary = os.path.join(self.root, "summary.md")
        self.fail_sales(summary=summary)
        with open(summary) as f:
            text = f.read()
        self.assertIn("### Compile failed", text)
        self.assertIn("`apps/Sales/src/Sales/Orders.Codeunit.al:5`", text)
        self.assertIn("**AL0118**", text)
        self.assertIn("**AL1022**", text)
        self.assertNotIn("AL0432", text)

    def test_errors_per_app_are_capped(self):
        lines = [f"a.al({i},1): error AL0118: e{i}" for i in range(1, 81)]
        r = self.fail_sales(gha=False, lines=lines)
        out = r.stdout + r.stderr
        self.assertIn("e50", out)
        self.assertNotIn("e51", out)
        self.assertIn("30 more", out)

    def test_failed_wave_without_error_lines_points_at_the_log(self):
        r = self.fail_sales(gha=False, lines=["something else went wrong"])
        self.assertIn("no error lines in", r.stdout + r.stderr)

    def test_name_from_dir_names_each_app_after_its_dir(self):
        r = self.run_script(self.core, self.sales, flags=("--name-from-dir",))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(sorted(os.listdir(self.out)), ["Core.app", "Sales.app"])
        self.run_script(self.test, flags=("--name-from-dir",))
        self.assertIn("Sales_Test.app", os.listdir(self.out))

    def test_name_from_dir_uses_the_path_only_when_folder_names_collide(self):
        # the same rule as scripts/app-artifact-name.sh, so publish finds the files
        root = os.path.join(self.root, "repo")
        a = self.app_in(root, "apps/Core/app", "Core")
        b = self.app_in(root, "apps/Sales/app", "Sales", deps=("Core",))
        t = self.app_in(root, "apps/Sales/test", "Sales Test", deps=("Sales",))
        peers = ["apps/Core/app", "apps/Sales/app", "apps/Sales/test"]
        flags = ["--name-from-dir", "--name-root", root]
        for p in peers:
            flags += ["--name-peer", p]
        r = self.run_script(a, b, t, flags=tuple(flags))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(sorted(os.listdir(self.out)),
                         ["apps-Core-app.app", "apps-Sales-app.app", "test.app"])
        helper = os.path.join(os.path.dirname(SCRIPT), "app-artifact-name.sh")
        for d, got in (("apps/Core/app", "apps-Core-app"), ("apps/Sales/test", "test")):
            want = subprocess.run(["bash", "-c", f'. "{helper}"; app_artifact_name "$@"', "_", d, *peers],
                                  capture_output=True, text=True, check=True).stdout.strip()
            self.assertEqual(want, got)

    def app_in(self, root, rel, name, deps=()):
        folder = os.path.join(root, rel)
        os.makedirs(folder)
        with open(os.path.join(folder, "app.json"), "w") as f:
            json.dump({"id": name.lower(), "name": name, "publisher": "P", "version": "1.0.0.0",
                       "dependencies": [{"id": d.lower(), "name": d, "publisher": "P",
                                         "version": "1.0.0.0"} for d in deps]}, f)
        return folder

    def test_altool_dll_runs_through_dotnet(self):
        fake_dotnet_dir = os.path.join(self.root, "bin")
        os.mkdir(fake_dotnet_dir)
        dotnet = os.path.join(fake_dotnet_dir, "dotnet")
        with open(dotnet, "w") as f:
            f.write('#!/bin/sh\nshift\nexec "$ALTOOL_SCRIPT" "$@"\n')
        os.chmod(dotnet, 0o755)
        e = dict(os.environ, FAKE_ALTOOL_CALLS=self.calls, ALTOOL_SCRIPT=self.altool,
                 PATH=fake_dotnet_dir + os.pathsep + os.environ["PATH"])
        r = subprocess.run([sys.executable, SCRIPT, "--altool-dll", "/x/altool.dll",
                            "--package-cache", self.cache, "--out-dir", self.out, self.core],
                           capture_output=True, text=True, env=e)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(len(self.altool_calls()), 1)

    def test_dir_without_app_json_is_skipped(self):
        # as the per-dir compile does ("skip <dir> (no app.json)")
        empty = os.path.join(self.root, "apps", "Docs")
        os.makedirs(empty)
        r = self.run_script(self.core, empty)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn(f"skip {empty} (no app.json)", r.stderr)
        self.assertEqual([os.path.basename(p) for p in self.altool_calls()[0]["folders"]],
                         ["Core"])

    def test_only_dirs_without_app_json_compiles_nothing(self):
        empty = os.path.join(self.root, "apps", "Docs")
        os.makedirs(empty)
        r = self.run_script(empty)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.altool_calls(), [])

    def test_altool_without_workspace_compile_fails_with_the_fix(self):
        # AL 16's altool has no workspace verb
        r = self.run_script(self.core, env={"FAKE_NO_WORKSPACE": "1"})
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("al_tool_version", r.stderr)
        self.assertEqual(self.altool_calls(), [])

    def test_dependency_cycle_fails_before_compiling(self):
        a = self.app("A", deps=("B",))
        b = self.app("B", deps=("A",))
        r = self.run_script(a, b)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("cycle", r.stdout + r.stderr)
        self.assertEqual(self.altool_calls(), [])


if __name__ == "__main__":
    unittest.main()
