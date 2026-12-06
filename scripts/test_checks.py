"""Exercise the shared check CLI and installed hook boundaries in disposable repos."""

import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import unittest

SOURCE = Path(__file__).resolve().parents[1]


class CheckPlanTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "scripts").mkdir()
        for name in ("checks.py", "checks.json", "git-pre-commit.sh", "python.sh"):
            path = SOURCE / "scripts" / name
            if path.exists():
                shutil.copy(path, self.root / "scripts" / name)
        for name in (".python-version", ".uv-version"):
            shutil.copy(SOURCE / name, self.root / name)
        (self.root / ".tools").symlink_to(SOURCE / ".tools", target_is_directory=True)
        self.git("init", "-q")
        (self.root / ".git/info/exclude").write_text(".tools\n")
        self.git("config", "user.email", "checks@example.test")
        self.git("config", "user.name", "Check Tests")
        shutil.copy(SOURCE / "Makefile", self.root / "Makefile")
        self.git("add", "scripts", "Makefile", ".python-version", ".uv-version")
        self.commit("README.md", "base")
        self.base = self.git("rev-parse", "HEAD").strip()

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.root, text=True)

    def commit(self, path, content):
        file = self.root / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(content)
        self.git("add", path)
        self.git("commit", "-qm", "fixture")

    def cli(self, *args, input=None, env=None, timeout=15):
        return subprocess.run([sys.executable, "scripts/checks.py", *args], cwd=self.root,
                              env={**os.environ, **(env or {})},
                              input=input, text=True, capture_output=True, timeout=timeout)

    def plan(self, *args):
        result = self.cli("--plan", *args)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def selected_scopes(self, plan):
        return {check["scope"] for check in plan["checks"] if check["selected"]}

    def test_hook_installation_only_updates_precommit(self):
        hooks = self.root / ".git/hooks"
        legacy = hooks / "pre-push"
        legacy.write_text("#!/bin/sh\nexit 99\n")
        legacy.chmod(0o755)
        result = subprocess.run(["make", "install-git-hooks"], cwd=self.root,
                                text=True, capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(legacy.read_text(), "#!/bin/sh\nexit 99\n")
        self.assertEqual((hooks / "pre-commit").read_text(),
                         (SOURCE / "scripts/git-pre-commit.sh").read_text())

    def test_full_verification_runs_all_checks_before_a_separate_plain_push(self):
        self.fake_commands("backend-standards")
        receipt = self.root / ".git/full.json"
        result = subprocess.run(["make", "check", f"CHECK_ARGS=--all --results {receipt}"],
                                cwd=self.root, text=True, capture_output=True, timeout=15)
        self.assertNotEqual(result.returncode, 0)
        evidence = json.loads(receipt.read_text())
        self.assertTrue(all(check["selected"] for check in evidence["checks"]))
        self.assertEqual({check["scope"] for check in evidence["checks"]},
                         {"backend", "frontend", "scripts", "preview"})
        self.assertTrue(evidence["inputs_unchanged"])
        self.assertEqual(next(c for c in evidence["checks"] if c["id"] == "backend-standards")["exit_code"], 9)
        installed = subprocess.run(["make", "install-git-hooks"], cwd=self.root,
                                   text=True, capture_output=True, timeout=15)
        self.assertEqual(installed.returncode, 0, installed.stdout + installed.stderr)
        remote = self.root / ".git/destination.git"
        subprocess.run(["git", "init", "--bare", "-q", str(remote)], check=True)
        pushed = subprocess.run(["git", "push", str(remote), "HEAD:refs/heads/test"], cwd=self.root,
                                text=True, capture_output=True, timeout=15)
        self.assertEqual(pushed.returncode, 0, pushed.stdout + pushed.stderr)
        destination = subprocess.check_output(["git", "--git-dir=" + str(remote),
                                               "rev-parse", "refs/heads/test"], text=True).strip()
        self.assertEqual(destination, self.git("rev-parse", "HEAD").strip())

    def test_documentation_does_not_select_builds(self):
        self.commit("docs/usage.md", "guide")
        plan = self.plan("--base", self.base)
        self.assertEqual(self.selected_scopes(plan), set())
        self.assertTrue(all(not c["selected"] for c in plan["checks"]))

    def test_mixed_migration_and_frontend_changes_select_both(self):
        self.commit("backend/cmd/migrate/main_integration_test.go", "fixture")
        self.commit("frontend/src/app.ts", "fixture")
        plan = self.plan("--base", self.base)
        self.assertEqual(self.selected_scopes(plan), {"backend", "frontend"})
        selected = {c["id"] for c in plan["checks"] if c["selected"]}
        self.assertIn("backend-tests", selected)
        self.assertIn("frontend-lint", selected)
        self.assertIn("frontend-tests", selected)

    def test_frontend_quick_and_full_checks_match_local_hook_and_ci(self):
        target = self.root / "frontend/browser/reminders.spec.ts"
        target.parent.mkdir(parents=True)
        target.write_text("browser fixture")
        self.git("add", "frontend")
        staged = self.plan("--staged", "--phase", "quick")
        self.git("commit", "-qm", "browser test fixture")
        event = self.root / ".git/event.json"
        event.write_text(json.dumps({"before": self.base}))
        quick_ids = {"frontend-lint", "frontend-browser-lint", "frontend-typecheck",
                     "frontend-tests", "frontend-build"}
        full_ids = quick_ids | {"frontend-browser", "frontend-unused-components", "frontend-openapi"}
        for phase, expected in (("quick", quick_ids), ("full", full_ids)):
            local = self.plan("--base", self.base, "--phase", phase)
            ci = self.cli("--ci", "--plan", "--phase", phase,
                          env={"GITHUB_EVENT_PATH": str(event)})
            self.assertEqual(ci.returncode, 0, ci.stderr)
            self.assertEqual(local["checks"], json.loads(ci.stdout)["checks"])
            self.assertEqual({c["id"] for c in local["checks"] if c["selected"]}, expected)
            if phase == "quick":
                self.assertEqual(local["checks"], staged["checks"])

    def test_frontend_browser_failure_fails_full_verification_but_not_precommit(self):
        self.fake_commands("frontend-browser")
        receipt = self.root / ".git/frontend.json"
        quick = self.cli("--all", "--scope", "frontend", "--phase", "quick")
        self.assertEqual(quick.returncode, 0, quick.stdout + quick.stderr)
        full = self.cli("--all", "--scope", "frontend", "--results", str(receipt))
        self.assertEqual(full.returncode, 1)
        browser = next(c for c in json.loads(receipt.read_text())["checks"]
                       if c["id"] == "frontend-browser")
        self.assertEqual((browser["status"], browser["exit_code"]), ("failed", 9))
        event = self.root / ".git/event.json"
        event.write_text(json.dumps({"before": "0" * 40}))
        ci = self.cli("--ci", "--scope", "frontend",
                      env={"GITHUB_EVENT_PATH": str(event)})
        self.assertEqual(ci.returncode, 1)
        self.assertIn("FAILED frontend-browser (exit 9)", ci.stdout)

    def test_frontend_ci_installs_matching_browser_and_keeps_failure_evidence(self):
        workflow = (SOURCE / ".github/workflows/frontend-ci.yml").read_text()
        self.assertIn("bunx --no-install playwright install --with-deps chromium", workflow)
        self.assertIn("working-directory: frontend", workflow)
        self.assertIn("if: always()", workflow)
        self.assertIn("frontend/playwright-report/", workflow)
        self.assertIn("frontend/test-results/", workflow)
        self.assertNotIn("CHROME_BIN", workflow)

    def test_frontend_plan_only_invokes_defined_package_scripts(self):
        package = json.loads((SOURCE / "frontend/package.json").read_text())
        plan = self.plan("--all", "--scope", "frontend")
        for check in plan["checks"]:
            if not check["selected"] or check["command"][:2] != ["bun", "run"]:
                continue
            command = check["command"][2]
            with self.subTest(check=check["id"]):
                self.assertTrue(command in package["scripts"] or
                                (SOURCE / "frontend" / command).is_file(),
                                f"undefined frontend command: {command}")

    def test_shared_configuration_and_root_tools_select_intended_scopes(self):
        for path, expected in (
            ("Makefile", {"backend", "frontend", "scripts", "preview"}),
            ("scripts/checks.json", {"backend", "frontend", "scripts", "preview"}),
            (".github/actions/setup-python/action.yml", {"backend", "frontend", "scripts", "preview"}),
            ("scripts/setup-tools.sh", {"backend", "frontend", "scripts", "preview"}),
            ("scripts/git-pre-commit.sh", {"backend", "frontend", "scripts", "preview"}),
            ("scripts/preview.py", {"scripts", "preview"}),
            ("infra/preview/versions.tf", {"scripts", "preview"}),
            ("frontend/tsconfig.app.json", {"frontend"}),
            ("backend/.golangci.yml", {"backend"}),
            (".github/workflows/backend-ci.yml", {"backend", "scripts"}),
            ("unknown-shared.conf", {"backend", "frontend", "scripts", "preview"}),
        ):
            with self.subTest(path=path):
                # Use a fresh commit range without replacing the runnable policy file.
                self.commit(path if path != "scripts/checks.json" else "scripts/python.sh", "fixture")
                plan = self.plan("--base", "HEAD~1")
                self.assertEqual(self.selected_scopes(plan), expected)

    def test_shared_ci_action_selects_all_scopes_across_entrypoints(self):
        path = ".github/actions/check-plan/action.yml"
        target = self.root / path
        target.parent.mkdir(parents=True)
        target.write_text("shared action fixture")
        self.git("add", path)
        staged = self.plan("--staged")
        self.git("commit", "-qm", "change shared CI plan")
        local = self.plan("--base", self.base)
        event = self.root / ".git/event.json"
        event.write_text(json.dumps({"before": self.base}))
        ci = self.cli("--plan", "--ci", env={"GITHUB_EVENT_PATH": str(event)})
        self.assertEqual(ci.returncode, 0, ci.stderr)
        for entrypoint, plan in (("local", local), ("staged", staged), ("CI", json.loads(ci.stdout))):
            with self.subTest(entrypoint=entrypoint):
                self.assertEqual(self.selected_scopes(plan), {"backend", "frontend", "scripts", "preview"})
                self.assertEqual(plan["checks"], local["checks"])

    def test_deletions_and_cross_scope_renames_keep_both_sides(self):
        self.commit("backend/old.go", "old")
        base = self.git("rev-parse", "HEAD").strip()
        (self.root / "frontend").mkdir()
        self.git("mv", "backend/old.go", "frontend/new.ts")
        self.git("commit", "-qm", "rename")
        self.assertEqual(self.selected_scopes(self.plan("--base", base)), {"backend", "frontend"})
        self.git("rm", "frontend/new.ts")
        self.git("commit", "-qm", "delete")
        self.assertEqual(self.selected_scopes(self.plan("--base", "HEAD~1")), {"frontend"})

    def test_local_staged_and_ci_selection_match(self):
        self.commit("backend/model.go", "fixture")
        local = self.plan("--base", self.base)
        output = self.root / ".git/ci-output"
        ci = self.plan("--base", self.base, "--github-output", str(output))
        self.assertEqual(local["checks"], ci["checks"])
        event = self.root / ".git/event.json"
        event.write_text(json.dumps({"pull_request": {"base": {"sha": self.base}}}))
        actual_ci = self.cli("--ci", "--plan", env={"GITHUB_EVENT_PATH": str(event)})
        self.assertEqual(actual_ci.returncode, 0, actual_ci.stderr)
        self.assertEqual(local["checks"], json.loads(actual_ci.stdout)["checks"])
        self.assertIn("backend=true", output.read_text())
        self.assertIn("frontend=false", output.read_text())
        (self.root / "backend/model.go").write_text("staged")
        self.git("add", "backend/model.go")
        staged = self.plan("--staged", "--phase", "quick")
        self.assertEqual({c["id"] for c in staged["checks"] if c["selected"]},
                         {"backend-format", "backend-standards", "backend-lint"})

    def fake_commands(self, failed=None):
        path = self.root / "scripts/checks.json"
        policy = json.loads(path.read_text())
        for check in policy["checks"]:
            check.pop("cwd", None)
            check.pop("requires", None)
            check["command"] = [sys.executable, "-c", "import sys; sys.exit(%d)" % (9 if check["id"] == failed else 0)]
        path.write_text(json.dumps(policy))
        self.git("add", "scripts/checks.json")
        self.git("commit", "-qm", "fake executable tool boundary")

    def test_missing_prerequisites_stop_before_any_check_runs(self):
        self.fake_commands()
        policy_path = self.root / "scripts/checks.json"
        policy = json.loads(policy_path.read_text())
        policy["checks"][0]["command"] = [sys.executable, "-c",
            "from pathlib import Path; Path('.git/should-not-run').touch()"]
        policy["checks"][1]["requires"] = ["/missing/required-tool"]
        policy_path.write_text(json.dumps(policy))
        receipt = self.root / ".git/prerequisites.json"
        result = self.cli("--all", "--scope", "backend", "--phase", "quick", "--results", str(receipt))
        self.assertEqual(result.returncode, 1)
        self.assertFalse((self.root / ".git/should-not-run").exists())
        self.assertIn("/missing/required-tool", result.stderr)
        self.assertIn("make setup-tools", result.stderr)
        checks = {c["id"]: c for c in json.loads(receipt.read_text())["checks"]}
        self.assertEqual(checks["backend-format"]["status"], "skipped")
        self.assertEqual(checks["backend-standards"]["status"], "failed")
        self.assertEqual(checks["backend-standards"]["exit_code"], 127)

    def test_missing_timeout_blocks_integration_before_any_check_runs(self):
        self.fake_commands()
        source = json.loads((SOURCE / "scripts/checks.json").read_text())
        required = next(c for c in source["checks"] if c["id"] == "backend-integration")["requires"]
        policy_path = self.root / "scripts/checks.json"
        policy = json.loads(policy_path.read_text())
        policy["checks"][0]["command"] = [sys.executable, "-c",
            "from pathlib import Path; Path('.git/should-not-run').touch()"]
        next(c for c in policy["checks"] if c["id"] == "backend-integration")["requires"] = required
        policy_path.write_text(json.dumps(policy))
        directory = self.root / ".git/tool-bin"
        directory.mkdir()
        for name in ("go", "docker", "bash"):
            (directory / name).symlink_to(shutil.which(name))
        (directory / "git").symlink_to("/usr/bin/git")
        receipt = self.root / ".git/timeout-prerequisite.json"
        result = self.cli("--all", "--scope", "backend", "--results", str(receipt),
                          env={"PATH": str(directory)})
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertFalse((self.root / ".git/should-not-run").exists())
        self.assertEqual(json.loads(receipt.read_text())["missing_prerequisites"],
                         {"backend-integration": ["timeout"]})

    def test_prerequisite_failure_does_not_attach_an_old_check_log(self):
        self.fake_commands("backend-format")
        receipt_path = self.root / ".git/reused.json"
        result = self.cli("--all", "--check", "backend-format", "--results", str(receipt_path))
        self.assertEqual(result.returncode, 1)
        policy_path = self.root / "scripts/checks.json"
        policy = json.loads(policy_path.read_text())
        policy["checks"][0]["requires"] = ["/missing/new-prerequisite"]
        policy_path.write_text(json.dumps(policy))
        result = self.cli("--all", "--check", "backend-format", "--results", str(receipt_path))
        self.assertEqual(result.returncode, 1)
        check = json.loads(receipt_path.read_text())["checks"][0]
        self.assertEqual(check["exit_code"], 127)
        self.assertNotIn("output_log", check)

    def test_unselected_prerequisites_do_not_block_a_check(self):
        self.fake_commands()
        policy_path = self.root / "scripts/checks.json"
        policy = json.loads(policy_path.read_text())
        policy["checks"][1]["requires"] = ["/missing/unselected-tool"]
        policy_path.write_text(json.dumps(policy))
        result = self.cli("--all", "--check", "backend-format")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout + result.stderr, "")

    def test_prerequisites_use_the_check_working_directory(self):
        self.fake_commands()
        directory = self.root / "backend"
        directory.mkdir()
        helper = directory / "helper"
        helper.write_text("#!/bin/sh\nexit 0\n")
        helper.chmod(0o755)
        policy_path = self.root / "scripts/checks.json"
        policy = json.loads(policy_path.read_text())
        policy["checks"][0].update(cwd="backend", requires=["./helper"])
        policy_path.write_text(json.dumps(policy))
        result = self.cli("--all", "--check", "backend-format")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        helper.unlink()
        result = self.cli("--all", "--check", "backend-format")
        self.assertEqual(result.returncode, 1)
        self.assertIn("./helper", result.stderr)

    def test_full_verification_saves_failure_output_and_exact_exit_code(self):
        self.fake_commands()
        policy_path = self.root / "scripts/checks.json"
        policy = json.loads(policy_path.read_text())
        policy["checks"][0]["command"] = [sys.executable, "-c",
            "import sys; print('failure evidence', file=sys.stderr); sys.exit(9)"]
        policy_path.write_text(json.dumps(policy))
        self.git("add", "scripts/checks.json")
        self.git("commit", "-qm", "failing command fixture")
        head = self.git("rev-parse", "HEAD").strip()
        path = self.root / ".git/full.json"
        result = self.cli("--all", "--results", str(path))
        self.assertEqual(result.returncode, 1)
        receipt = json.loads(path.read_text())
        self.assertEqual(receipt["sha"], head)
        failed = next(c for c in receipt["checks"] if c["id"] == "backend-format")
        self.assertEqual(failed["exit_code"], 9)
        self.assertIn("failure evidence", Path(failed["output_log"]).read_text())
        self.assertEqual(Path(failed["output_log"]).stat().st_mode & 0o777, 0o600)

    def test_success_is_silent_even_when_a_check_writes_to_stderr(self):
        self.fake_commands()
        path = self.root / "scripts/checks.json"
        policy = json.loads(path.read_text())
        policy["checks"][0]["command"] = [sys.executable, "-c",
            "import sys; print('successful stdout'); print('successful stderr', file=sys.stderr)"]
        path.write_text(json.dumps(policy))
        result = self.cli("--all", "--check", "backend-format")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertEqual(result.stderr, "")

    def test_different_receipts_keep_separate_failure_logs(self):
        self.fake_commands()
        policy_path = self.root / "scripts/checks.json"
        logs = []
        for name in ("before", "after"):
            policy = json.loads(policy_path.read_text())
            policy["checks"][0]["command"] = [sys.executable, "-c",
                f"import sys; print('{name} evidence'); sys.exit(9)"]
            policy_path.write_text(json.dumps(policy))
            receipt = self.root / f".git/{name}.json"
            result = self.cli("--all", "--check", "backend-format", "--results", str(receipt))
            self.assertEqual(result.returncode, 1)
            check = json.loads(receipt.read_text())["checks"][0]
            logs.append(Path(check["output_log"]))
        self.assertNotEqual(logs[0], logs[1])
        self.assertEqual(logs[0].read_text().strip(), "before evidence")
        self.assertEqual(logs[1].read_text().strip(), "after evidence")

    @unittest.skipIf(os.geteuid() == 0, "root can write despite directory permissions")
    def test_log_write_error_preserves_the_check_output_and_exit_code(self):
        self.fake_commands()
        directory = self.root / ".git"
        receipt = directory / "write-error.json"
        receipt.touch()
        policy_path = self.root / "scripts/checks.json"
        policy = json.loads(policy_path.read_text())
        policy["checks"][0]["command"] = [sys.executable, "-c",
            f"import os,sys; print('original failure evidence'); os.chmod({str(directory)!r}, 0o500); sys.exit(9)"]
        policy_path.write_text(json.dumps(policy))
        try:
            result = self.cli("--all", "--check", "backend-format", "--results", str(receipt))
        finally:
            directory.chmod(0o700)
        self.assertEqual(result.returncode, 1)
        check = json.loads(receipt.read_text())["checks"][0]
        self.assertEqual(check["exit_code"], 9)
        self.assertNotIn("output_log", check)
        self.assertIn("original failure evidence", result.stdout)
        self.assertIn("could not save", result.stderr)

    def test_failure_shows_both_streams_and_the_exit_code(self):
        self.fake_commands()
        path = self.root / "scripts/checks.json"
        policy = json.loads(path.read_text())
        policy["checks"][0]["command"] = [sys.executable, "-c",
            "import sys; print('failure stdout'); print('failure stderr', file=sys.stderr); sys.exit(9)"]
        path.write_text(json.dumps(policy))
        result = self.cli("--all", "--check", "backend-format")
        self.assertEqual(result.returncode, 1)
        self.assertIn("failure stdout", result.stdout)
        self.assertIn("failure stderr", result.stdout)
        self.assertIn("FAILED backend-format (exit 9)", result.stdout)
        self.assertNotIn("PASSED ", result.stdout)
        self.assertNotIn("SKIPPED ", result.stdout)

    def test_failures_record_pass_fail_skip_for_local_and_ci_checks(self):
        self.fake_commands("backend-standards")
        base = self.git("rev-parse", "HEAD").strip()
        self.commit("backend/model.go", "fixture")
        results = self.root / ".git/check-results.json"
        result = self.cli("--base", base, "--phase", "quick", "--results", str(results))
        self.assertEqual(result.returncode, 1)
        receipt = json.loads(results.read_text())
        states = {c["id"]: c["status"] for c in receipt["checks"]}
        self.assertEqual(states["backend-format"], "passed")
        self.assertEqual(states["backend-standards"], "failed")
        self.assertEqual(states["frontend-lint"], "skipped")
        self.assertEqual(receipt["sha"], self.git("rev-parse", "HEAD").strip())
        self.assertTrue(receipt["inputs_unchanged"])
        event = self.root / ".git/event.json"
        event.write_text(json.dumps({"before": base}))
        ci = self.cli("--ci", "--phase", "quick", env={"GITHUB_EVENT_PATH": str(event)})
        self.assertEqual(ci.returncode, 1, ci.stdout + ci.stderr)
        self.assertIn("FAILED backend-standards", ci.stdout)
        local_make = subprocess.run(["make", "check-quick", f"PYTHON={sys.executable}",
                                     f"CHECK_ARGS=--base {base}"], cwd=self.root,
                                    capture_output=True, text=True, timeout=15)
        self.assertNotEqual(local_make.returncode, 0)
        self.assertIn("FAILED backend-standards", local_make.stdout)

    def test_precommit_runs_only_quick_checks_and_rejects_unstaged_versions(self):
        self.fake_commands()
        self.commit("backend/model.go", "old")
        (self.root / "backend/model.go").write_text("staged")
        self.git("add", "backend/model.go")
        env = {**os.environ, "PYTHON": sys.executable}
        hook = subprocess.run(["sh", "scripts/git-pre-commit.sh"], cwd=self.root,
                              env=env, text=True, capture_output=True, timeout=15)
        self.assertEqual(hook.returncode, 0, hook.stderr)
        self.assertEqual(hook.stdout, "")
        self.assertEqual(hook.stderr, "")
        (self.root / "backend/model.go").write_text("unstaged")
        result = self.cli("--staged", "--phase", "quick")
        self.assertEqual(result.returncode, 1)
        self.assertIn("unstaged", result.stderr)

    def test_missing_executable_blocks_other_selected_checks(self):
        self.fake_commands()
        path = self.root / "scripts/checks.json"
        policy = json.loads(path.read_text())
        policy["checks"][0]["command"] = ["/no/such/check-tool"]
        policy["checks"][1]["command"] = [sys.executable, "-c", "import time; time.sleep(5)"]
        policy["checks"][1]["timeout"] = 0.05
        path.write_text(json.dumps(policy))
        result = self.cli("--all", "--scope", "backend", "--phase", "quick")
        self.assertEqual(result.returncode, 1)
        self.assertIn("FAILED backend-format", result.stdout)
        self.assertNotIn("FAILED backend-standards", result.stdout)

    def test_timeout_allows_cleanup_and_still_reports_failure(self):
        self.fake_commands()
        path = self.root / "scripts/checks.json"
        policy = json.loads(path.read_text())
        policy["checks"][0]["command"] = [sys.executable, "-c", """
import signal
import sys
import time
from pathlib import Path
def cleanup(*_args):
    time.sleep(0.1)
    Path('.git/cleaned').write_text('done')
    sys.exit(0)
signal.signal(signal.SIGTERM, cleanup)
time.sleep(60)
"""]
        policy["checks"][0]["timeout"] = 0.5
        path.write_text(json.dumps(policy))
        receipt = self.root / ".git/timeout.json"
        result = self.cli("--all", "--check", "backend-format", "--results", str(receipt))
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertTrue((self.root / ".git/cleaned").exists(), "check cleanup did not run")
        check = json.loads(receipt.read_text())["checks"][0]
        self.assertEqual((check["status"], check["exit_code"]), ("failed", 124))

    def test_timeout_kills_a_check_that_ignores_termination(self):
        self.fake_commands()
        path = self.root / "scripts/checks.json"
        policy = json.loads(path.read_text())
        policy["checks"][0]["command"] = [sys.executable, "-c",
            "import signal,time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(60)"]
        policy["checks"][0]["timeout"] = 0.5
        path.write_text(json.dumps(policy))
        receipt = self.root / ".git/timeout.json"
        result = self.cli("--all", "--check", "backend-format", "--results", str(receipt), timeout=30)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        check = json.loads(receipt.read_text())["checks"][0]
        self.assertEqual((check["status"], check["exit_code"]), ("failed", 124))
        self.assertGreaterEqual(check["seconds"], 20)

    @unittest.skipUnless(sys.platform.startswith("linux"), "descendant state verification requires Linux /proc")
    def test_timeout_kills_descendant_after_leader_exits(self):
        self.fake_commands()
        path = self.root / "scripts/checks.json"
        policy = json.loads(path.read_text())
        child = """
import os
from pathlib import Path
import signal
import time
signal.signal(signal.SIGTERM, signal.SIG_IGN)
Path('.git/descendant.pid').write_text(str(os.getpid()))
time.sleep(60)
"""
        policy["checks"][0]["command"] = [sys.executable, "-c", f"""
from pathlib import Path
import subprocess
import sys
import time
subprocess.Popen([sys.executable, '-c', {child!r}],
                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
while not Path('.git/descendant.pid').exists():
    time.sleep(0.01)
time.sleep(60)
"""]
        policy["checks"][0]["timeout"] = 1
        path.write_text(json.dumps(policy))
        pidfile = self.root / ".git/descendant.pid"
        def cleanup():
            if pidfile.exists():
                try:
                    os.kill(int(pidfile.read_text()), signal.SIGKILL)
                except ProcessLookupError:
                    pass
        self.addCleanup(cleanup)
        receipt = self.root / ".git/timeout.json"
        result = self.cli("--all", "--check", "backend-format", "--results", str(receipt), timeout=30)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertTrue(pidfile.exists(), "descendant did not start")
        try:
            state = Path(f"/proc/{int(pidfile.read_text())}/stat").read_text().split()[2]
        except FileNotFoundError:
            state = None
        self.assertIn(state, (None, "Z", "X"), "descendant still runs after timeout")
        check = json.loads(receipt.read_text())["checks"][0]
        self.assertEqual((check["status"], check["exit_code"]), ("failed", 124))
        self.assertGreaterEqual(check["seconds"], 20)

    def test_changed_inputs_invalidate_a_receipt(self):
        self.fake_commands()
        path = self.root / "scripts/checks.json"
        policy = json.loads(path.read_text())
        policy["checks"][0]["command"] = [sys.executable, "-c", "from pathlib import Path; Path('new-input.conf').write_text('changed')"]
        path.write_text(json.dumps(policy))
        receipt = self.root / ".git/receipt.json"
        result = self.cli("--all", "--scope", "backend", "--phase", "quick", "--results", str(receipt))
        self.assertEqual(result.returncode, 1)
        self.assertFalse(json.loads(receipt.read_text())["inputs_unchanged"])
        self.assertIn("inputs changed", result.stderr)

    def test_repo_local_check_tools_do_not_depend_on_path(self):
        policy = json.loads((SOURCE / "scripts/checks.json").read_text())
        for check_id, binary in (("backend-security", "gosec"), ("preview-format", "tofu")):
            with self.subTest(check=check_id):
                check = next(c for c in policy["checks"] if c["id"] == check_id)
                executable = SOURCE / check.get("cwd", ".") / check["command"][0]
                self.assertEqual(executable.resolve(), SOURCE / ".tools/bin" / binary)
        setup = (SOURCE / ".github/actions/setup-preview/action.yml").read_text()
        self.assertNotIn("GITHUB_PATH", setup)
        self.assertIn('make setup-preview-tools', setup)
        installer = (SOURCE / "scripts/setup-tools.sh").read_text()
        self.assertIn('GOBIN="$root/.tools/bin" go -C "$root/backend" install', installer)
        backend = (SOURCE / ".github/workflows/backend-ci.yml").read_text()
        self.assertIn('make setup-go-tools', backend)

    def test_ci_configuration_keeps_all_entrypoints_on_the_same_plan(self):
        action = (SOURCE / ".github/actions/check-plan/action.yml").read_text()
        self.assertIn("scripts/python.sh scripts/checks.py --ci --plan", action)
        self.assertIn("./.github/actions/setup-python", action)
        for workflow, scope in (("backend", "backend"), ("frontend", "frontend"), ("preview", "scripts")):
            text = (SOURCE / f".github/workflows/{workflow}-ci.yml").read_text()
            with self.subTest(workflow=workflow):
                self.assertIn("./.github/actions/check-plan", text)
                self.assertIn(f"scripts/checks.py --ci --scope {scope}", text)
                self.assertNotIn("    paths:", text)  # No second changed-path policy.
                self.assertIn("fetch-depth: 0", text)
                self.assertIn("ubuntu-24.04", text)
                self.assertNotIn("/usr/bin/python3", text)
                self.assertIn("--results .check-results/", text)
        pins = (SOURCE / "infra/preview/versions.tf").read_text()
        setup = (SOURCE / "scripts/setup-tools.sh").read_text()
        import re
        version = re.search(r'required_version\s*=\s*"= ([^"]+)"', pins).group(1)
        self.assertIn(f"/v{version}/tofu_{version}_linux_amd64.zip", setup)
        policy = json.loads((SOURCE / "scripts/checks.json").read_text())
        scripts = next(c for c in policy["checks"] if c["id"] == "scripts-tests")
        self.assertEqual(scripts["command"], ["make", "test-scripts"])


if __name__ == "__main__":
    unittest.main()
