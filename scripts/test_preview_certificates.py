"""Delayed frontend certificates must not require a manual preview retry."""

from contextlib import contextmanager
import json
import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import preview
from test_preview_diagnostics import diagnostic, SECRET
import test_preview_safety as safety


class PreviewCertificateTest(unittest.TestCase):
    @contextmanager
    def lifecycle(self, replies, command="apply"):
        with safety.PreviewSafetyCLITest().cli() as (root, env, _):
            config = json.loads((root / "config.json").read_text())
            args = SimpleNamespace(command=command, redeploy=False, pr=123, confirm_pr=123,
                                   branch="feature/test", requested_sha="a" * 40)
            with patch.dict(os.environ, env), \
                    patch.object(preview, "__file__", str(root / "scripts/preview.py")), \
                    patch.object(preview, "dokploy_call", return_value=preview.DOKPLOY_VERSION), \
                    patch.object(preview, "production_defaults", return_value={}), \
                    patch.object(preview, "discover_keys", return_value=[]), \
                    patch.object(preview, "preview_inputs", return_value={}), \
                    patch.object(preview, "validate_public_values"), \
                    patch.object(preview, "cloud_preflight", return_value="cname.vercel.test"), \
                    patch.object(preview, "run_tofu", side_effect=replies) as tofu, \
                    patch.object(preview, "wait_for_frontend_tls") as wait:
                yield lambda: preview.lifecycle(args, config, "proxy", "key", quiet=True), tofu, wait

    def test_delayed_certificate_waits_then_replans_before_retry(self):
        plan = json.dumps({"resource_changes": []})
        replies = ["", "", plan, preview.FrontendCertificatePending("fixed error"),
                   "", plan, "", '{"frontend_url":"https://pr-123.preview.example.test"}']
        with self.lifecycle(replies) as (run, tofu, wait):
            self.assertEqual(run()["frontend_url"], "https://pr-123.preview.example.test")
            wait.assert_called_once_with("https://pr-123.preview.example.test")
            commands = [call.args[2][0] for call in tofu.call_args_list]
            self.assertEqual(commands, ["init", "plan", "show", "apply", "plan", "show", "apply", "output"])
            plans = [call.args[2] for call in tofu.call_args_list if call.args[2][0] == "plan"]
            self.assertEqual(plans[0], plans[1])
            for call in tofu.call_args_list:
                if call.args[2][0] in ("plan", "apply"):
                    self.assertIn("-lock-timeout=60s", call.args[2])

    def test_real_alias_failure_recovers_through_the_lifecycle(self):
        run_tofu = preview.run_tofu
        applies = []

        def call(binary, module, arguments, env, **kwargs):
            if arguments[0] == "apply":
                applies.append(arguments)
                if len(applies) == 1:
                    env = dict(env, PREVIEW_TEST_FAILURE="structured", PREVIEW_TEST_STDERR="",
                               PREVIEW_TEST_STDOUT=json.dumps(diagnostic()))
                return run_tofu(binary, module, arguments, env, **kwargs)
            return "{}" if arguments[0] in ("show", "output") else ""

        with self.lifecycle(call) as (run, tofu, wait):
            self.assertEqual(run(), {})
            self.assertEqual(len(applies), 2)
            wait.assert_called_once()
            self.assertEqual(sum(call.args[2][0] == "plan" for call in tofu.call_args_list), 2)

    def test_retry_rechecks_plan_and_refuses_database_replacement(self):
        unsafe = {"resource_changes": [{"mode": "managed", "type": "neon_branch",
                  "address": "neon_branch.preview", "change": {"actions": ["delete", "create"]}}]}
        replies = ["", "", "{}", preview.FrontendCertificatePending("fixed error"), "", json.dumps(unsafe)]
        with self.lifecycle(replies) as (run, tofu, wait):
            with self.assertRaisesRegex(preview.PreviewError, "Refusing replacement"):
                run()
            self.assertEqual(sum(call.args[2][0] == "apply" for call in tofu.call_args_list), 1)

    def test_retry_is_bounded_and_never_retries_other_errors_or_destroy(self):
        for error, command in ((preview.PreviewError("other failure"), "apply"),
                               (preview.StateRecoveryError("recovery required"), "apply"),
                               (preview.FrontendCertificatePending("pending"), "destroy"),
                               (preview.FrontendCertificatePending("pending"), "apply")):
            with self.subTest(error=type(error).__name__, command=command):
                replies = ["", "", "{}", error, "", "{}", error]
                with self.lifecycle(replies, command) as (run, tofu, wait):
                    with self.assertRaises(type(error)):
                        run()
                    retries = int(type(error) is preview.FrontendCertificatePending and command == "apply")
                    self.assertEqual(wait.call_count, retries)
                    self.assertEqual(sum(call.args[2][0] == "apply" for call in tofu.call_args_list), 1 + retries)

    def test_only_an_isolated_alias_certificate_error_is_retryable(self):
        outputs = [(json.dumps(diagnostic()), True),
                   (json.dumps(diagnostic()) + "\n" + json.dumps(diagnostic(address="other.resource")), False),
                   (json.dumps(diagnostic()) + "\nunknown error", False),
                   (json.dumps(diagnostic()) + '\n{"@level":"error","type":"log"}', False),
                   (json.dumps(diagnostic()) + "\n" + json.dumps(diagnostic(address="other.resource", **{"@level": "info"})), False),
                   (json.dumps(diagnostic()) + "\nFailed to persist state to backend", False)]
        for output, retryable in outputs:
            with self.subTest(output=output), safety.PreviewSafetyCLITest().cli() as (root, env, _):
                env.update(PREVIEW_TEST_FAILURE="structured", PREVIEW_TEST_STDOUT=output, PREVIEW_TEST_STDERR="")
                with self.assertRaises(preview.PreviewError) as error:
                    preview.run_tofu(env["TOFU"], root, ["apply", "-json"], env, recovery_dir=root)
                self.assertEqual(type(error.exception) is preview.FrontendCertificatePending, retryable)
                self.assertNotIn(SECRET, str(error.exception))

    def test_certificate_wait_handles_delay_and_stops_after_thirty_minutes(self):
        with patch.object(preview, "frontend_tls_ready", side_effect=[False, True]) as probe, \
                patch.object(preview.time, "monotonic", side_effect=[0, 0, 5]), \
                patch.object(preview.time, "sleep") as sleep:
            preview.wait_for_frontend_tls("https://pr-123.example.test")
            self.assertEqual(probe.call_count, 2)
            sleep.assert_called_once_with(5)
        with patch.object(preview, "frontend_tls_ready", return_value=False), \
                patch.object(preview.time, "monotonic", side_effect=[0, 0, 1800]), \
                patch.object(preview.time, "sleep"):
            with self.assertRaisesRegex(preview.PreviewError, "certificate is not ready"):
                preview.wait_for_frontend_tls("https://pr-123.example.test")


if __name__ == "__main__":
    unittest.main()
