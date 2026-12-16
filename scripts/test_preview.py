"""Offline checks at the preview CLI and HTTP boundaries."""

from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import re
from pathlib import Path
import ssl
import shutil
import subprocess
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import urllib.error
import urllib.request

import preview
from test_preview_contracts import load_contract

SCRIPT = Path(__file__).with_name("preview.py")


class PreviewCLITest(unittest.TestCase):
    def test_check_rejects_management_credentials_in_runtime(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            path.write_text(json.dumps({"runtime": {"DOKPLOY_TOKEN": "do-not-print-this"}}))
            result = subprocess.run(
                [sys.executable, str(SCRIPT), "check", "--config", str(path)],
                text=True, capture_output=True, timeout=10,
            )
        self.assertEqual(result.returncode, 1)
        self.assertIn("Unsupported runtime key: DOKPLOY_TOKEN", result.stderr)
        self.assertNotIn("do-not-print-this", result.stdout + result.stderr)

    def test_managed_preview_builds_bypass_the_frontend_diff_skip(self):
        command = json.loads((SCRIPT.parent.parent / "frontend/vercel.json").read_text())["ignoreCommand"]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            frontend = root / "frontend"
            frontend.mkdir()
            (frontend / "app.txt").write_text("initial")

            def git(*arguments):
                subprocess.run(["git", "-c", "user.name=Preview Test", "-c", "user.email=preview@example.test",
                                "-c", "commit.gpgsign=false", *arguments], cwd=root, check=True, capture_output=True)

            git("init", "--quiet")
            git("add", ".")
            git("commit", "-qm", "initial fixture")
            (root / "infra.txt").write_text("root-only change")
            git("add", ".")
            git("commit", "-qm", "infrastructure change")
            native_env = dict(os.environ)
            native_env.pop("CASHUS_MANAGED_PREVIEW", None)
            for enabled, expected in ((False, 0), (True, 1)):
                env = dict(native_env, **({"CASHUS_MANAGED_PREVIEW": "true"} if enabled else {}))
                with self.subTest(managed=enabled):
                    result = subprocess.run(["sh", "-c", command], cwd=frontend, env=env, capture_output=True)
                    self.assertEqual(result.returncode, expected)
            (frontend / "app.txt").write_text("frontend change")
            git("add", ".")
            git("commit", "-qm", "frontend change")
            result = subprocess.run(["sh", "-c", command], cwd=frontend, env=native_env, capture_output=True)
            self.assertEqual(result.returncode, 1)

    def test_partial_destroy_retry_keeps_backend_locking_and_hides_provider_output(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "scripts").mkdir()
            (root / "infra/preview").mkdir(parents=True)
            for name in ("preview.py", "dokploy_diagnostics.py"):
                shutil.copyfile(SCRIPT.with_name(name), root / "scripts" / name)
            record = root / "calls.jsonl"
            binary = root / "tofu"
            binary.write_text(f"#!{sys.executable}\n" + '''import json, os, pathlib, sys
args = sys.argv[1:]
if args and args[0].startswith("-chdir="): args.pop(0)
command = args[0]
if command == "version":
 print(json.dumps({"terraform_version": "1.12.12"})); sys.exit(0)
entry = {"command": command, "has_cli_args": "TF_CLI_ARGS" in os.environ,
 "has_discovery_token": "INFISICAL_TOKEN" in os.environ,
 "has_access_secret": "CF_CLIENT_SECRET" in os.environ,
 "has_encryption": "passphrase" in os.environ.get("TF_ENCRYPTION", "")}
if command == "init":
 entry["backend"] = json.loads(pathlib.Path(next(a.split("=",1)[1] for a in args if a.startswith("-backend-config="))).read_text())
with open(os.environ["PREVIEW_TEST_RECORD"], "a") as f: f.write(json.dumps(entry)+"\\n")
if command == "show":
 print(json.dumps({"resource_changes": [
  {"mode":"managed", "type":"neon_branch", "address":"neon_branch.preview", "change":{"actions":["delete"]}},
  {"mode":"managed", "type":"terraform_data", "address":"terraform_data.database_guard", "change":{"actions":["delete"]}}]}))
if command == "apply":
 print("synthetic-provider-secret", file=sys.stderr); sys.exit(1)
''')
            binary.chmod(0o700)
            env = dict(os.environ, TOFU=str(binary), PREVIEW_TEST_RECORD=str(record),
                       DOKPLOY_HOST="https://127.0.0.1:9", DOKPLOY_TOKEN="upstream-key",
                       CF_CLIENT_ID="access-id", CF_CLIENT_SECRET="access-secret",
                       R2_ACCESS_KEY_ID="r2-id", R2_SECRET_ACCESS_KEY="r2-secret",
                       NEON_API_KEY="neon-key", VERCEL_API_TOKEN="vercel-key", CLOUDFLARE_API_TOKEN="cf-key",
                       INFISICAL_TOKEN="discovery-key", TF_CLI_ARGS="-lock=false",
                       CASHUS_PREVIEW_STATE_KEY="test-only-recoverable-key-1234567890")
            config_data = json.loads((SCRIPT.parent.parent / "infra/preview/config.example.json").read_text())
            config_data["settings"]["base_domain"] = "preview.example.test"
            config = root / "config.json"
            config.write_text(json.dumps(config_data))
            for _ in range(2):
                result = subprocess.run([sys.executable, str(root / "scripts/preview.py"), "destroy", "--pr", "123", "--confirm-pr", "123", "--config", str(config)],
                                        env=env, text=True, capture_output=True, timeout=15)
                self.assertEqual(result.returncode, 1)
                self.assertIn("remote state retained", result.stderr)
                self.assertNotIn("synthetic-provider-secret", result.stdout + result.stderr)
            calls = [json.loads(line) for line in record.read_text().splitlines()]
            backends = [call["backend"] for call in calls if call["command"] == "init"]
            self.assertEqual(len(backends), 2)
            self.assertTrue(all(b["use_lockfile"] for b in backends))
            self.assertTrue(all(b["key"] == "previews/pr-123/terraform.tfstate" for b in backends))
            self.assertTrue(all(call["has_encryption"] for call in calls))
            self.assertFalse(any(call["has_cli_args"] or call["has_discovery_token"] or call["has_access_secret"] for call in calls))
            self.assertTrue((root / ".preview/pr-123").is_dir())


class PreviewDiagnosticTest(unittest.TestCase):
    def test_frontend_diagnostic_projects_only_public_status_without_state_or_mutations(self):
        config = {"settings": {"base_domain": "example.test", "vercel_project_id": "fixture-project",
                               "vercel_team_id": "fixture-team"}}
        replies = [
            {"verified": True, "gitBranch": preview.ROUTING_BRANCH, "private": "synthetic-secret"},
            {"configuredBy": "CNAME", "misconfigured": False, "acceptedChallenges": ["http-01"]},
            {"alias": "pr-100.example.test", "projectId": "fixture-project", "deploymentId": "fixture-deployment"},
            {"certs": [{"cns": ["pr-100.example.test"], "expiresAt": 9999999999999,
                        "key": "synthetic-private-key"}], "pagination": {"next": None}},
        ]
        with patch.object(preview, "secret_env", return_value="synthetic-token"), \
                patch.object(preview, "json_api", side_effect=replies) as api, \
                patch.object(preview, "frontend_tls_ready", return_value=False), \
                patch.object(preview, "run_tofu") as tofu:
            result = preview.frontend_diagnostic(config, 100)
        self.assertEqual(result, {"host": "pr-100.example.test",
            "lookup_status": {"project_domain": "ok", "dns": "ok", "alias": "ok", "certificates": "ok"},
            "domain_verified": True,
            "routing_branch_matches": True, "dns_configured_by": "CNAME", "dns_misconfigured": False,
            "http01_supported": True, "alias_matches_project": True, "alias_has_deployment": True,
            "matching_valid_certificate_in_page": True, "more_certificate_pages": False, "tls_ready": False})
        self.assertEqual(api.call_count, 4)
        self.assertTrue(all(len(call.args) == 2 for call in api.call_args_list))
        self.assertNotIn("synthetic-", json.dumps(result))
        tofu.assert_not_called()

    def test_frontend_diagnostic_does_not_claim_unknown_metadata_is_valid(self):
        config = {"settings": {"vercel_project_id": "fixture-project", "vercel_team_id": "fixture-team"}}
        with patch.object(preview, "secret_env", return_value="synthetic-token"), \
                patch.object(preview, "json_api", side_effect=preview.PreviewError("synthetic-private-error")), \
                patch.object(preview, "frontend_tls_ready", return_value=False):
            result = preview.frontend_diagnostic(config, 100)
        self.assertIsNone(result["domain_verified"])
        self.assertIsNone(result["alias_has_deployment"])
        self.assertIsNone(result["matching_valid_certificate_in_page"])
        self.assertEqual(set(result["lookup_status"].values()), {"unavailable"})
        self.assertNotIn("synthetic-", json.dumps(result))

    def test_frontend_diagnostic_reports_only_checked_http_codes(self):
        config = {"settings": {"vercel_project_id": "fixture-project", "vercel_team_id": "fixture-team"}}
        errors = [preview.PreviewError("API request failed (HTTP 403); response body withheld.") for _ in range(4)]
        with patch.object(preview, "secret_env", return_value="synthetic-token"), \
                patch.object(preview, "json_api", side_effect=errors), \
                patch.object(preview, "frontend_tls_ready", return_value=False):
            result = preview.frontend_diagnostic(config, 100)
        self.assertEqual(set(result["lookup_status"].values()), {"http_403"})

    def test_diagnostic_dispatch_cannot_select_mutating_jobs(self):
        workflow = (SCRIPT.parent.parent / ".github/workflows/preview.yml").read_text()
        jobs = dict(re.findall(r"(?ms)^  ([a-z-]+):\n(.*?)(?=^  [a-z-]+:|\Z)", workflow.split("\njobs:\n", 1)[1]))
        diagnostic = jobs["diagnostics"]
        self.assertIn("ref: refs/heads/main", diagnostic)
        self.assertIn("scripts/python.sh scripts/preview.py check --config infra/preview/config.local.json", diagnostic)
        self.assertNotIn("preview_pr.py", diagnostic)
        self.assertIn('args+=(--pr "$PR_NUMBER")', diagnostic)
        self.assertIn('PR_NUMBER: ${{ inputs.pr }}', diagnostic)
        self.assertNotIn(": write", diagnostic)
        for event, ref, enabled, pr, selected in (
            ("workflow_dispatch", "refs/heads/main", True, "", {"diagnostics"}),
            ("workflow_dispatch", "refs/heads/main", True, "100", {"diagnostics"}),
            ("workflow_dispatch", "refs/heads/feature", True, "100", set()),
            ("workflow_dispatch", "refs/heads/main", False, "", {"discover"}),
            ("workflow_dispatch", "refs/heads/main", False, "100", {"validate-pr", "reconcile"}),
            ("pull_request_target", "refs/heads/main", False, "", {"validate-pr", "reconcile"}),
            ("schedule", "refs/heads/main", False, "", {"discover"}),
        ):
            with self.subTest(event=event, ref=ref, enabled=enabled, pr=pr):
                context = {"github": SimpleNamespace(repository="itsLeonB/cashus", event_name=event, ref=ref),
                           "inputs": SimpleNamespace(diagnostics_only=enabled, pr=pr)}
                actual = set()
                for name, body in jobs.items():
                    condition = re.search(r"(?ms)^    if: >-\n(.*?)^    runs-on:", body)[1]
                    condition = condition.replace("&&", " and ").replace("||", " or ").replace("!inputs", "not inputs")
                    if eval(" ".join(condition.split()), {"__builtins__": {}}, context):
                        actual.add(name)
                self.assertEqual(actual, selected)


class DokployVersionTest(unittest.TestCase):
    def test_check_accepts_reviewed_version_and_rejects_other_versions_before_discovery(self):
        config = {"settings": {"base_domain": "preview.example.test"}}
        args = SimpleNamespace(command="check", redeploy=False)
        for version in ("v0.31.9", "v0.31.4", "v0.31.10", None):
            with self.subTest(version=version), \
                    patch.object(preview, "dokploy_call", return_value=version), \
                    patch.object(preview, "production_defaults", return_value={"AUTH_SECRET_KEY": "synthetic-secret"}) as defaults, \
                    patch.object(preview, "discover_keys", return_value=[]), \
                    patch.object(preview, "preview_inputs", return_value={}), \
                    patch.object(preview, "validate_public_values"), \
                    patch.object(preview, "cloud_preflight") as preflight, \
                    patch.object(preview, "run_tofu") as tofu, patch("builtins.print") as output:
                if version == "v0.31.9":
                    preview.lifecycle(args, config, "proxy", "key")
                    defaults.assert_called_once()
                    preflight.assert_called_once_with(config)
                    self.assertEqual([call.args[0] for call in output.call_args_list[:-1]], [
                        "Checking Dokploy version.", "Checking production default boundaries.",
                        "Checking Infisical scope and name-only discovery.", "Checking public preview inputs.",
                        "Checking permanent cloud inputs and public access."])
                    self.assertNotIn("synthetic-secret", str(output.call_args_list))
                    tofu.assert_not_called()
                else:
                    with self.assertRaisesRegex(preview.PreviewError, "reviewed .* pin"):
                        preview.lifecycle(args, config, "proxy", "key")
                    defaults.assert_not_called()
                    preflight.assert_not_called()


class InputBoundaryTest(unittest.TestCase):
    def test_production_secrets_never_cross_the_input_boundary(self):
        config = {"runtime": {"MAIL_SENDER_NAME": "Cashus Preview"}, "frontend": {}}
        defaults = {"APP_TIMEOUT": "10s", "DB_PASSWORD": "production-password", "AUTH_SECRET_KEY": "production-signing-key"}
        keys = sorted(preview.REQUIRED_SECRETS | {"APP_TIMEOUT", "EXTRA_PREVIEW_KEY"})
        inputs = preview.preview_inputs(config, defaults, keys)
        self.assertEqual(inputs["runtime_defaults"], {"APP_TIMEOUT": "10s", "MAIL_SENDER_NAME": "Cashus Preview"})
        self.assertEqual(inputs["preview_keys"], keys)
        text = json.dumps(inputs)
        self.assertNotIn("production-password", text)
        self.assertNotIn("production-signing-key", text)

    def test_preview_setup_needs_no_vapid_values_and_ignores_old_placeholders(self):
        runtime = {key: "fixture" for key in """APP_BUCKET_NAME_EXPENSE_BILL APP_BUCKET_NAME_TRANSFER_METHODS
MAIL_SENDER_MAIL MAIL_SENDER_NAME OAUTH_GOOGLE_CLIENT_ID LANGFUSE_PUBLIC_KEY LANGFUSE_BASE_URL LLM_BASE_URL LLM_MODEL""".split()}
        keys = sorted(preview.REQUIRED_SECRETS - {"PUSH_VAPID_PRIVATE_KEY"})
        for old in ({}, {"PUSH_VAPID_PUBLIC_KEY": "REPLACE_OLD_KEY", "PUSH_VAPID_SUBJECT": "REPLACE_OLD_CONTACT"}):
            with self.subTest(legacy_values=bool(old)):
                config = {"runtime": runtime | old, "frontend": {"VITE_VAPID_PUBLIC_KEY": "REPLACE_OLD_KEY"}}
                inputs = preview.preview_inputs(config, {}, keys)
                preview.validate_public_values(inputs)
                self.assertNotIn("PUSH_VAPID_PRIVATE_KEY", inputs["preview_keys"])

    def test_missing_duplicate_and_management_keys_fail_closed(self):
        cases = [[], sorted(preview.REQUIRED_SECRETS) + ["DB_PASSWORD"],
                 sorted(preview.REQUIRED_SECRETS | {"DOKPLOY_TOKEN"}),
                 sorted(preview.REQUIRED_SECRETS | {"AWS_SECRET_ACCESS_KEY"})]
        for keys in cases:
            with self.subTest(keys=keys), self.assertRaises(preview.PreviewError):
                preview.preview_inputs({}, {}, keys)

    def test_public_midtrans_client_settings_are_allowed_but_server_keys_are_not(self):
        config = json.loads((SCRIPT.parent.parent / "infra/preview/config.example.json").read_text())
        config["frontend"] = {"VITE_MIDTRANS_CLIENT_KEY": "fixture-client-key",
                              "VITE_MIDTRANS_SNAP_JS_SRC": "https://payments.example.test/snap.js"}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            path.write_text(json.dumps(config))
            self.assertEqual(preview.load_config(path)["frontend"], config["frontend"])
            for name in ("PAYMENT_SERVER_KEY", "VITE_MIDTRANS_SERVER_KEY"):
                config["frontend"][name] = "must-not-print"
                path.write_text(json.dumps(config))
                with self.subTest(key=name), self.assertRaisesRegex(preview.PreviewError, "Unsupported frontend key"):
                    preview.load_config(path)
                del config["frontend"][name]

    def test_example_contains_no_real_deployment_values(self):
        config = preview.load_config(SCRIPT.parent.parent / "infra/preview/config.example.json")
        for key, value in config["settings"].items():
            self.assertTrue("REPLACE" in value, f"Example must use a placeholder for {key}.")
        for key in ("production_environment_id", "production_application_id", "r2_account_id", "state_bucket"):
            self.assertTrue("REPLACE" in config[key], f"Example must use a placeholder for {key}.")
        for key in ("project_id", "environment", "path"):
            self.assertTrue("REPLACE" in config["infisical"][key], f"Example must use an Infisical {key} placeholder.")
        self.assertEqual(config["infisical"]["site_url"], "https://infisical.example.test")


class RoutingBranchTest(unittest.TestCase):
    def test_permanent_routing_branch_must_disable_git_deployments(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            binary = root / "git"
            record = root / "calls.jsonl"
            binary.write_text(f"#!{sys.executable}\n" + '''import json, os, sys
with open(os.environ["PREVIEW_TEST_GIT_RECORD"], "a") as f: f.write(json.dumps(sys.argv[1:])+"\\n")
if os.environ.get("PREVIEW_TEST_GIT_FAIL"): sys.exit(1)
if sys.argv[1] == "fetch": sys.exit(0)
if sys.argv[1] == "show":
 print(json.dumps({"git": {"deploymentEnabled": os.environ["PREVIEW_TEST_DEPLOY_ENABLED"] == "true"}})); sys.exit(0)
sys.exit(2)
''')
            binary.chmod(0o700)
            env = {"PATH": str(root) + os.pathsep + os.environ["PATH"],
                   "PREVIEW_TEST_GIT_RECORD": str(record), "PREVIEW_TEST_DEPLOY_ENABLED": "false"}
            with patch.dict(os.environ, env):
                preview.check_routing_branch()
                with patch.dict(os.environ, {"PREVIEW_TEST_DEPLOY_ENABLED": "true"}):
                    with self.assertRaisesRegex(preview.PreviewError, "disable Git deployments"):
                        preview.check_routing_branch()
                with patch.dict(os.environ, {"PREVIEW_TEST_GIT_FAIL": "1"}):
                    with self.assertRaises(preview.PreviewError):
                        preview.check_routing_branch()
            calls = [json.loads(line) for line in record.read_text().splitlines()]
            self.assertTrue(all(call[0] in ("fetch", "show") for call in calls))
            self.assertTrue(all("cashus-preview-alias/routing" in " ".join(call) for call in calls))


class PlanBoundaryTest(unittest.TestCase):
    def test_frontend_tls_gate_runs_after_deployment_alias(self):
        module = (SCRIPT.parent.parent / "infra/preview/main.tf").read_text()
        gate = re.search(r'(?ms)^resource "terraform_data" "frontend_tls_ready" \{\n(.*?)^\}', module)[1]
        alias = re.search(r'(?ms)^resource "vercel_alias" "preview" \{\n(.*?)^\}', module)[1]
        self.assertIn("triggers_replace = [vercel_alias.preview.id]", gate)
        self.assertNotIn("frontend_tls_ready", alias)
        self.assertIn('command     = "internal-frontend-tls-ready"', gate)
        self.assertIn('url = "https://${local.frontend_host}"', gate)

    def test_project_domains_require_the_non_deploying_routing_branch(self):
        resource = {"mode": "managed", "type": "vercel_project_domain",
                    "address": "vercel_project_domain.preview",
                    "change": {"actions": ["create"], "after": {"git_branch": "feature/test"}}}
        with self.assertRaises(preview.PreviewError):
            preview.check_plan({"resource_changes": [resource]})
        resource["change"]["after"]["git_branch"] = "cashus-preview-alias/routing"
        self.assertEqual(preview.check_plan({"resource_changes": [resource]})[0]["actions"], ["create"])
        resource["change"]["actions"] = ["delete"]
        self.assertEqual(preview.check_plan({"resource_changes": [resource]}, destroying=True)[0]["actions"], ["delete"])

    def test_update_refuses_database_replacement(self):
        plan = {"resource_changes": [{"mode": "managed", "type": "neon_branch", "address": "neon_branch.preview", "change": {"actions": ["delete", "create"]}}]}
        with self.assertRaisesRegex(preview.PreviewError, "Refusing replacement"):
            preview.check_plan(plan)
        self.assertEqual(preview.check_plan(plan, destroying=True)[0]["actions"], ["delete", "create"])

    def test_retry_marker_replacement_does_not_allow_app_or_storage_replacement(self):
        for address, kind, allowed in [("terraform_data.backend_retry[0]", "terraform_data", True),
                                       ('dokploy_application.workload["api"]', "dokploy_application", False),
                                       ("terraform_data.nats_volume", "terraform_data", False),
                                       ("terraform_data.frontend_tls_ready", "terraform_data", True)]:
            plan = {"resource_changes": [{"mode": "managed", "type": kind, "address": address, "change": {"actions": ["delete", "create"]}}]}
            with self.subTest(address=address):
                if allowed:
                    self.assertEqual(len(preview.check_plan(plan)), 1)
                else:
                    with self.assertRaises(preview.PreviewError):
                        preview.check_plan(plan)

    def test_frontend_replacement_is_allowed(self):
        plan = {"resource_changes": [{"mode": "managed", "type": "vercel_deployment", "address": "vercel_deployment.preview", "change": {"actions": ["create", "delete"]}}]}
        self.assertEqual(len(preview.check_plan(plan)), 1)

    def test_permanent_resources_and_data_sources_are_forbidden(self):
        for mode, kind in [("managed", "dokploy_project"), ("data", "dokploy_application")]:
            with self.subTest(mode=mode), self.assertRaises(preview.PreviewError):
                preview.check_plan({"resource_changes": [{"mode": mode, "type": kind, "address": "forbidden", "change": {"actions": ["read"]}}]})


class ProxyTest(unittest.TestCase):
    def test_proxy_requires_its_own_key_before_any_upstream_request(self):
        credentials = {"DOKPLOY_TOKEN": "upstream-secret"}
        with preview.dokploy_proxy("https://127.0.0.1:9", credentials) as (endpoint, key):
            self.assertNotEqual(key, credentials["DOKPLOY_TOKEN"])
            request = urllib.request.Request(endpoint + "/api/project.all", headers={"x-api-key": "wrong"})
            with self.assertRaises(urllib.error.HTTPError) as caught:
                urllib.request.urlopen(request, timeout=2)
            self.assertEqual(caught.exception.code, 403)


class HTTPSBoundaryTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.TemporaryDirectory()
        cls.cert = Path(cls.directory.name) / "cert.pem"
        key = Path(cls.directory.name) / "key.pem"
        subprocess.run(["/usr/bin/openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                        "-keyout", str(key), "-out", str(cls.cert), "-subj", "/CN=127.0.0.1",
                        "-addext", "subjectAltName=IP:127.0.0.1"], check=True, capture_output=True)
        cls.tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        cls.tls.load_cert_chain(cls.cert, key)

    @classmethod
    def tearDownClass(cls):
        cls.directory.cleanup()

    @contextmanager
    def upstream(self, replies):
        requests = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                headers = dict(self.headers)
                if hasattr(self, "requested_id"):
                    headers["Test-Application-Id"] = self.requested_id
                    headers["Test-Deployment-Title"] = self.requested_title
                requests.append((self.path, headers))
                route = self.path.split("?", 1)[0]
                status, payload = replies[self.path] if self.path in replies else replies[route]
                if callable(payload):
                    payload = payload()
                self.send_response(status)
                if status == 302:
                    self.send_header("Location", "https://must-not-follow.example.test/")
                self.end_headers()
                self.wfile.write(payload if isinstance(payload, bytes) else json.dumps(payload).encode())

            def do_POST(self):
                body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
                payload = json.loads(body)
                self.requested_id = payload.get("applicationId", "")
                self.requested_title = payload.get("title", "")
                self.do_GET()

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server.socket = self.tls.wrap_socket(server.socket, server_side=True)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with patch.dict(os.environ, {"SSL_CERT_FILE": str(self.cert), "CURL_CA_BUNDLE": str(self.cert)}):
                yield f"https://127.0.0.1:{server.server_port}", requests
        finally:
            server.shutdown()
            server.server_close()
            thread.join()

    def test_frontend_tls_probe_validates_the_certificate_without_http_requests(self):
        with self.upstream({}) as (origin, requests):
            self.assertTrue(preview.frontend_tls_ready(origin))
            self.assertFalse(preview.frontend_tls_ready(origin.replace("127.0.0.1", "localhost")))
            env = dict(os.environ, PREVIEW_FRONTEND_URL=origin)
            env.pop("DOKPLOY_ENDPOINT", None)
            env.pop("DOKPLOY_API_KEY", None)
            result = subprocess.run([sys.executable, str(SCRIPT), "internal-frontend-tls-ready"],
                                    env=env, text=True, capture_output=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr)
            for invalid in (origin.replace("https:", "http:"), "https://127.0.0.1:0", "https://user:synthetic@127.0.0.1"):
                with self.subTest(url=invalid), self.assertRaises(preview.PreviewError):
                    preview.frontend_tls_ready(invalid)
        self.assertEqual(requests, [])

    def test_verified_vercel_domain_and_alias_failure_do_not_prove_tls_readiness(self):
        data = load_contract("vercel-v5.9.1")["data"]
        domain = "/v9/projects/fixture-project/domains/fixture.example.test"
        alias = "/v2/deployments/fixture-deployment/aliases"
        failure = data["alias_failure"]
        replies = {domain: (200, data["domain"]), alias: (failure["status"], failure["body"])}
        with self.upstream(replies) as (origin, requests):
            self.assertTrue(preview.json_api(origin + domain, {})["verified"])
            with self.assertRaisesRegex(preview.PreviewError, "HTTP 400"):
                preview.json_api(origin + alias, {}, {"alias": "fixture.example.test"})
            # Synthetic trust failure models TLS not ready; it is not Vercel issuance replay.
            with patch.dict(os.environ, {"SSL_CERT_FILE": "/dev/null", "SSL_CERT_DIR": self.directory.name}):
                self.assertFalse(preview.frontend_tls_ready(origin))
            self.assertTrue(preview.frontend_tls_ready(origin))
        self.assertEqual([path for path, _ in requests], [domain, alias])
        self.assertEqual(failure["body"]["error"]["code"], "cert_missing")

    def test_proxy_adds_access_headers_but_not_the_loopback_key(self):
        with self.upstream({"/api/project.all": (200, [])}) as (origin, requests):
            credentials = {"DOKPLOY_TOKEN": "upstream-key", "CF_CLIENT_ID": "access-id", "CF_CLIENT_SECRET": "access-secret"}
            with preview.dokploy_proxy(origin, credentials) as (endpoint, key):
                self.assertEqual(preview.dokploy_call(endpoint, key, "project.all"), [])
        headers = {k.lower(): v for k, v in requests[0][1].items()}
        self.assertEqual(headers["x-api-key"], "upstream-key")
        self.assertEqual(headers["cf-access-client-id"], "access-id")
        self.assertEqual(headers["cf-access-client-secret"], "access-secret")
        self.assertNotIn(key, json.dumps(requests))

    def test_proxy_blocks_redirects_and_does_not_forward_error_details(self):
        for status in (302, 500):
            with self.subTest(status=status), self.upstream({"/api/project.all": (status, {"secret": "must-not-print"})}) as (origin, requests):
                with preview.dokploy_proxy(origin, {"DOKPLOY_TOKEN": "key"}) as (endpoint, key):
                    with self.assertRaises(preview.PreviewError) as caught:
                        preview.dokploy_call(endpoint, key, "project.all")
                    self.assertNotIn("must-not-print", str(caught.exception))
                self.assertEqual(len(requests), 1)

    def test_proxy_preserves_only_confirmed_not_found_without_private_details(self):
        for status, code, expected in ((404, "NOT_FOUND", 404), (404, "OTHER", 502), (500, "NOT_FOUND", 502)):
            with self.subTest(status=status, code=code), self.upstream({
                "/api/application.one": (status, {"code": code, "message": "private-error-detail"})
            }) as (origin, _), preview.dokploy_proxy(origin, {"DOKPLOY_TOKEN": "key"}) as (endpoint, key):
                request = urllib.request.Request(endpoint + "/api/application.one", headers={"x-api-key": key})
                with self.assertRaises(urllib.error.HTTPError) as caught:
                    urllib.request.urlopen(request, timeout=3)
                self.assertEqual(caught.exception.code, expected)
                body = caught.exception.read().decode()
                self.assertNotIn("private-error-detail", body)
                if expected == 404:
                    self.assertEqual(json.loads(body)["code"], "NOT_FOUND")

    def test_same_revision_redeploy_requests_all_owned_backends_together(self):
        barrier = threading.Barrier(3)

        def acknowledge():
            barrier.wait(timeout=5)
            return None

        apps = {role: "id-" + role for role in ("api", "worker", "migrator")}
        replies = {"/api/application.deploy": (200, acknowledge)}
        for role, app_id in apps.items():
            replies["/api/application.one?applicationId=" + app_id] = (200, {
                "applicationId": app_id, "environmentId": "owned-env", "name": role,
                "branch": "feature/test", "applicationStatus": "error" if role == "api" else "done"})
        with self.upstream(replies) as (origin, requests), preview.dokploy_proxy(origin, {"DOKPLOY_TOKEN": "key"}) as (endpoint, key):
            preview.redeploy_apps(apps, "owned-env", "feature/test", endpoint, key)
        submitted = [headers["Test-Application-Id"] for path, headers in requests if path == "/api/application.deploy"]
        self.assertCountEqual(submitted, apps.values())

    def test_redeploy_checks_every_owner_before_submitting_any_request(self):
        apps = {role: "id-" + role for role in ("api", "worker", "migrator")}
        replies = {}
        for role, app_id in apps.items():
            replies["/api/application.one?applicationId=" + app_id] = (200, {
                "applicationId": app_id, "environmentId": "foreign-env" if role == "worker" else "owned-env",
                "name": role, "branch": "feature/test"})
        with self.upstream(replies) as (origin, requests), preview.dokploy_proxy(origin, {"DOKPLOY_TOKEN": "key"}) as (endpoint, key):
            with self.assertRaisesRegex(preview.PreviewError, "does not match"):
                preview.redeploy_apps(apps, "owned-env", "feature/test", endpoint, key)
        self.assertFalse(any(path == "/api/application.deploy" for path, _ in requests))

    def nats_replies(self):
        data = load_contract("dokploy-v0.31.9")["data"]
        app = data["application"]
        replies = {
            "/api/application.deploy": (200, data["deploy_result"]),
            "/api/application.one": (200, app),
            "/api/docker.getServiceContainersByAppName": (200, data["service_tasks"]),
        }
        for target, identity in (("task", "ID"), ("service", "ID"), ("container", "Id")):
            body = data[target]
            replies["/api/docker.getConfig?containerId=" + body[identity]] = (200, body)
        return app, replies

    def test_nats_start_checks_the_submitted_deployment_not_a_previous_healthy_task(self):
        app, replies = self.nats_replies()
        deployment = load_contract("dokploy-v0.31.9")["data"]["deployment"]
        previous = dict(deployment, deploymentId="fixture-previous-deployment", title="fixture-previous-operation")
        polls = []

        def deployments():
            title = next(headers["Test-Deployment-Title"] for path, headers in requests if path == "/api/application.deploy")
            polls.append(title)
            # Synthetic history: stale done, current running, current done; old task stays healthy.
            if len(polls) == 1:
                return [previous]
            return [previous, dict(deployment, title=title, status="running" if len(polls) == 2 else "done")]

        replies["/api/deployment.all"] = (200, deployments)
        with self.upstream(replies) as (origin, requests), preview.dokploy_proxy(origin, {"DOKPLOY_TOKEN": "key"}) as (endpoint, key):
            env = dict(os.environ, DOKPLOY_ENDPOINT=endpoint, DOKPLOY_API_KEY=key, PREVIEW_APPLICATION_ID=app["applicationId"])
            result = subprocess.run([sys.executable, str(SCRIPT), "internal-nats-start"], env=env, text=True, capture_output=True, timeout=20)
            self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(polls), 3)
        self.assertRegex(polls[0], r"^cashus-preview-nats-[0-9a-f]{32}$")
        self.assertEqual(len(set(polls)), 1)
        submitted = [headers["Test-Application-Id"] for path, headers in requests if path == "/api/application.deploy"]
        self.assertEqual(submitted, [app["applicationId"]])
        paths = [path.split("?", 1)[0] for path, _ in requests]
        self.assertGreater(paths.index("/api/docker.getServiceContainersByAppName"),
                           [i for i, path in enumerate(paths) if path == "/api/deployment.all"][2])

    def test_new_nats_deployment_error_is_fatal_even_with_an_old_healthy_task(self):
        app, replies = self.nats_replies()
        deployment = load_contract("dokploy-v0.31.9")["data"]["deployment"]

        def deployments():
            title = next(headers["Test-Deployment-Title"] for path, headers in requests if path == "/api/application.deploy")
            return [dict(deployment, title=title, status="error")]

        replies["/api/deployment.all"] = (200, deployments)
        with self.upstream(replies) as (origin, requests), preview.dokploy_proxy(origin, {"DOKPLOY_TOKEN": "key"}) as (endpoint, key):
            env = dict(os.environ, DOKPLOY_ENDPOINT=endpoint, DOKPLOY_API_KEY=key, PREVIEW_APPLICATION_ID=app["applicationId"])
            result = subprocess.run([sys.executable, str(SCRIPT), "internal-nats-start"], env=env, text=True, capture_output=True, timeout=10)
            self.assertEqual(result.returncode, 1)
            self.assertIn("NATS deployment failed", result.stderr)
        self.assertFalse(any(path.startswith("/api/docker.") for path, _ in requests))

    def test_nats_refreshes_after_empty_or_not_found_task_or_container_results(self):
        # Synthetic transport variants; undefined has no JSON representation.
        responses = [(404, {"code": "NOT_FOUND", "message": "private-inspect-detail"}),
                     (200, b""), (200, None), (200, {}), (200, []), (200, "")]
        for missing in ("task", "container"):
            for response in responses:
                with self.subTest(missing=missing, response=response):
                    app, replies = self.nats_replies()
                    path = "/api/docker.getConfig?containerId=fixture-" + missing
                    replies[path] = response
                    replacement = load_contract("dokploy-v0.31.9")["data"]
                    task, container = replacement["task"], replacement["container"]
                    task["ID"] = "fixture-replacement-task"
                    container["Id"] = "fixture-replacement-container"
                    task["Status"]["ContainerStatus"]["ContainerID"] = container["Id"]
                    with self.upstream(replies) as (origin, requests), preview.dokploy_proxy(origin, {"DOKPLOY_TOKEN": "key"}) as (endpoint, key):
                        self.assertFalse(preview.nats_runtime_healthy(app, endpoint, key))
                        replies["/api/docker.getServiceContainersByAppName"] = (200, [{"containerId": task["ID"]}])
                        replies["/api/docker.getConfig?containerId=" + task["ID"]] = (200, task)
                        replies["/api/docker.getConfig?containerId=" + container["Id"]] = (200, container)
                        self.assertTrue(preview.nats_runtime_healthy(app, endpoint, key))
                    paths = [p.split("?", 1)[0] for p, _ in requests]
                    self.assertEqual(paths.count("/api/docker.getServiceContainersByAppName"), 2)
                    self.assertEqual(sum(p == path for p, _ in requests), 1)
                    self.assertIn("/api/docker.getConfig?containerId=" + container["Id"], [p for p, _ in requests])

    def test_nats_waits_for_a_running_task_and_healthy_container(self):
        for scenario in ("no-tasks", "task-starting", "container-stopped", "health-starting", "no-health"):
            with self.subTest(scenario=scenario):
                app, replies = self.nats_replies()
                task = replies["/api/docker.getConfig?containerId=fixture-task"][1]
                container = replies["/api/docker.getConfig?containerId=fixture-container"][1]
                if scenario == "no-tasks":
                    replies["/api/docker.getServiceContainersByAppName"] = (200, [])
                elif scenario == "task-starting":
                    task["Status"]["State"] = "starting"
                elif scenario == "container-stopped":
                    container["State"]["Running"] = False
                elif scenario == "health-starting":
                    container["State"]["Health"]["Status"] = "starting"
                else:
                    del container["State"]["Health"]
                with self.upstream(replies) as (origin, _), preview.dokploy_proxy(origin, {"DOKPLOY_TOKEN": "key"}) as (endpoint, key):
                    self.assertFalse(preview.nats_runtime_healthy(app, endpoint, key))

    def test_nats_inspection_errors_and_identity_mismatches_stay_fatal(self):
        data = load_contract("dokploy-v0.31.9")["data"]
        cases = [("task", 500, {"code": "INTERNAL_SERVER_ERROR"}),
                 ("task", 200, "malformed"), ("task", 200, False), ("task", 200, 0),
                 ("task", 200, data["task"] | {"ID": "fixture-foreign-task"}),
                 ("service", 200, None), ("service", 200, {}),
                 ("service", 404, {"code": "NOT_FOUND"}),
                 ("service", 200, data["service"] | {"ID": "fixture-foreign-service"}),
                 ("service", 200, data["service"] | {"Spec": {"Name": "fixture-foreign-nats"}}),
                 ("container", 200, data["container"] | {"Id": "fixture-foreign-container"})]
        for target, status, body in cases:
            with self.subTest(target=target, status=status, body=body):
                app, replies = self.nats_replies()
                replies["/api/docker.getConfig?containerId=fixture-" + target] = (status, body)
                with self.upstream(replies) as (origin, _), preview.dokploy_proxy(origin, {"DOKPLOY_TOKEN": "key"}) as (endpoint, key):
                    with self.assertRaises((preview.PreviewError, preview.ProbeError)):
                        preview.nats_runtime_healthy(app, endpoint, key)

    def test_discovery_requests_names_only_and_returns_every_preview_key(self):
        replies = {}
        with self.upstream(replies) as (origin, requests):
            scope = {"site_url": origin, "project_id": "preview-project", "environment": "staging", "path": "/"}
            config = {"settings": {"secret_provider": "cashus-preview", "dokploy_project_id": "cashus"}, "infisical": scope}
            replies["/api/vaultProvider.all"] = (200, [{"name": "cashus-preview", "providerType": "infisical",
                "config": {"siteUrl": origin, "projectId": "preview-project", "environmentSlug": "staging", "secretPath": "/"},
                "assignments": [{"projectId": "cashus", "environmentId": None}]}])
            names = sorted(preview.REQUIRED_SECRETS | {"EXTRA_PREVIEW_KEY"})
            replies["/api/v4/secrets"] = (200, {"secrets": [{"secretKey": name, "secretValueHidden": True} for name in names]})
            with patch.dict(os.environ, {"INFISICAL_TOKEN": "discovery-key"}), preview.dokploy_proxy(origin, {"DOKPLOY_TOKEN": "key"}) as (endpoint, key):
                self.assertEqual(preview.discover_keys(config, endpoint, key), names)
        query = urllib.parse.parse_qs(requests[-1][0].split("?", 1)[1])
        self.assertEqual(query["viewSecretValue"], ["false"])
        self.assertEqual(query["includeImports"], ["false"])
        self.assertEqual(query["recursive"], ["false"])
        self.assertEqual(query["environment"], ["staging"])

    def test_production_cookie_scope_uses_dotenv_comments_and_quotes(self):
        cases = [("AUTH_COOKIE_DOMAIN=cashus.online # narrower.invalid", False),
                 ("\ufeffAUTH_COOKIE_DOMAIN=cashus.online", False),
                 ("\ufeffAUTH_COOKIE_DOMAIN=api.cashus.online # narrow", True),
                 ("AUTH_COOKIE_DOMAIN=api.cashus.online\n\x1cPRIVATE='\nAUTH_COOKIE_DOMAIN=cashus.online\n'", False),
                 ("# comment\u2028AUTH_COOKIE_DOMAIN=cashus.online", False),
                 ("AUTH_COOKIE_DOMAIN=.cashus.online#comment", False),
                 ('export AUTH_COOKIE_DOMAIN="cashus.online" # comment', False),
                 ('AUTH_COOKIE_DOMAIN=`cashus.online` # comment', False),
                 ('AUTH_COOKIE_DOMAIN=cashus.online\nPRIVATE=\'line one\nAUTH_COOKIE_DOMAIN=api.cashus.online\nline three\'', False),
                 ("AUTH_COOKIE_DOMAIN=api.cashus.online # narrow", True),
                 ('export AUTH_COOKIE_DOMAIN="api.cashus.online" # narrow', True),
                 ("AUTH_COOKIE_DOMAIN='api.cashus.online' # narrow", True),
                 ('AUTH_COOKIE_DOMAIN=`api.cashus.online` # narrow', True),
                 ('AUTH_COOKIE_DOMAIN="api.cashus.online#invalid"', False),
                 ('AUTH_COOKIE_DOMAIN="api.cashus.online" trailing', False)]
        for cookie, allowed in cases:
            with self.subTest(cookie=cookie):
                project = {"projectId": "project", "env": "DB_USER=owner\nDB_NAME=cashus\nFLAG_SUBSCRIPTION_PURCHASE_ENABLED=false\n" + cookie,
                           "environments": [{"environmentId": "prod"}]}
                source = "\n".join(f"{key}=${{{{project.{key}}}}}" for key in
                                   ("DB_USER", "DB_NAME", "FLAG_SUBSCRIPTION_PURCHASE_ENABLED", "AUTH_COOKIE_DOMAIN"))
                replies = {"/api/project.all": (200, [project]), "/api/application.one": (200, {"environmentId": "prod", "env": source})}
                config = {"settings": {"dokploy_project_id": "project", "database_user": "owner", "database_name": "cashus"},
                          "production_environment_id": "prod", "production_application_id": "api"}
                with self.upstream(replies) as (origin, _), preview.dokploy_proxy(origin, {"DOKPLOY_TOKEN": "key"}) as (endpoint, key):
                    if allowed:
                        preview.production_defaults(config, endpoint, key)
                    else:
                        with self.assertRaises(preview.PreviewError):
                            preview.production_defaults(config, endpoint, key)

    def test_production_defaults_are_filtered_before_returning(self):
        project = {"projectId": "project", "env": "DB_PASSWORD=private-production-password\nAUTH_COOKIE_DOMAIN=api.cashus.online\nFLAG_SUBSCRIPTION_PURCHASE_ENABLED=false\nDB_USER=owner\nDB_NAME=cashus\nAPP_TIMEOUT=10s", "environments": [{"environmentId": "prod"}]}
        env = "\n".join(f"{k}=${{{{project.{k}}}}}" for k in ["DB_PASSWORD", "AUTH_COOKIE_DOMAIN", "FLAG_SUBSCRIPTION_PURCHASE_ENABLED", "DB_USER", "DB_NAME", "APP_TIMEOUT"])
        replies = {"/api/project.all": (200, [project]), "/api/application.one": (200, {"environmentId": "prod", "env": env})}
        config = {"settings": {"dokploy_project_id": "project", "database_user": "owner", "database_name": "cashus"}, "production_environment_id": "prod", "production_application_id": "api"}
        with self.upstream(replies) as (origin, _), preview.dokploy_proxy(origin, {"DOKPLOY_TOKEN": "key"}) as (endpoint, key):
            defaults = preview.production_defaults(config, endpoint, key)
        self.assertEqual(defaults, {"APP_TIMEOUT": "10s", "FLAG_SUBSCRIPTION_PURCHASE_ENABLED": "false"})
        self.assertNotIn("private-production-password", json.dumps(defaults))


if __name__ == "__main__":
    unittest.main()
