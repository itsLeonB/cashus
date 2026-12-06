"""Preview review regressions. Fake CLIs make no cloud calls."""

from contextlib import contextmanager
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).with_name("preview.py")
ROOT = SCRIPT.parent.parent


class PreviewSafetyCLITest(unittest.TestCase):
    @contextmanager
    def cli(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "scripts").mkdir()
            (root / "infra/preview").mkdir(parents=True)
            for name in ("preview.py", "preview_pr.py", "dokploy_diagnostics.py"):
                shutil.copyfile(SCRIPT.with_name(name), root / "scripts" / name)
            binary = root / "tofu"
            binary.write_text(f"#!{sys.executable}\n" + '''import json, os, pathlib, sys, time
args = sys.argv[1:]
if args and args[0].startswith("-chdir="): args.pop(0)
command = args[0]
if command == "version":
 print(json.dumps({"terraform_version":"1.12.12"})); sys.exit(0)
entry = {"command":command, "args":args, "data":os.environ.get("TF_DATA_DIR"),
 "inputs": next((json.loads(pathlib.Path(arg.split("=", 1)[1]).read_text()) for arg in args if arg.startswith("-var-file=")), None),
 "cli_args":[k for k in os.environ if k == "TF_CLI_ARGS" or k.startswith("TF_CLI_ARGS_")],
 "session_token_present":"AWS_SESSION_TOKEN" in os.environ,
 "encryption":os.environ.get("TF_ENCRYPTION", "")}
with open(os.environ["PREVIEW_TEST_RECORD"], "a") as f: f.write(json.dumps(entry)+"\\n")
if command == "init":
 data = pathlib.Path(os.environ["TF_DATA_DIR"]); data.mkdir(parents=True, exist_ok=True)
 if os.environ.get("PREVIEW_TEST_CONCURRENT"):
  marker = data / "initializing"
  fd = os.open(marker, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
  time.sleep(0.5); os.close(fd); marker.unlink()
states_path = os.environ.get("PREVIEW_TEST_STATES")
states = json.loads(pathlib.Path(states_path).read_text()) if states_path else None
if command == "show":
 plan = json.loads(os.environ.get("PREVIEW_TEST_PLAN", json.dumps({"resource_changes":[
  {"mode":"managed","type":"neon_branch","address":"neon_branch.preview","change":{"actions":["delete"]}},
  {"mode":"managed","type":"terraform_data","address":"terraform_data.database_guard","change":{"actions":["delete"]}}]})))
 if states is not None:
  plan["prior_state"] = states[0]
 print(json.dumps(states[0] if states is not None and len(args) == 2 else plan))
if command == "output":
 print(json.dumps({"frontend_url":"https://pr-123.example.test"}))
if command == os.environ.get("PREVIEW_TEST_FAILURE_COMMAND", "apply"):
 failure = os.environ.get("PREVIEW_TEST_FAILURE")
 if failure:
  print(os.environ.get("PREVIEW_TEST_STDOUT", ""))
  print(os.environ.get("PREVIEW_TEST_STDERR", "synthetic-provider-secret"), file=sys.stderr)
  if failure == "signal":
   os.kill(os.getpid(), 15)
  if failure == "emergency":
   sys.stderr.buffer.write(bytes([255, 10]))
   print(json.dumps({"encryption_version":"v0","encrypted_data":"synthetic-recovery-state"}), file=sys.stderr)
   print("Error: Failed to persist state to backend", file=sys.stderr)
  sys.exit(1)
if command == "apply" and states is not None and len(states) > 1:
 pathlib.Path(states_path).write_text(json.dumps(states[1:]))
''')
            binary.chmod(0o700)
            config = root / "config.json"
            data = json.loads((ROOT / "infra/preview/config.example.json").read_text())
            data["settings"]["base_domain"] = "preview.example.test"
            config.write_text(json.dumps(data))
            env = dict(os.environ, TOFU=str(binary), PREVIEW_TEST_RECORD=str(root / "calls.jsonl"),
                       DOKPLOY_HOST="https://127.0.0.1:9", DOKPLOY_TOKEN="test-upstream-key",
                       R2_ACCESS_KEY_ID="test-r2-id", R2_SECRET_ACCESS_KEY="test-r2-secret",
                       NEON_API_KEY="test-neon", VERCEL_API_TOKEN="test-vercel", CLOUDFLARE_API_TOKEN="test-cf",
                       CASHUS_PREVIEW_STATE_KEY="test-only-recoverable-key-1234567890")
            command = [sys.executable, str(root / "scripts/preview.py"), "destroy", "--pr", "123",
                       "--confirm-pr", "123", "--config", str(config)]
            yield root, env, command

    def calls(self, root):
        return [json.loads(line) for line in (root / "calls.jsonl").read_text().splitlines()]

    def test_fake_tofu_uses_the_interpreter_running_the_tests(self):
        with self.cli() as (_, env, _):
            self.assertEqual(Path(env["TOFU"]).read_text().splitlines()[0], "#!" + sys.executable)

    def test_manual_database_destroy_requires_deletion_of_the_closure_guard(self):
        for kind in ("neon_branch", "neon_endpoint"):
            for guard_actions in (None, ["no-op"], ["create"], ["delete", "create"], ["delete"]):
                with self.subTest(kind=kind, guard_actions=guard_actions), self.cli() as (root, env, command):
                    changes = [{"mode": "managed", "type": kind, "address": kind + ".preview",
                                "change": {"actions": ["delete"]}}]
                    if guard_actions is not None:
                        changes.append({"mode": "managed", "type": "terraform_data", "address": "terraform_data.database_guard",
                                        "change": {"actions": guard_actions}})
                    env["PREVIEW_TEST_PLAN"] = json.dumps({"resource_changes": changes})
                    result = subprocess.run(command, cwd=root, env=env, capture_output=True, text=True, timeout=15)
                    commands = [entry["command"] for entry in self.calls(root)]
                    if guard_actions == ["delete"]:
                        self.assertEqual(result.returncode, 0, result.stderr)
                        self.assertIn("apply", commands)
                    else:
                        self.assertEqual(result.returncode, 1)
                        self.assertIn("closure guard", result.stderr)
                        self.assertIn("docs/deployment/preview-local-access.md#retry-a-partial-cleanup", result.stderr)
                        self.assertNotIn("apply", commands)

    def test_r2_does_not_inherit_an_aws_session_token(self):
        with self.cli() as (root, env, command):
            env["AWS_SESSION_TOKEN"] = "unrelated-session-token"
            result = subprocess.run(command, cwd=root, env=env, capture_output=True, timeout=15)
            self.assertEqual(result.returncode, 0)
            self.assertFalse(any(call["session_token_present"] for call in self.calls(root)))

    def test_each_run_has_private_backend_data_and_cleans_it_up(self):
        with self.cli() as (root, env, command):
            for _ in range(2):
                result = subprocess.run(command, cwd=root, env=env, capture_output=True, timeout=15)
                self.assertEqual(result.returncode, 0)
            paths = [Path(call["data"]) for call in self.calls(root) if call["command"] == "init"]
            self.assertNotEqual(paths[0], paths[1])
            self.assertTrue(all(path.parent.parent == root / ".preview/pr-123" for path in paths))
            self.assertTrue(all(not path.parent.exists() for path in paths))

    def test_same_pr_commands_can_initialize_at_once(self):
        with self.cli() as (root, env, command):
            env["PREVIEW_TEST_CONCURRENT"] = "1"
            processes = [subprocess.Popen(command, cwd=root, env=env, stdout=subprocess.PIPE,
                                          stderr=subprocess.PIPE) for _ in range(2)]
            try:
                for process in processes:
                    process.communicate(timeout=20)
                    self.assertEqual(process.returncode, 0)
            finally:
                for process in processes:
                    if process.poll() is None:
                        process.kill()
                    process.communicate()

    def test_emergency_state_survives_run_cleanup_without_terminal_output(self):
        with self.cli() as (root, env, command):
            env["PREVIEW_TEST_FAILURE"] = "emergency"
            result = subprocess.run(command, cwd=root, env=env, capture_output=True, text=True, timeout=15)
            self.assertEqual(result.returncode, 1)
            self.assertIn("Do not retry", result.stderr)
            self.assertNotIn("synthetic-recovery-state", result.stdout + result.stderr)
            self.assertNotIn("synthetic-provider-secret", result.stdout + result.stderr)
            workspace = root / ".preview/pr-123"
            artifacts = [path for path in workspace.rglob("*") if path.is_file()]
            self.assertEqual(len(artifacts), 1)
            self.assertIn("synthetic-recovery-state", artifacts[0].read_text())
            self.assertEqual(stat.S_IMODE(artifacts[0].stat().st_mode), 0o600)
            self.assertEqual(stat.S_IMODE(workspace.stat().st_mode), 0o700)
            self.assertIn(str(artifacts[0]), result.stderr)

    def test_ordinary_failure_keeps_raw_output_hidden(self):
        with self.cli() as (root, env, command):
            env["PREVIEW_TEST_FAILURE"] = "ordinary"
            result = subprocess.run(command, cwd=root, env=env, capture_output=True, text=True, timeout=15)
            self.assertEqual(result.returncode, 1)
            self.assertIn("raw output withheld", result.stderr)
            self.assertNotIn("synthetic-provider-secret", result.stdout + result.stderr)
            self.assertFalse(any(path.is_file() for path in (root / ".preview/pr-123").rglob("*")))

    def test_killed_apply_requires_state_recovery_instead_of_an_ordinary_retry(self):
        with self.cli() as (root, env, command):
            env["PREVIEW_TEST_FAILURE"] = "signal"
            result = subprocess.run(command, cwd=root, env=env, capture_output=True, text=True, timeout=15)
            self.assertEqual(result.returncode, 1)
            self.assertIn("state write outcome is unknown", result.stderr)
            self.assertIn("Do not retry", result.stderr)
            self.assertNotIn("synthetic-provider-secret", result.stdout + result.stderr)

    def test_checkout_shorthand_cannot_bypass_the_reserved_namespace(self):
        with self.cli() as (root, env, command):
            def git(*args):
                subprocess.run(["git", "-c", "user.name=Preview Test", "-c", "user.email=preview@example.test",
                                "-c", "commit.gpgsign=false", *args], cwd=root, check=True, capture_output=True)
            git("init", "-q", "-b", "safe")
            git("commit", "--allow-empty", "-qm", "fixture")
            git("switch", "-c", "cashus-preview-alias/routing")
            git("switch", "safe")
            result = subprocess.run([*command, "--branch", "@{-1}"], cwd=root, env=env,
                                    capture_output=True, text=True, timeout=15)
            self.assertEqual(result.returncode, 1)
            self.assertIn("Invalid source branch", result.stderr)
            self.assertFalse((root / "calls.jsonl").exists())
            result = subprocess.run([*command, "--branch", "feature/ordinary"], cwd=root, env=env,
                                    capture_output=True, text=True, timeout=15)
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_make_preview_clears_every_inherited_cli_argument(self):
        with self.cli() as (root, env, _):
            env.update({"TF_CLI_ARGS": "-lock=false", "TF_CLI_ARGS_init": "-input=true",
                        "TF_CLI_ARGS_fmt": "-write=true", "TF_CLI_ARGS_validate": "-json",
                        "TF_CLI_ARGS_test": "-filter=absent", "TF_CLI_ARGS_other": "unexpected"})
            result = subprocess.run(["make", "-f", str(ROOT / "Makefile"), "test-preview", "TOFU=" + env["TOFU"],
                                     "PYTHON=" + sys.executable], cwd=ROOT, env=env, text=True, capture_output=True, timeout=15)
            self.assertEqual(result.returncode, 0, result.stderr)
            calls = self.calls(root)
            self.assertEqual([call["command"] for call in calls], ["init", "fmt", "validate", "validate", "validate", "test"])
            self.assertEqual(len({call["data"] for call in calls}), 1)
            self.assertFalse(any(call["cli_args"] for call in calls))
            self.assertIn("-input=false", calls[0]["args"])

    def test_hcl_passphrase_is_literal_even_with_template_markers(self):
        binary = shutil.which(os.environ.get("TOFU", "tofu"))
        if not binary:
            self.skipTest("OpenTofu required for the HCL literal round trip")
        with self.cli() as (root, env, command):
            key = 'test-${var.missing}-%{if true}-end-$${literal}-%%{literal}-"-\\-🔑'
            env["CASHUS_PREVIEW_STATE_KEY"] = key
            result = subprocess.run(command, cwd=root, env=env, capture_output=True, timeout=15)
            self.assertEqual(result.returncode, 0)
            source = self.calls(root)[0]["encryption"]
            literal = source.removeprefix('key_provider "pbkdf2" "preview" { passphrase = ').removesuffix(' }')
            module = root / "literal"
            module.mkdir()
            (module / "main.tf").write_text('variable "expected" { type = string }\n')
            clean = {k: v for k, v in os.environ.items() if not k.startswith("TF_")}
            clean["TF_VAR_expected"] = key
            result = subprocess.run([binary, "-chdir=" + str(module), "console", "-no-color"],
                                    input=literal + " == var.expected\n", env=clean,
                                    capture_output=True, text=True, timeout=15)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(), "true")


if __name__ == "__main__":
    unittest.main()
