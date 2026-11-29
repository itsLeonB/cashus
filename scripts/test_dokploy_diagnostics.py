import contextlib
import io
import json
from pathlib import Path
import shlex
import subprocess
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import dokploy_diagnostics as diagnostics


class DokployDiagnosticsTests(unittest.TestCase):
    def setUp(self):
        self.env = {
            "DOKPLOY_HOST": "https://dokploy.example.test/",
            "DOKPLOY_TOKEN": "private-dokploy-token",
            "CF_CLIENT_ID": "private-client-id",
            "CF_CLIENT_SECRET": "private-client-secret",
        }

    def fake_curl(self, status, body, headers="", returncode=0):
        def run(args, **kwargs):
            self.assertEqual(args[:2], ["curl", "--disable"])
            self.assertIn("--globoff", args)
            self.assertNotIn("--location", args)
            self.assertNotIn("--insecure", args)
            self.assertNotIn("--verbose", args)
            self.assertEqual(args[args.index("--request") + 1], "GET")
            self.assertEqual(args[args.index("--proto") + 1], "=https")
            self.assertEqual(kwargs["timeout"], 25)
            config = kwargs["input"]
            for name in ("DOKPLOY_TOKEN", "CF_CLIENT_ID", "CF_CLIENT_SECRET"):
                self.assertNotIn(self.env[name], " ".join(args))
                self.assertIn(self.env[name], config)
            self.assertIn('url = "https://dokploy.example.test/api/project.all"', config)
            self.assertIn("header = \"CF-Access-Client-Id: ", config)
            self.assertIn("header = \"CF-Access-Client-Secret: ", config)
            for line in config.splitlines():
                key, value = line.split(" = ", 1)
                if key in ("output", "dump-header"):
                    path = Path(shlex.split(value)[0])
                    self.assertEqual(path.parent.stat().st_mode & 0o777, 0o700)
                    path.write_text(body if key == "output" else headers)
            return subprocess.CompletedProcess(args, returncode, str(status), "private transport details")
        return run

    def test_success_hides_project_names_env_and_credentials(self):
        body = json.dumps([{
            "projectId": "test-project", "name": "private-project-name",
            "env": "DB_PASSWORD=private-db-password",
        }])
        success, message = diagnostics.check_access(self.env, self.fake_curl(200, body))
        self.assertTrue(success)
        self.assertIn("1 projects", message)
        self.assertNotIn("private-", message)

    def test_denials_and_redirects_hide_body_headers_and_locations(self):
        for status, body, headers, expected in [
            (403, "Cloudflare Access private-secret", "cf-ray: abc123-SIN", "Access denial"),
            (403, "cf-chl-private-secret", "", "challenge"),
            (403, "private-secret", "server: cloudflare", "unconfirmed"),
            (401, '{"error":"private-secret"}', "", "unconfirmed"),
            (302, "private-secret", "Location: https://other.test/private-secret", "same origin: False"),
            (307, "private-secret", "Location: /private-secret", "same origin: True"),
            (500, "private-secret", "", "unconfirmed"),
        ]:
            with self.subTest(status=status, expected=expected):
                success, message = diagnostics.check_access(self.env, self.fake_curl(status, body, headers))
                self.assertFalse(success)
                self.assertIn(expected, message)
                self.assertNotIn("private-secret", message)
                self.assertNotIn("other.test", message)

    def test_html_or_wrong_json_is_not_success(self):
        for body in ("<html>Login private-secret</html>", '{}', '[{"env":"private-secret"}]'):
            with self.subTest(body=body):
                success, message = diagnostics.check_access(self.env, self.fake_curl(200, body))
                self.assertFalse(success)
                self.assertNotIn("private-secret", message)

    def test_empty_project_list_is_valid_metadata(self):
        success, _ = diagnostics.check_access(self.env, self.fake_curl(200, "[]"))
        self.assertTrue(success)

    def test_transport_error_hides_stderr(self):
        success, message = diagnostics.check_access(self.env, self.fake_curl(0, "", returncode=60))
        self.assertFalse(success)
        self.assertIn("exit 60", message)
        self.assertNotIn("private", message)

    def test_cf_headers_are_optional_but_must_be_paired(self):
        env = {key: value for key, value in self.env.items() if not key.startswith("CF_")}
        _, lines = diagnostics.request_config(env)
        self.assertNotIn("CF-Access", "\n".join(lines))
        env["CF_CLIENT_ID"] = "only-one"
        with self.assertRaises(ValueError):
            diagnostics.request_config(env)

    def test_rejects_unsafe_origins_and_missing_credentials(self):
        for host in ("http://example.test", "https://user:pass@example.test", "https://example.test/api",
                     "https://example.test?secret=value", "https://example.test#fragment", ""):
            with self.subTest(host=host), self.assertRaises(ValueError):
                diagnostics.request_config({**self.env, "DOKPLOY_HOST": host})
        with self.assertRaises(ValueError):
            diagnostics.request_config({**self.env, "DOKPLOY_TOKEN": ""})

    def test_rejects_header_and_curl_config_injection(self):
        for value in ('token\nheader = "injected"', "token\rvalue", "token\0value"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                diagnostics.request_config({**self.env, "DOKPLOY_TOKEN": value})
        self.assertEqual(diagnostics.curl_quote('a"b\\c'), '"a\\"b\\\\c"')

    def test_proxy_headers_do_not_override_final_response(self):
        success, message = diagnostics.response_summary(
            403, "HTTP/1.1 200 Connection established\ncf-ray: bad-proxy\n\n"
            "HTTP/2 403\ncf-ray: abc123-SIN\n", "Cloudflare Access", self.env["DOKPLOY_HOST"],
        )
        self.assertFalse(success)
        self.assertIn("abc123-SIN", message)
        self.assertNotIn("bad-proxy", message)

    def test_payload_has_correct_units_safe_commands_and_no_job_mode(self):
        for result, command in (("success", "sleep 15"), ("failure", "false")):
            payload = diagnostics.test_payload("disposable-app", result)
            self.assertEqual(payload["memoryLimit"], "134217728")
            self.assertEqual(payload["cpuLimit"], "250000000")
            self.assertEqual(payload["command"], command)
            self.assertIsNone(payload["modeSwarm"])
            self.assertEqual(payload["replicas"], 1)
            self.assertEqual(payload["restartPolicySwarm"], {"Condition": "none"})
            self.assertNotIn("private", json.dumps(payload))
        for app_id in ("", "app\nname", "app;false"):
            with self.assertRaises(ValueError):
                diagnostics.test_payload(app_id, "success")
        with self.assertRaises(ValueError):
            diagnostics.test_payload("app", "exit17")

    def test_payload_cli_needs_no_credentials_or_network(self):
        output = io.StringIO()
        with patch("sys.argv", ["diagnostics", "payload", "--application-id", "test-app"]), \
                patch.dict("os.environ", {}, clear=True), \
                patch("subprocess.run", side_effect=AssertionError("Network not allowed")), \
                contextlib.redirect_stdout(output):
            self.assertEqual(diagnostics.main(), 0)
        self.assertEqual(json.loads(output.getvalue())["applicationId"], "test-app")

    def test_cli_transport_exceptions_hide_secret_details(self):
        for error in (OSError("private-secret"), subprocess.TimeoutExpired("private-secret", 25)):
            output = io.StringIO()
            with patch("sys.argv", ["diagnostics", "check"]), \
                    patch.object(diagnostics, "check_access", side_effect=error), \
                    contextlib.redirect_stderr(output):
                self.assertEqual(diagnostics.main(), 1)
            self.assertNotIn("private-secret", output.getvalue())


class MigratorDiagnosticsTests(unittest.TestCase):
    def setUp(self):
        self.env = {
            "DOKPLOY_HOST": "https://dokploy.example.test",
            "DOKPLOY_TOKEN": "private-token",
        }
        self.responses = {
            ("application.one", "migrator-app"): {
                "applicationId": "migrator-app", "appName": "migrator-test",
                "restartPolicySwarm": {"Condition": "none"},
                "applicationStatus": "done", "env": "private-db-password", "replicas": 1,
            },
            ("docker.getServiceContainersByAppName", "migrator-test"): [
                {"containerId": "task-new"}, {"containerId": "task-old"},
            ],
            ("docker.getConfig", "service-id"): {
                "ID": "service-id",
                "Spec": {"Name": "migrator-test", "Mode": {"Replicated": {"Replicas": 1}},
                         "TaskTemplate": {"RestartPolicy": {"Condition": "none"},
                                          "ContainerSpec": {"Env": ["private-db-password"]}}},
            },
            ("docker.getConfig", "task-new"): {
                "ServiceID": "service-id", "CreatedAt": "2026-11-28T15:07:00Z",
                "Status": {"State": "complete", "ContainerStatus": {"ExitCode": 0}},
            },
            ("docker.getConfig", "task-old"): {
                "ServiceID": "service-id", "CreatedAt": "2026-11-28T15:00:00Z",
                "Status": {"State": "failed", "Err": "private-db-password",
                           "ContainerStatus": {"ExitCode": 1}},
            },
        }
        # Dokploy can give the image and service the same name. Generic inspect
        # by name returns the image; the task's service ID is unambiguous.
        self.responses[("docker.getConfig", "migrator-test")] = {
            "Id": "image-id", "Config": {"Env": ["private-image-setting"]},
        }
        self.calls = []
        self.http_status = 200

    def fake_curl(self, args, **kwargs):
        self.assertEqual(args[args.index("--request") + 1], "GET")
        self.assertNotIn("--location", args)
        self.assertNotIn("--insecure", args)
        self.assertNotIn("private-token", " ".join(args))
        config = dict(line.split(" = ", 1) for line in kwargs["input"].splitlines()
                      if not line.startswith("header"))
        url = urlsplit(json.loads(config["url"]))
        query = parse_qs(url.query)
        route = url.path.removeprefix("/api/")
        target = query.get("applicationId", query.get("appName", query.get("containerId")))[0]
        self.calls.append((route, target, query))
        body = self.responses[(route, target)]
        Path(json.loads(config["output"])).write_text(json.dumps(body))
        Path(json.loads(config["dump-header"])).write_text("HTTP/2 200\n")
        return subprocess.CompletedProcess(args, 0, str(self.http_status), "private-transport-error")

    def check(self):
        result = diagnostics.check_migrator(self.env, "migrator-app", runner=self.fake_curl)
        self.assertNotIn("private-", result[1])
        return result

    def test_success_uses_actual_exit_and_runtime_policy_not_ui_status(self):
        self.responses[("application.one", "migrator-app")]["applicationStatus"] = "error"
        success, message = self.check()
        self.assertTrue(success, message)
        self.assertIn("exit=0", message)
        self.assertIn("restart=none", message)
        self.assertIn("deployment", message.lower())
        self.assertFalse(any(route == "docker.getConfig" and target == "migrator-test"
                             for route, target, _ in self.calls))

    def test_saved_none_does_not_hide_runtime_restart_any(self):
        service = self.responses[("docker.getConfig", "service-id")]
        service["Spec"]["TaskTemplate"]["RestartPolicy"]["Condition"] = "any"
        success, message = self.check()
        self.assertFalse(success)
        self.assertIn("restart=any", message)

    def test_runtime_none_does_not_hide_unset_saved_policy(self):
        self.responses[("application.one", "migrator-app")]["restartPolicySwarm"] = None
        success, message = self.check()
        self.assertFalse(success)
        self.assertIn("saved restart=unset", message)

    def test_done_deployment_is_not_proof_of_completed_process(self):
        for state, exit_code in (("running", 0), ("failed", 1), ("complete", None)):
            with self.subTest(state=state, exit_code=exit_code):
                task = self.responses[("docker.getConfig", "task-new")]
                task["Status"] = {"State": state, "ContainerStatus": {"ExitCode": exit_code}}
                success, _ = self.check()
                self.assertFalse(success)

    def test_newest_task_wins_even_when_history_is_out_of_order(self):
        self.responses[("docker.getServiceContainersByAppName", "migrator-test")].reverse()
        success, message = self.check()
        self.assertTrue(success, message)

    def test_docker_nanosecond_times_are_ordered_without_losing_precision(self):
        self.responses[("docker.getConfig", "task-new")]["CreatedAt"] = "2026-11-28T15:07:00.123456789Z"
        self.responses[("docker.getConfig", "task-old")]["CreatedAt"] = "2026-11-28T15:07:00.123456788Z"
        self.responses[("docker.getServiceContainersByAppName", "migrator-test")].reverse()
        success, message = self.check()
        self.assertTrue(success, message)

    def test_multiple_replicas_are_not_a_single_run_configuration(self):
        for replicas in (0, 2):
            with self.subTest(replicas=replicas):
                self.responses[("application.one", "migrator-app")]["replicas"] = replicas
                success, _ = self.check()
                self.assertFalse(success)

    def test_stopped_runtime_is_reported_without_hiding_last_exit(self):
        self.responses[("docker.getConfig", "service-id")]["Spec"]["Mode"]["Replicated"]["Replicas"] = 0
        success, message = self.check()
        self.assertTrue(success, message)
        self.assertIn("desired replicas=0", message)
        self.assertIn("task evidence only", message)

    def test_http_errors_and_unknown_policy_values_are_redacted(self):
        for status in (302, 401, 500):
            with self.subTest(status=status):
                self.http_status = status
                success, message = self.check()
                self.assertFalse(success)
                self.assertIn(str(status), message)
        self.http_status = 200
        self.responses[("docker.getConfig", "service-id")]["Spec"]["TaskTemplate"]["RestartPolicy"] = {"Condition": "private-value"}
        success, message = self.check()
        self.assertFalse(success)
        self.assertIn("restart=unknown", message)

    def test_unrelated_service_or_task_is_rejected(self):
        self.responses[("docker.getConfig", "task-new")]["ServiceID"] = "unrelated"
        success, _ = self.check()
        self.assertFalse(success)

    def test_missing_history_does_not_report_success(self):
        self.responses[("docker.getServiceContainersByAppName", "migrator-test")] = []
        success, _ = self.check()
        self.assertFalse(success)

    def test_serialized_docker_inspect_objects_are_supported(self):
        for key, value in list(self.responses.items()):
            if key[0] == "docker.getConfig":
                self.responses[key] = json.dumps([value])
        success, message = self.check()
        self.assertTrue(success, message)

    def test_remote_server_is_used_for_docker_reads(self):
        self.responses[("application.one", "migrator-app")]["serverId"] = "remote-id"
        success, message = self.check()
        self.assertTrue(success, message)
        for route, _, query in self.calls:
            if route.startswith("docker."):
                self.assertEqual(query["serverId"], ["remote-id"])

    def test_unsafe_target_is_rejected_before_network(self):
        for app_id in ("", "app;false", "app\nname"):
            with self.subTest(app_id=app_id), self.assertRaises(ValueError):
                diagnostics.check_migrator(self.env, app_id, runner=self.fake_curl)
        self.assertEqual(self.calls, [])

    def test_cli_uses_read_only_probe_and_hides_sensitive_fields(self):
        for condition, expected_exit in (("none", 0), ("any", 1)):
            with self.subTest(condition=condition):
                self.responses[("docker.getConfig", "service-id")]["Spec"]["TaskTemplate"]["RestartPolicy"]["Condition"] = condition
                output = io.StringIO()
                with patch("sys.argv", ["diagnostics", "migrator", "--application-id", "migrator-app"]), \
                        patch.dict("os.environ", self.env, clear=True), \
                        patch("subprocess.run", side_effect=self.fake_curl), \
                        contextlib.redirect_stdout(output):
                    self.assertEqual(diagnostics.main(), expected_exit)
                self.assertNotIn("private-", output.getvalue())


if __name__ == "__main__":
    unittest.main()
