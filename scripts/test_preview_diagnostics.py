"""Safe OpenTofu failure receipts at the fake executable boundary; no cloud calls."""

import json
import stat
import subprocess
import sys
import unittest

import preview
import test_preview_safety as safety

SECRET = "synthetic-private-token-DO-NOT-PRINT"


def diagnostic(address="vercel_alias.preview", detail=None, **fields):
    # OpenTofu 1.12.12: views/json_view.go and jsonentities/diagnostic.go.
    event = {"@module": "tofu.ui", "@level": "error", "@message": SECRET,
             "type": "diagnostic", "diagnostic": {
                 "severity": "error", "summary": SECRET, "address": address,
                 "detail": detail if detail is not None else
                 "Could not create alias, unexpected error: cert_missing - " + SECRET,
                 "snippet": {"code": SECRET}, "range": {"filename": SECRET}}}
    event.update(fields)
    return event


class PreviewDiagnosticTest(unittest.TestCase):
    def cli(self):
        return safety.PreviewSafetyCLITest().cli()

    def run_failure(self, root, env, command, output, failing_command="apply"):
        env.update(PREVIEW_TEST_FAILURE="structured", PREVIEW_TEST_STDOUT=output,
                   PREVIEW_TEST_FAILURE_COMMAND=failing_command)
        result = subprocess.run(command, cwd=root, env=env, text=True, capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 1)
        self.assertNotIn(SECRET, result.stdout + result.stderr)
        self.assertNotIn("synthetic-provider-secret", result.stdout + result.stderr)
        return result

    def assert_no_artifacts(self, root):
        self.assertFalse(any(p.is_file() for p in (root / ".preview/pr-123").rglob("*")))

    def test_safe_code_survives_an_outer_handler_that_hides_the_exception(self):
        wrapper = """import os, sys
sys.path.insert(0, 'scripts')
import preview
try:
    preview.run_tofu(os.environ['TOFU'], '.', ['apply', '-json'], os.environ)
except preview.PreviewError:
    print('Outer handler: raw errors withheld.', file=sys.stderr)
    sys.exit(1)
"""
        with self.cli() as (root, env, _):
            result = self.run_failure(root, env, [sys.executable, "-c", wrapper], json.dumps(diagnostic()))
            self.assertIn("resource=vercel_alias.preview code=cert_missing", result.stderr)
            self.assertIn("Outer handler: raw errors withheld.", result.stderr)
            self.assert_no_artifacts(root)

    def test_known_vercel_codes_are_safe_on_plan_and_apply(self):
        for failing_command, address, noun, code in (
                ("plan", "vercel_alias.preview", "alias", "cert_missing"),
                ("apply", "vercel_deployment.preview", "deployment", "git_branch_not_found")):
            with self.subTest(command=failing_command), self.cli() as (root, env, command):
                event = diagnostic(address, f"Could not create {noun}, unexpected error: {code} - {SECRET}")
                result = self.run_failure(root, env, command, json.dumps(event), failing_command)
                self.assertIn(f"resource={address}", result.stderr)
                self.assertIn(f"code={code}", result.stderr)
                self.assertIn("raw output withheld", result.stderr)
                self.assert_no_artifacts(root)

    def test_dokploy_http_status_excludes_route_message_and_unknown_code(self):
        with self.cli() as (root, env, command):
            event = diagnostic('dokploy_application.workload["api"]',
                               f"POST /application.create: https://private.invalid/{SECRET} "
                               f"(code {SECRET}, http 502)")
            result = self.run_failure(root, env, command, json.dumps(event))
            self.assertIn('resource=dokploy_application.workload["api"]', result.stderr)
            self.assertIn("HTTP=502", result.stderr)
            self.assertNotIn("code=", result.stderr)
            self.assertNotIn("/application.create", result.stderr)
            self.assertNotIn("private.invalid", result.stderr)
            self.assert_no_artifacts(root)

    def test_unknown_and_malformed_inputs_use_only_the_fixed_error(self):
        invalid = [
            SECRET, "{", "[]", "null", "42", '"' + SECRET + '"',
            json.dumps(diagnostic(address="vercel_alias." + SECRET)),
            json.dumps(diagnostic(address='dokploy_application.workload["' + SECRET + '"]')),
            json.dumps(diagnostic(address="module." + SECRET + ".vercel_alias.preview")),
            json.dumps(diagnostic(address={SECRET: "vercel_alias.preview"})),
            json.dumps(diagnostic(detail="Could not create alias, unexpected error: " + SECRET + " - cert_missing")),
            json.dumps(diagnostic(detail="Could not create alias, unexpected error: cert_missing" + SECRET + " - message")),
            json.dumps(diagnostic(detail="https://private.invalid/cert_missing?http=502&token=" + SECRET)),
            json.dumps(diagnostic(detail={SECRET: "cert_missing"})),
            json.dumps(diagnostic(**{"@module": SECRET})),
            json.dumps(diagnostic(**{"@level": "info"})),
            json.dumps(diagnostic(type="outputs")),
            json.dumps(diagnostic(diagnostic=[SECRET])),
            json.dumps(diagnostic(diagnostic=None)),
            json.dumps(diagnostic(diagnostic={"severity": "warning", "address": "vercel_alias.preview",
                                             "summary": SECRET, "detail": "cert_missing"})),
        ]
        for status in ("099", "600", "999", "502" + SECRET, "5020", "5.02", "-502"):
            invalid.append(json.dumps(diagnostic("dokploy_application.nats",
                           f"POST /application.create: {SECRET} (code UNKNOWN, http {status})")))
        invalid.append("[" * 1100 + "0" + "]" * 1100)
        for output in invalid:
            with self.subTest(output=output), self.cli() as (root, env, command):
                result = self.run_failure(root, env, command, output)
                self.assertEqual(result.stderr, "OpenTofu apply failed (exit 1); raw output withheld, remote state retained.\n")
                self.assert_no_artifacts(root)

    def test_only_diagnostics_not_plan_output_hook_or_state_fields_supply_metadata(self):
        event = diagnostic()
        for kind in ("outputs", "planned_change", "apply_errored", "log"):
            with self.subTest(type=kind), self.cli() as (root, env, command):
                event["type"] = kind
                event["outputs"] = {SECRET: diagnostic()}
                result = self.run_failure(root, env, command, json.dumps(event))
                self.assertNotIn("resource=", result.stderr)
                self.assertNotIn("code=", result.stderr)
                self.assert_no_artifacts(root)

    def test_json_emergency_dump_survives_cleanup_without_persistence_diagnostic(self):
        # OperationJSON.EmergencyDumpState emits this log with a JSON object, not a string.
        event = {"@module": "tofu.ui", "@level": "info", "@message": "Emergency state dump",
                 "type": "log", "state": {"encryption_version": "v0", "encrypted_data": SECRET}}
        with self.cli() as (root, env, command):
            output = json.dumps(event) + "\n" + json.dumps(diagnostic())
            result = self.run_failure(root, env, command, output)
            self.assertIn("Do not retry", result.stderr)
            self.assertNotIn("Safe diagnostics", result.stderr)
            workspace = root / ".preview/pr-123"
            artifacts = list(workspace.glob("recovery-*.log"))
            self.assertEqual(len(artifacts), 1)
            self.assertEqual(stat.S_IMODE(workspace.stat().st_mode), 0o700)
            self.assertEqual(stat.S_IMODE(artifacts[0].stat().st_mode), 0o600)
            recovered = json.loads(artifacts[0].read_text().splitlines()[0])
            self.assertEqual(recovered["state"], event["state"])
            self.assertIn(str(artifacts[0]), result.stderr)
            self.assertFalse(any(p.is_dir() for p in workspace.iterdir()))

    def test_json_state_write_summary_survives_json_escapes(self):
        event = diagnostic(diagnostic={"severity": "error", "summary": "Failed to persist state to backend",
                                       "detail": SECRET})
        output = json.dumps(event).replace("Failed to persist", r"Failed\u0020to\u0020persist")
        with self.cli() as (root, env, command):
            result = self.run_failure(root, env, command, output)
            self.assertIn("Do not retry", result.stderr)
            self.assertEqual(len(list((root / ".preview/pr-123").glob("recovery-*.log"))), 1)

    def test_recovery_write_failure_does_not_print_emergency_state(self):
        with self.cli() as (root, env, _):
            env["PREVIEW_TEST_FAILURE"] = "emergency"
            with self.assertRaises(preview.PreviewError) as error:
                preview.run_tofu(env["TOFU"], root, ["apply", "-json", "saved.plan"], env,
                                 recovery_dir=root / "missing-directory")
            self.assertIn("could not be saved", str(error.exception))
            self.assertIn("Do not retry", str(error.exception))
            self.assertNotIn("synthetic-recovery-state", str(error.exception))

    def test_lifecycle_uses_json_ui_without_changing_show_output_or_locking(self):
        with self.cli() as (root, env, command):
            result = subprocess.run(command, cwd=root, env=env, text=True, capture_output=True, timeout=15)
            self.assertEqual(result.returncode, 0, result.stderr)
            calls = safety.PreviewSafetyCLITest().calls(root)
            self.assertEqual([c["command"] for c in calls], ["init", "plan", "show", "apply"])
            for call in calls:
                self.assertEqual(call["args"].count("-json"), 1)
                self.assertNotIn("-lock=false", call["args"])
            for call in calls[1::2]:
                self.assertIn("-input=false", call["args"])
                self.assertIn("-lock-timeout=60s", call["args"])
            self.assertTrue(calls[-1]["args"][-1].endswith("preview.tfplan"))

    def test_successful_show_and_output_return_unchanged_json(self):
        with self.cli() as (root, env, _):
            for args in (["show", "-json", "saved.plan"], ["output", "-json", "preview"]):
                with self.subTest(command=args[0]):
                    expected = {"resource_changes": [{"mode": "managed", "type": "neon_branch",
                                "address": "neon_branch.preview", "change": {"actions": ["delete"]}}]}
                    if args[0] == "output":
                        expected = {"frontend_url": "https://pr-123.example.test"}
                    env["PREVIEW_TEST_PLAN"] = json.dumps(expected)
                    text = preview.run_tofu(env["TOFU"], root, args, env)
                    self.assertEqual(text, json.dumps(expected) + "\n")


if __name__ == "__main__":
    unittest.main()
