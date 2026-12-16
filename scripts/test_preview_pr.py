"""Offline checks at the PR lifecycle and GitHub/provider API boundaries."""

from contextlib import contextmanager, redirect_stderr, redirect_stdout
import copy
import io
import json
from datetime import datetime, timezone
import os
from pathlib import Path
import re
import subprocess
import sys
import unittest
from unittest.mock import Mock, patch

import preview
import preview_pr
import test_preview_safety


REPOSITORY = "itsLeonB/cashus"


def pull(**changes):
    value = {
        "number": 123, "state": "open", "draft": False,
        "user": {"login": "writer", "type": "User"},
        "base": {"repo": {"id": 42, "full_name": REPOSITORY}},
        "head": {"repo": {"id": 42, "full_name": REPOSITORY},
                 "ref": "feature/test", "sha": "a" * 40},
    }
    value.update(changes)
    return value


def services():
    github, infra = Mock(), Mock()
    github.recovery_required.return_value = False
    infra.report.return_value = "Component status unknown"
    return github, infra


class PRIdentityCLITest(unittest.TestCase):
    def test_manual_pr_identity_is_canonical_before_job_serialization(self):
        command = [sys.executable, str(Path(preview_pr.__file__)), "validate-pr", "--pr"]
        env = {key: value for key, value in os.environ.items() if not key.startswith("TF_LOG")}
        for value in ("123", "0123", "+123", "123.0", "1e2", " 123", "0", "-1"):
            with self.subTest(value=value):
                result = subprocess.run([*command, value], env=env, text=True, capture_output=True, timeout=10)
                if value == "123":
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(result.stdout, "123\n")
                else:
                    self.assertNotEqual(result.returncode, 0)
                    self.assertNotIn("Traceback", result.stderr)


class GitHubTest(unittest.TestCase):
    def test_github_management_keys_cannot_enter_preview_runtime(self):
        for key in ("GITHUB_TOKEN", "GH_TOKEN", "CASHUS_PREVIEW_AUTOMATION"):
            with self.subTest(key=key), self.assertRaises(preview_pr.PreviewError):
                preview.preview_inputs({}, {}, sorted(preview.REQUIRED_SECRETS | {key}))

    def test_eligibility_uses_current_pull_and_author_write_permission(self):
        calls = []

        def api(path, method="GET", body=None):
            calls.append(path)
            if path == "/pulls/123":
                return pull()
            if path == "/collaborators/writer/permission":
                return {"permission": "write"}
            self.fail(path)

        github = preview_pr.GitHub(REPOSITORY, "fake-token")
        with patch.object(github, "api", side_effect=api):
            current = github.current(123)
        self.assertEqual(current.action, "deploy")
        self.assertEqual(current.branch, "feature/test")
        self.assertEqual(current.sha, "a" * 40)
        self.assertEqual(calls, ["/pulls/123", "/collaborators/writer/permission"])

    def test_drafts_forks_bots_and_readers_never_deploy(self):
        fork = pull()
        fork["head"]["repo"] = {"id": 99, "full_name": "outsider/cashus"}
        bot = pull(user={"login": "dependabot[bot]", "type": "Bot"})
        for pr, permission in ((pull(draft=True), "write"), (fork, "write"),
                               (bot, "admin"), (pull(), "read"), (pull(), "none")):
            with self.subTest(pr=pr, permission=permission):
                github = preview_pr.GitHub(REPOSITORY, "fake-token")
                with patch.object(github, "api", side_effect=[pr, {"permission": permission}]):
                    self.assertEqual(github.current(123).action, "retain")

    def test_closed_pull_with_deleted_branch_needs_no_author_permission(self):
        github = preview_pr.GitHub(REPOSITORY, "fake-token")
        with patch.object(github, "api", return_value=pull(state="closed", head={"repo": None})) as api:
            self.assertEqual(github.current(123).action, "destroy")
        api.assert_called_once_with("/pulls/123")

    def test_comment_updates_only_the_owned_bot_comment_across_pages(self):
        github = preview_pr.GitHub(REPOSITORY, "fake-token")
        human = {"id": 1, "body": preview_pr.MARKER, "user": {"login": "writer"}}
        owned = {"id": 200, "body": preview_pr.MARKER + " old", "user": {"login": "github-actions[bot]"}}
        pages = [([human] * 100), [owned], None]
        with patch.object(github, "api", side_effect=pages) as api:
            github.comment(123, "new status")
        self.assertEqual(api.call_args_list[-1].args,
                         ("/issues/comments/200", "PATCH", {"body": preview_pr.MARKER + "\nnew status"}))


def state():
    return {"values": {"root_module": {"resources": [
        {"address": "neon_branch.preview", "type": "neon_branch", "values":
         {"id": "branch-123", "project_id": "neon-project", "name": "cashus-pr-123"}},
        {"address": "dokploy_environment.preview", "type": "dokploy_environment", "values":
         {"id": "env-123", "project_id": "dokploy-project", "name": "cashus-pr-123"}},
        {"address": 'dokploy_application.workload["api"]', "type": "dokploy_application", "values":
         {"id": "app-api", "environment_id": "env-123", "name": "api", "app_name": "cashus-pr-123-api-random"}},
    ]}}}


def nats_state():
    saved = state()
    saved["values"]["root_module"]["resources"].extend([
        {"address": "dokploy_application.nats", "type": "dokploy_application", "values": {
            "id": "app-nats", "environment_id": "env-123", "name": "nats", "app_name": "cashus-pr-123-nats-id"}},
        {"address": "dokploy_mount.nats", "type": "dokploy_mount", "values": {
            "id": "mount-nats", "service_id": "app-nats", "volume_name": "cashus-pr-123-0123456789ab-js"}},
        {"address": "terraform_data.nats_start", "type": "terraform_data", "values": {
            "id": "start-nats", "input": {"application_id": "app-nats"}}},
    ])
    return saved


def config():
    return {"settings": {"base_domain": "preview.example.test", "neon_project_id": "neon-project",
                         "neon_parent_branch_id": "production", "dokploy_project_id": "dokploy-project"},
            "production_application_id": "production-app", "production_environment_id": "production-env"}


class PreviewAPIFixture:
    """Stateful GitHub/provider replies shared by command recovery checks."""

    def __init__(self, test):
        self.test = test
        self.pull = pull(state="closed", head={"repo": None})
        self.comment = None
        self.comments = []
        self.dispatches = []
        self.failures = set()
        self.on_current = lambda: None
        self.app_status = lambda app_id: "done"
        self.queue = lambda: []
        self.state_bytes = lambda: b'{"encryption_version":"v0","encrypted_data":"fixture-state"}'
        self.objects = {"previews/pr-123/terraform.tfstate": '"state-1"'}
        self.backups = {}
        self.receipts = []

    def github(self, github, path, method="GET", body=None):
        if (method, path) in self.failures:
            raise preview.PreviewError("private-api-details")
        if path.startswith("/pulls/"):
            self.on_current()
            return copy.deepcopy(self.pull | {"number": int(path.rsplit("/", 1)[1])})
        if path == "/collaborators/writer/permission":
            return {"permission": "write"}
        if path.startswith("/issues/123/comments?"):
            return [self.comment] if self.comment else []
        if path in ("/issues/123/comments", "/issues/comments/1"):
            self.comment = {"id": 1, "body": body["body"], "user": {"login": "github-actions[bot]"}}
            self.comments.append(body["body"])
            return self.comment
        if path == "/actions/workflows/preview.yml/dispatches":
            self.dispatches.append(copy.deepcopy(body))
            return None
        self.test.fail((method, path))

    def dokploy(self, endpoint, key, route, query=None, payload=None):
        if route == "application.one":
            app_id = query["applicationId"]
            if app_id == self.config["production_application_id"]:
                settings = self.config["settings"]
                return {"environmentId": self.config["production_environment_id"], "env":
                        "FLAG_SUBSCRIPTION_PURCHASE_ENABLED=false\nDB_USER=" + settings["database_user"] +
                        "\nDB_NAME=" + settings["database_name"]}
            role = app_id.removeprefix("app-")
            return {"applicationId": app_id, "applicationStatus": self.app_status(app_id),
                    "appName": f"cashus-pr-123-{role}-random"}
        if route == "project.all":
            return [{"projectId": self.config["settings"]["dokploy_project_id"],
                     "environments": [{"environmentId": self.config["production_environment_id"]}]}]
        if route == "vaultProvider.all":
            scope, settings = self.config["infisical"], self.config["settings"]
            return [{"name": settings["secret_provider"], "providerType": "infisical",
                     "config": {"siteUrl": scope["site_url"], "projectId": scope["project_id"],
                                "environmentSlug": scope["environment"], "secretPath": scope["path"]},
                     "assignments": [{"projectId": settings["dokploy_project_id"]}]}]
        if route == "deployment.queueList":
            return self.queue()
        if route in ("deployment.all", "docker.getServiceContainersByAppName"):
            return []
        if route == "settings.getDokployVersion":
            return "v0.31.9"
        if route == "swarm.getNodeApps":
            return [{"ID": "abcdef123456", "Name": "unrelated-service"}]
        self.test.fail(route)

    def http(self, url, headers, method="GET", body=None):
        if "/api/v4/secrets?" in url:
            return json.dumps({"secrets": [{"secretKey": name, "secretValueHidden": True}
                                           for name in sorted(preview.REQUIRED_SECRETS)]}).encode()
        if url.startswith("https://api.cloudflare.com/"):
            return json.dumps({"result": {"name": "preview.example.test", "account": {"id": self.config["r2_account_id"]}}}).encode()
        if url.startswith("https://console.neon.tech/"):
            return b'{"branch":{"name":"production","protected":false}}'
        if url.startswith("https://api.vercel.com/v9/projects/"):
            return b'{"rootDirectory":"frontend"}'
        if url.startswith("https://api.vercel.com/v6/domains/"):
            return b'{"recommendedCNAME":[{"rank":1,"value":"preview.vercel.test"}]}'
        if url in ("https://pr-123.preview.example.test", "https://api-pr-123.preview.example.test/readyz"):
            return b"ready"
        self.test.fail(url)

    def r2(self, config, method="GET", key="", query=None, body=None):
        if query:
            contents = "".join(f"<Contents><Key>{name}</Key><ETag>{generation}</ETag></Contents>"
                               for name, generation in self.objects.items())
            return ("<ListBucketResult><IsTruncated>false</IsTruncated>" + contents + "</ListBucketResult>").encode()
        if method == "PUT":
            if "/backups/" in key:
                self.backups[key] = body
            else:
                self.receipts.append(key)
            return b""
        return self.state_bytes()


class PRCommandTest(unittest.TestCase):
    @contextmanager
    def command_fixture(self):
        fixture = test_preview_safety.PreviewSafetyCLITest()
        with fixture.cli() as (root, env, _):
            config_path = root / "config.json"
            settings = json.loads(config_path.read_text())
            settings["settings"].update(config()["settings"])
            for section in ("runtime", "frontend"):
                settings[section] = {name: "fixture-public-value" for name in settings[section]}
            settings.update({name: config()[name] for name in ("production_application_id", "production_environment_id")})
            config_path.write_text(json.dumps(settings))
            api = PreviewAPIFixture(self)
            api.config = settings
            env["INFISICAL_TOKEN"] = "fixture-infisical"
            env["GITHUB_TOKEN"] = "fixture-token"
            env["GITHUB_REPOSITORY"] = preview_pr.REPOSITORY
            with patch.dict(os.environ, env), \
                    patch.object(preview, "__file__", str(root / "scripts/preview.py")), \
                    patch.object(preview_pr.GitHub, "api", autospec=True, side_effect=api.github), \
                    patch.object(preview, "dokploy_call", side_effect=api.dokploy), \
                    patch.object(preview_pr, "r2_request", side_effect=api.r2), \
                    patch.object(preview, "http_request", side_effect=api.http):
                yield root, fixture, api

    def command(self, root, *args, module=preview_pr):
        out, err = io.StringIO(), io.StringIO()
        with patch.object(sys, "argv", [module.__name__, *args, "--config", str(root / "config.json")]), \
                redirect_stdout(out), redirect_stderr(err):
            result = module.main()
        self.assertNotIn("private-", out.getvalue() + err.getvalue())
        return result, out.getvalue(), err.getvalue()

    def test_documented_cleanup_dispatch_requires_a_nonempty_target_pr(self):
        docs = (test_preview_safety.ROOT / "docs/deployment/preview-local-access.md").read_text()
        command = re.search(r"```sh\n(gh workflow run preview.yml[\s\S]*?)\n```", docs)[1]
        with test_preview_safety.PreviewSafetyCLITest().cli() as (root, env, _):
            gh = root / "gh"
            gh.write_text("#!" + sys.executable + "\nimport json, os, pathlib, sys\n"
                          "pathlib.Path(os.environ['PREVIEW_TEST_RECORD']).write_text(json.dumps(sys.argv[1:]))\n")
            gh.chmod(0o700)
            env["PATH"] = str(root) + os.pathsep + env["PATH"]
            for value in (None, "", "123"):
                with self.subTest(pr=value):
                    record = root / "calls.jsonl"
                    record.unlink(missing_ok=True)
                    env.pop("pr", None)
                    if value is not None:
                        env["pr"] = value
                    result = subprocess.run(["bash", "-eu", "-c", command], env=env, capture_output=True, text=True, timeout=5)
                    if value == "123":
                        self.assertEqual(result.returncode, 0, result.stderr)
                        self.assertEqual(json.loads(record.read_text()), ["workflow", "run", "preview.yml", "--repo",
                            "github.com/itsLeonB/cashus", "--ref", "main", "-f", "pr=123", "-f", "cleanup_only=true", "-f", "dry_run=false"])
                    else:
                        self.assertNotEqual(result.returncode, 0)
                        self.assertIn("Set pr to the target PR number", result.stderr)
                        self.assertFalse(record.exists(), "An empty PR must never dispatch discovery")

    def test_command_fixture_works_with_an_inherited_fork_repository(self):
        with patch.dict(os.environ, {"GITHUB_REPOSITORY": "fixture-fork/cashus"}), \
                self.command_fixture() as (root, _, api):
            result, output, error = self.command(root, "discover", "--cleanup-only", "--dispatch")
            self.assertEqual(result, 0, error)
            self.assertEqual(json.loads(output)["prs"], [123])
            self.assertEqual(api.dispatches, [{"ref": "main", "inputs": {
                "pr": "123", "cleanup_only": "true", "dry_run": "false"}}])

    def test_failed_lookup_and_dispatch_recover_to_exact_cleanup_dispatches(self):
        with self.command_fixture() as (root, fixture, api):
            api.objects.update({"previews/pr-124/terraform.tfstate": '"state-2"',
                                "previews/pr-125/terraform.tfstate": '"state-3"'})
            api.failures = {("GET", "/pulls/123"), ("POST", "/actions/workflows/preview.yml/dispatches")}
            args = ("discover", "--cleanup-only", "--dispatch")
            result, output, _ = self.command(root, *args)
            self.assertEqual(result, 1)
            report = json.loads(output)
            self.assertEqual(report["unverified_prs"], [123])
            self.assertEqual(report["failed_dispatch_prs"], [124, 125])
            self.assertEqual(api.dispatches, [])
            api.failures.clear()
            result, output, _ = self.command(root, *args)
            self.assertEqual(result, 0)
            self.assertEqual(json.loads(output)["prs"], [123, 124, 125])
            self.assertEqual(api.dispatches, [{"ref": "main", "inputs": {
                "pr": str(number), "cleanup_only": "true", "dry_run": "false"}} for number in (123, 124, 125)])
            self.assertFalse((root / "calls.jsonl").exists())
            self.assertEqual(api.comments, [])

    def test_nats_startup_repair_reaches_a_guarded_workload_retry_or_safe_abort(self):
        for startup in ("missing-mount", "missing-start", "tainted-start"):
            for outcome in ("failed-workload", "healthy-workload", "pr-changed"):
                with self.subTest(startup=startup, outcome=outcome), self.command_fixture() as (root, fixture, api):
                    def git(*args):
                        subprocess.run(["git", "-c", "user.name=Preview Test", "-c", "user.email=preview@example.test",
                                        "-c", "commit.gpgsign=false", *args], cwd=root, check=True, capture_output=True)

                    (root / "frontend").mkdir()
                    (root / "frontend/vercel.json").write_text('{"git":{"deploymentEnabled":false}}')
                    git("init", "-q", "-b", preview.ROUTING_BRANCH)
                    git("add", "frontend/vercel.json")
                    git("commit", "-qm", "fixture routing branch")
                    git("remote", "add", "origin", str(root))
                    api.pull = pull()
                    repaired = nats_state()
                    pending = copy.deepcopy(repaired)
                    resources = pending["values"]["root_module"]["resources"]
                    if startup == "missing-mount":
                        resources.pop(-2)
                    elif startup == "missing-start":
                        resources.pop()
                    else:
                        resources[-1]["tainted"] = True
                    states = root / "states.json"
                    states.write_text(json.dumps([pending, repaired, repaired]))
                    os.environ["PREVIEW_TEST_STATES"] = str(states)
                    os.environ["PREVIEW_TEST_PLAN"] = json.dumps({"resource_changes": [{
                        "mode": "managed", "type": "terraform_data", "address": "terraform_data.nats_start",
                        "change": {"actions": ["create"]}}]})
                    waited = False

                    def status(app_id):
                        remaining = len(json.loads(states.read_text()))
                        if remaining == 3:
                            return "error"
                        if app_id == "app-api" and remaining == 2:
                            if outcome == "pr-changed":
                                api.pull = pull(draft=True)
                            return "done" if outcome == "healthy-workload" else "error"
                        return "done"

                    def queue():
                        nonlocal waited
                        if len(json.loads(states.read_text())) == 2 and not waited:
                            waited = True
                            return [{"data": {"applicationId": "app-api"}, "state": "active"}]
                        return []

                    api.app_status, api.queue = status, queue
                    with patch.object(preview_pr.time, "sleep", return_value=None):
                        result, _, error = self.command(root, "reconcile", "--pr", "123")
                    self.assertEqual(result, 0, error)
                    calls = fixture.calls(root)
                    applies = [call for call in calls if call["command"] == "apply"]
                    plans = [call["inputs"] for call in calls if call["command"] == "plan"]
                    self.assertEqual(len(applies), 2 if outcome == "failed-workload" else 1)
                    self.assertEqual(plans[0]["redeploy_nonce"], "")
                    if outcome == "failed-workload":
                        self.assertTrue(plans[1]["redeploy_nonce"])
                    self.assertTrue(waited)
                    final = json.loads(states.read_text())[0]
                    self.assertEqual(final, repaired)
                    self.assertEqual(final["values"]["root_module"]["resources"][0]["values"]["id"], "branch-123")
                    self.assertIn(preview_pr.RECOVERY_MARKER, api.comments[0])
                    self.assertNotIn(preview_pr.RECOVERY_MARKER, api.comment["body"])
                    self.assertIn("Preview retained" if outcome == "pr-changed" else "API readiness: passed", api.comment["body"])
                    if outcome != "pr-changed":
                        self.assertIn("api: deployment done", api.comment["body"])
                        self.assertIn("nats: deployment done", api.comment["body"])
                    self.assertEqual(api.receipts, [])

    def test_failed_status_recheck_retains_database_and_the_prewrite_barrier(self):
        with self.command_fixture() as (root, fixture, api):
            saved = state()
            saved["values"]["root_module"]["resources"] = saved["values"]["root_module"]["resources"][:1] + [{
                "address": "terraform_data.database_guard", "type": "terraform_data",
                "values": {"id": "guard-123", "input": {"pr": 123}}}]
            states = root / "states.json"
            states.write_text(json.dumps([saved, {}]))
            os.environ["PREVIEW_TEST_STATES"] = str(states)
            lookups = 0

            def fail_after_prewrite():
                nonlocal lookups
                lookups += 1
                if lookups > 1:
                    raise preview.PreviewError("private-status-details")

            api.on_current = fail_after_prewrite
            args = ("reconcile", "--pr", "123", "--cleanup-only")
            self.assertEqual(self.command(root, *args)[0], 1)
            self.assertIn(preview_pr.RECOVERY_MARKER, api.comment["body"])
            self.assertEqual(states.read_text(), json.dumps([saved, {}]))
            calls = fixture.calls(root)
            self.assertNotIn("apply", [call["command"] for call in calls])
            api.on_current = lambda: None
            self.assertEqual(self.command(root, *args)[0], 1)
            self.assertEqual(fixture.calls(root), calls)
            self.assertEqual(len(api.comments), 1)
            self.assertEqual(api.receipts, [])

    def test_recovery_markers_block_later_commands_after_uncertain_writes(self):
        for failure in ("preexisting", "emergency", "signal"):
            with self.subTest(failure=failure), self.command_fixture() as (root, fixture, api):
                saved = state()
                saved["values"]["root_module"]["resources"] = saved["values"]["root_module"]["resources"][:1] + [{
                    "address": "terraform_data.database_guard", "type": "terraform_data",
                    "values": {"id": "guard-123", "input": {"pr": 123}}}]
                states = root / "states.json"
                states.write_text(json.dumps([saved, {}]))
                os.environ["PREVIEW_TEST_STATES"] = str(states)
                if failure == "preexisting":
                    api.comment = {"id": 1, "body": preview_pr.MARKER + "\n" + preview_pr.RECOVERY_MARKER,
                                   "user": {"login": "github-actions[bot]"}}
                else:
                    os.environ["PREVIEW_TEST_FAILURE"] = failure
                args = ("reconcile", "--pr", "123", "--cleanup-only")
                self.assertEqual(self.command(root, *args)[0], 1)
                self.assertIn(preview_pr.RECOVERY_MARKER, api.comment["body"])
                before = (root / "calls.jsonl").read_bytes() if (root / "calls.jsonl").exists() else b""
                comments = list(api.comments)
                os.environ.pop("PREVIEW_TEST_FAILURE", None)
                api.pull = pull()  # Reopening must not erase an uncertain-write barrier.
                self.assertEqual(self.command(root, *args)[0], 1)
                self.assertEqual(api.comments, comments)
                self.assertEqual(states.read_text(), json.dumps([saved, {}]))
                self.assertEqual((root / "calls.jsonl").read_bytes() if (root / "calls.jsonl").exists() else b"", before)
                self.assertEqual(api.receipts, [])
                self.assertNotIn("synthetic-recovery-state", api.comment["body"])


class OwnershipTest(unittest.TestCase):
    def test_wrong_pr_or_production_state_cannot_be_destroyed(self):
        preview_pr.owned_resources(state(), config(), 123)
        for resource_index, key, bad in ((0, "name", "cashus-pr-456"),
                                          (0, "id", "production"),
                                          (1, "project_id", "other-project"),
                                          (2, "environment_id", "production-env")):
            invalid = state()
            invalid["values"]["root_module"]["resources"][resource_index]["values"][key] = bad
            with self.subTest(key=key, bad=bad), self.assertRaises(preview_pr.PreviewError):
                preview_pr.owned_resources(invalid, config(), 123)

    def test_partial_state_keeps_ownership_checks(self):
        partial = state()
        partial["values"]["root_module"]["resources"] = partial["values"]["root_module"]["resources"][:1]
        self.assertEqual(len(preview_pr.owned_resources(partial, config(), 123)), 1)
        self.assertEqual(preview_pr.owned_resources({}, config(), 123), {})


class InventoryTest(unittest.TestCase):
    def test_r2_signature_matches_the_independent_aws_sdk_vector(self):
        config = {"r2_account_id": "0123456789abcdef0123456789abcdef", "state_bucket": "fixture-bucket"}
        clock = Mock()
        clock.now.return_value = datetime(2026, 12, 1, 12, 0, 0, tzinfo=timezone.utc)
        with patch.dict(os.environ, {"R2_ACCESS_KEY_ID": "fixture-access", "R2_SECRET_ACCESS_KEY": "fixture-secret"}), \
                patch.object(preview_pr, "datetime", clock), \
                patch.object(preview, "http_request", return_value=b"") as http:
            preview_pr.r2_request(config, query={"list-type": "2", "prefix": "previews/", "continuation-token": "a+b/"})
        # Independent reference: botocore 1.35.99 S3SigV4Auth, not the signer under test.
        expected = ("AWS4-HMAC-SHA256 Credential=fixture-access/20261201/auto/s3/aws4_request, "
                    "SignedHeaders=host;x-amz-content-sha256;x-amz-date, "
                    "Signature=4414c0e4cdca15630a98796127cc5444dc02dc09c63985cac40cfefd007586f8")
        self.assertEqual(http.call_args.args[1]["Authorization"], expected)
        self.assertIn("continuation-token=a%2Bb%2F", http.call_args.args[0])

    def test_inventory_pages_only_owned_primary_state_keys(self):
        pages = [b'<ListBucketResult><IsTruncated>true</IsTruncated><NextContinuationToken>a+b/</NextContinuationToken>'
                 b'<Contents><Key>previews/pr-123/terraform.tfstate</Key><ETag>"state-1"</ETag></Contents>'
                 b'<Contents><Key>production/terraform.tfstate</Key></Contents></ListBucketResult>',
                 b'<ListBucketResult><IsTruncated>false</IsTruncated>'
                 b'<Contents><Key>previews/pr-124/terraform.tfstate</Key><ETag>"state-2"</ETag></Contents>'
                 b'<Contents><Key>previews/pr-125/backups/one.tfstate</Key></Contents></ListBucketResult>']
        with patch.object(preview_pr, "r2_request", side_effect=pages) as request:
            self.assertEqual(preview_pr.state_numbers({}), {123, 124})
        self.assertEqual(request.call_args.kwargs["query"]["continuation-token"], "a+b/")

    def test_cleanup_receipt_skips_only_the_completed_state_generation(self):
        receipt = b'previews/pr-123/cleanup/ecf6c46c238699bcf14efa7d9709218d80c4e37cd71def3d7dc8dff2614b3097'
        for generation, expected in ((b'"state-1"', set()), (b'"state-2"', {123})):
            response = (b'<ListBucketResult><IsTruncated>false</IsTruncated><Contents>'
                        b'<Key>previews/pr-123/terraform.tfstate</Key><ETag>' + generation + b'</ETag></Contents>'
                        b'<Contents><Key>' + receipt + b'</Key><ETag>"receipt"</ETag></Contents></ListBucketResult>')
            with self.subTest(generation=generation), patch.object(preview_pr, "r2_request", return_value=response):
                self.assertEqual(preview_pr.state_numbers({}), expected)

    def test_cleanup_discovery_dispatches_only_currently_closed_prs(self):
        response = (b'<ListBucketResult><IsTruncated>false</IsTruncated>'
                    b'<Contents><Key>previews/pr-123/terraform.tfstate</Key><ETag>"state-1"</ETag></Contents>'
                    b'<Contents><Key>previews/pr-124/terraform.tfstate</Key><ETag>"state-2"</ETag></Contents>'
                    b'</ListBucketResult>')
        github = preview_pr.GitHub(REPOSITORY, "fixture-token")
        dispatched = []

        def api(path, method="GET", body=None):
            if path == "/pulls/123":
                return pull(state="closed", head={"repo": None})
            if path == "/pulls/124":
                return pull(number=124, user=None)
            if path == "/actions/workflows/preview.yml/dispatches":
                dispatched.append(body)
                return None
            self.fail(path)

        with patch.object(preview_pr, "r2_request", return_value=response), \
                patch.object(github, "api", side_effect=api), patch("builtins.print"):
            preview_pr.discover(github, {}, dispatch=True, cleanup_only=True)
        self.assertEqual(dispatched, [{"ref": "main", "inputs": {"pr": "123", "dry_run": "false", "cleanup_only": "true"}}])

    def test_cleanup_discovery_skips_failed_lookups_but_dispatches_verified_closed_prs(self):
        response = (b'<ListBucketResult><IsTruncated>false</IsTruncated>'
                    b'<Contents><Key>previews/pr-123/terraform.tfstate</Key><ETag>"state-1"</ETag></Contents>'
                    b'<Contents><Key>previews/pr-124/terraform.tfstate</Key><ETag>"state-2"</ETag></Contents>'
                    b'</ListBucketResult>')
        github = preview_pr.GitHub(REPOSITORY, "fixture-token")
        dispatched = []

        def api(path, method="GET", body=None):
            if path == "/pulls/123":
                raise preview_pr.PreviewError("private-http-details")
            if path == "/pulls/124":
                return pull(number=124, state="closed", head={"repo": None})
            if path == "/actions/workflows/preview.yml/dispatches":
                dispatched.append(body)
                return None
            self.fail(path)

        with patch.object(preview_pr, "r2_request", return_value=response), \
                patch.object(github, "api", side_effect=api), patch("builtins.print") as output:
            with self.assertRaises(preview_pr.PreviewError):
                preview_pr.discover(github, {}, dispatch=True, cleanup_only=True)
        self.assertEqual(dispatched, [{"ref": "main", "inputs": {"pr": "124", "dry_run": "false", "cleanup_only": "true"}}])
        report = json.loads(output.call_args.args[0])
        self.assertEqual(report["prs"], [124])
        self.assertEqual(report["unverified_prs"], [123])
        self.assertNotIn("private-http-details", str(output.call_args_list))

    def test_cleanup_dispatch_failures_do_not_block_other_verified_prs(self):
        response = (b'<ListBucketResult><IsTruncated>false</IsTruncated>'
                    b'<Contents><Key>previews/pr-123/terraform.tfstate</Key><ETag>"state-1"</ETag></Contents>'
                    b'<Contents><Key>previews/pr-124/terraform.tfstate</Key><ETag>"state-2"</ETag></Contents>'
                    b'<Contents><Key>previews/pr-125/terraform.tfstate</Key><ETag>"state-3"</ETag></Contents>'
                    b'</ListBucketResult>')
        github = preview_pr.GitHub(REPOSITORY, "fixture-token")
        attempted = []

        def api(path, method="GET", body=None):
            if path == "/pulls/123":
                raise preview_pr.PreviewError("private-lookup-details")
            if path.startswith("/pulls/"):
                return pull(number=int(path.rsplit("/", 1)[1]), state="closed", head={"repo": None})
            self.assertEqual(path, "/actions/workflows/preview.yml/dispatches")
            attempted.append(body["inputs"]["pr"])
            if body["inputs"]["pr"] == "124":
                raise preview_pr.PreviewError("private-post-details")

        with patch.object(preview_pr, "r2_request", return_value=response), \
                patch.object(github, "api", side_effect=api), patch("builtins.print") as output:
            with self.assertRaises(preview_pr.PreviewError):
                preview_pr.discover(github, {}, dispatch=True, cleanup_only=True)
        self.assertEqual(attempted, ["124", "125"])
        report = json.loads(output.call_args.args[0])
        self.assertEqual(report["unverified_prs"], [123])
        self.assertEqual(report["failed_dispatch_prs"], [124])
        self.assertNotIn("private-", str(output.call_args_list))

    def test_unknown_pagination_fails_instead_of_silently_missing_states(self):
        with patch.object(preview_pr, "r2_request", return_value=b'<ListBucketResult><IsTruncated>true</IsTruncated></ListBucketResult>'):
            with self.assertRaises(preview_pr.PreviewError):
                preview_pr.state_numbers({})


class StopAccessTest(unittest.TestCase):
    def test_unreviewed_version_never_proves_service_absence(self):
        for version in ("v0.31.4", "v0.31.10", None):
            with self.subTest(version=version), patch.object(preview, "dokploy_call", return_value=version) as api:
                with self.assertRaisesRegex(preview_pr.PreviewError, "reviewed Dokploy pin"):
                    preview_pr.service_absent("cashus-pr-123-api-random", "proxy", "key")
                api.assert_called_once_with("proxy", "key", "settings.getDokployVersion")

    def test_stop_inspects_the_task_service_id_not_the_same_named_image(self):
        app = {"applicationId": "app-api", "appName": "cashus-pr-123-api-random"}
        responses = [app, [], [], [{"containerId": "task"}], {"ID": "task", "ServiceID": "service"}, None,
                     {"ID": "service", "Spec": {"Name": app["appName"], "Mode": {"Replicated": {"Replicas": 0}}}},
                     [{"containerId": "task"}],
                     {"ID": "task", "ServiceID": "service", "Status": {"State": "shutdown"}}]
        with patch.object(preview, "dokploy_call", side_effect=responses) as api:
            preview_pr.stop_access({"app-api": app["appName"]}, 123, "http://proxy", "key", lambda: None)
        self.assertEqual(api.call_args_list[5].args[2], "application.stop")
        self.assertEqual(api.call_args_list[6].args[3], {"containerId": "service"})

    def test_failed_first_build_can_clean_up_a_proven_absent_service(self):
        app = {"applicationId": "app-api", "appName": "cashus-pr-123-api-random"}
        responses = [app, [], [{"status": "error"}], [], "v0.31.9",
                     [{"ID": "abcdef123456", "Name": "cashus-pr-123-nats-existing"}]]
        with patch.object(preview, "dokploy_call", side_effect=responses) as api:
            preview_pr.stop_access({"app-api": app["appName"]}, 123, "proxy", "key", lambda: None)
        self.assertEqual(api.call_args_list[-1].args[2], "swarm.getNodeApps")
        self.assertFalse(any(call.args[2] == "application.stop" for call in api.call_args_list))

    def test_empty_or_invalid_inventory_never_proves_service_absence(self):
        name = "cashus-pr-123-api-random"
        inventories = ([], None, [{"Name": "other"}], [{"ID": None, "Name": "other"}],
                       [{"ID": "abcdef123456", "Name": None}], [{"ID": "abcdef123456", "Name": name}],
                       preview_pr.PreviewError("inventory API failure"))
        for inventory in inventories:
            with self.subTest(inventory=inventory):
                responses = [{"applicationId": "app-api", "appName": name}, [], [], [], "v0.31.9", inventory]
                with patch.object(preview, "dokploy_call", side_effect=responses) as api, self.assertRaises(preview_pr.PreviewError):
                    preview_pr.stop_access({"app-api": name}, 123, "proxy", "key", lambda: None)
                self.assertFalse(any(call.args[2] == "application.stop" for call in api.call_args_list))

    def test_active_deployments_block_cleanup_without_killing_builds(self):
        app = {"applicationId": "app-api", "appName": "cashus-pr-123-api-random"}
        with patch.object(preview, "dokploy_call", side_effect=[app, [], [{"status": "running"}]]) as api:
            with self.assertRaises(preview_pr.PreviewError):
                preview_pr.stop_access({"app-api": app["appName"]}, 123, "http://proxy", "key", lambda: None)
        self.assertEqual(api.call_count, 3)

    def test_queued_build_without_deployment_record_blocks_cleanup(self):
        app = {"applicationId": "app-api", "appName": "cashus-pr-123-api-random"}
        queue = [{"data": {"applicationId": "app-api"}, "state": "waiting"}]
        with patch.object(preview, "dokploy_call", side_effect=[app, queue]) as api:
            with self.assertRaises(preview_pr.PreviewError):
                preview_pr.stop_access({"app-api": app["appName"]}, 123, "proxy", "key", lambda: None)
        self.assertEqual(api.call_count, 2)

    def test_zero_replicas_with_running_task_does_not_authorize_db_deletion(self):
        name = "cashus-pr-123-api-random"
        responses = [{"applicationId": "app-api", "appName": name}, [], [], [{"containerId": "task"}],
                     {"ID": "task", "ServiceID": "service"}, None,
                     {"ID": "service", "Spec": {"Name": name, "Mode": {"Replicated": {"Replicas": 0}}}},
                     [{"containerId": "task"}],
                     {"ID": "task", "ServiceID": "service", "Status": {"State": "running"}}]
        with patch.object(preview, "dokploy_call", side_effect=responses), self.assertRaises(preview_pr.PreviewError):
            preview_pr.stop_access({"app-api": name}, 123, "http://proxy", "key", lambda: None)


class RuntimeTest(unittest.TestCase):
    def test_green_deployment_does_not_hide_a_failed_worker_task(self):
        app = {"applicationId": "app-worker", "appName": "cashus-pr-123-worker-id"}
        task = {"ID": "task", "ServiceID": "service", "CreatedAt": "2026-12-01T12:00:00.123456789Z",
                "Status": {"State": "failed", "ContainerStatus": {"ExitCode": 1}}}
        service = {"ID": "service", "Spec": {"Name": app["appName"]}}
        with patch.object(preview, "dokploy_call", side_effect=[[{"containerId": "task"}], task, service]):
            self.assertEqual(preview_pr.runtime_state(app, "proxy", "key"), "failed")


class InfrastructureTest(unittest.TestCase):
    def test_private_recovery_files_keep_the_durable_barrier_required(self):
        fixture = test_preview_safety.PreviewSafetyCLITest()
        with fixture.cli() as (root, env, _), patch.dict(os.environ, env), \
                patch.object(preview, "__file__", str(root / "scripts/preview.py")):
            recovery = root / ".preview/pr-123"
            recovery.mkdir(parents=True)
            (recovery / "recovery-fixture.log").write_text("private-state")
            infra = preview_pr.Infrastructure(preview.load_config(root / "config.json"), 123, "proxy", "key")
            with self.assertRaises(preview.StateRecoveryError):
                infra.run("destroy")
            self.assertFalse((root / "calls.jsonl").exists())

    def test_execution_boundary_blocks_real_cli_apply_after_planning(self):
        fixture = test_preview_safety.PreviewSafetyCLITest()
        with fixture.cli() as (root, env, _), patch.dict(os.environ, env), \
                patch.object(preview, "__file__", str(root / "scripts/preview.py")):
            infra = preview_pr.Infrastructure(preview.load_config(root / "config.json"), 123, "proxy", "key")
            guard = Mock(side_effect=preview_pr.Changed(preview_pr.Current("retain")))
            with self.assertRaises(preview_pr.Changed):
                infra.run("destroy", guard=guard)
            commands = [entry["command"] for entry in fixture.calls(root)]
        self.assertEqual(commands, ["init", "plan", "show"])
        guard.assert_called_once_with({})

    def test_database_deletion_without_an_in_apply_guard_is_refused(self):
        fixture = test_preview_safety.PreviewSafetyCLITest()
        plan = {"resource_changes": [{"mode": "managed", "type": "neon_branch", "address": "neon_branch.preview",
                                      "change": {"actions": ["delete"]}}]}
        with fixture.cli() as (root, env, _), patch.dict(os.environ, env, PREVIEW_TEST_PLAN=json.dumps(plan)), \
                patch.object(preview, "__file__", str(root / "scripts/preview.py")):
            infra = preview_pr.Infrastructure(preview.load_config(root / "config.json"), 123, "proxy", "key")
            with self.assertRaises(preview_pr.PreviewError) as error:
                infra.run("destroy", guard=lambda prior: None)
            self.assertNotIn("apply", [entry["command"] for entry in fixture.calls(root)])
        self.assertIn("guard", str(error.exception).lower())

    def test_partial_database_cleanup_rearms_the_closure_guard_before_retry(self):
        infra = preview_pr.Infrastructure(config(), 123, "proxy", "key")
        saved = state()
        commands = []

        def lifecycle(args, config, endpoint, key, guard=None, quiet=False):
            commands.append(args.command)
            if args.command == "inspect":
                return copy.deepcopy(saved)
            if args.command == "arm-database-guard":
                guard(copy.deepcopy(saved))
                saved["values"]["root_module"]["resources"].append({
                    "address": "terraform_data.database_guard", "type": "terraform_data",
                    "values": {"id": "fresh-guard", "input": {"pr": 123}}})
            if args.command == "destroy":
                saved.clear()

        def r2(config, method="GET", key="", query=None, body=None):
            if query:
                return b'<ListBucketResult><IsTruncated>false</IsTruncated><Contents><Key>previews/pr-123/terraform.tfstate</Key><ETag>"state-1"</ETag></Contents></ListBucketResult>'
            return b'{"encryption_version":"v0","encrypted_data":"fixture-state"}'

        with patch.object(preview, "lifecycle", side_effect=lifecycle), \
                patch.object(preview, "dokploy_call", return_value=[]), \
                patch.object(preview_pr, "r2_request", side_effect=r2):
            infra.destroy(lambda: None)
        self.assertEqual(commands, ["inspect", "arm-database-guard", "inspect", "destroy", "inspect"])

    def test_migration_failure_does_not_gate_the_apply(self):
        infra = preview_pr.Infrastructure(config(), 123, "proxy", "key")
        guard = Mock()
        calls = []

        def lifecycle(args, config, endpoint, key, guard=None, quiet=False):
            calls.append(args.command)
            if args.command == "inspect":
                return state()
            if guard:
                guard(state())
            return {}

        with patch.object(preview, "lifecycle", side_effect=lifecycle), \
                patch.object(preview, "dokploy_call", return_value=[]), \
                patch.object(infra, "backend_failed", return_value=False):
            infra.apply(preview_pr.Current("deploy", "feature/test", "b" * 40), guard)
        self.assertIn("apply", calls)
        guard.assert_called()

    def test_destroy_refuses_a_backup_from_an_older_state_generation(self):
        infra = preview_pr.Infrastructure(config(), 123, "proxy", "key")
        saved = state()
        saved["values"]["root_module"]["resources"] = saved["values"]["root_module"]["resources"][:1]
        saved["values"]["root_module"]["resources"].append({
            "address": "terraform_data.database_guard", "type": "terraform_data",
            "values": {"id": "guard-123", "input": {"pr": 123}}})
        mutations = []

        def lifecycle(args, config, endpoint, key, guard=None, quiet=False):
            if args.command == "inspect":
                return copy.deepcopy(saved) if not mutations else {}
            if args.command == "destroy":
                guard(copy.deepcopy(saved))
                mutations.append(True)

        reads = iter([b'{"encryption_version":"v0","encrypted_data":"old"}',
                      b'{"encryption_version":"v0","encrypted_data":"new"}'])

        def r2(config, method="GET", key="", query=None, body=None):
            return next(reads) if method == "GET" else b""

        with patch.object(preview, "lifecycle", side_effect=lifecycle), \
                patch.object(preview_pr, "r2_request", side_effect=r2):
            with self.assertRaises(preview_pr.PreviewError) as error:
                infra.destroy(lambda: None)
        self.assertIn("backup", str(error.exception).lower())
        self.assertEqual(mutations, [])

    def test_nats_startup_repair_never_queues_workload_redeploys(self):
        for startup in ("initialized", "missing-mount", "missing-start", "tainted-start"):
            for status in ("idle", "error", "done"):
                infra = preview_pr.Infrastructure(config(), 123, "proxy", "key")
                saved = nats_state()
                resources = saved["values"]["root_module"]["resources"]
                if startup == "missing-mount":
                    resources.pop(-2)
                elif startup == "missing-start":
                    resources.pop()
                elif startup == "tainted-start":
                    resources[-1]["tainted"] = True

                def api(endpoint, key, route, query=None, payload=None):
                    if route == "application.one":
                        return {"applicationId": query["applicationId"],
                                "applicationStatus": status if query["applicationId"] == "app-nats" else "error"}
                    if route in ("deployment.queueList", "deployment.all"):
                        return []
                    self.fail(route)

                with self.subTest(startup=startup, status=status), patch.object(infra, "inspect", return_value=saved), \
                        patch.object(preview, "dokploy_call", side_effect=api), \
                        patch.object(preview, "lifecycle") as mutation:
                    current = preview_pr.Current("deploy", "feature/test", "a" * 40)
                    if startup == "initialized" and status != "done":
                        with self.assertRaisesRegex(preview_pr.PreviewError, "NATS"):
                            infra.apply(current, lambda: None)
                        mutation.assert_not_called()
                    else:
                        infra.apply(current, lambda: None)
                        mutation.assert_called_once()
                        self.assertEqual(mutation.call_args.args[0].command, "apply")
                        self.assertEqual(mutation.call_args.args[0].redeploy, startup == "initialized")

    def test_nats_repair_waits_then_retries_only_workloads_still_failed(self):
        for after_build in ("error", "done", "pr-changed"):
            infra = preview_pr.Infrastructure(config(), 123, "proxy", "key")
            saved = nats_state()
            saved["values"]["root_module"]["resources"][-1]["tainted"] = True
            applied = []
            waiting = False
            pr_changed = False

            def lifecycle(args, config, endpoint, key, guard=None, quiet=False):
                nonlocal waiting
                if args.command == "inspect":
                    return copy.deepcopy(saved)
                self.assertEqual(args.command, "apply")
                guard(saved)
                applied.append(args.redeploy)
                saved["values"]["root_module"]["resources"][-1]["tainted"] = False
                waiting = len(applied) == 1
                return {}

            def api(endpoint, key, route, query=None, payload=None):
                nonlocal pr_changed
                if route == "application.one":
                    status = "done" if applied else "error"
                    if query["applicationId"] == "app-api":
                        status = after_build if applied and not waiting else "error"
                        if status == "pr-changed":
                            pr_changed, status = True, "error"
                    return {"applicationId": query["applicationId"], "applicationStatus": status, "appName": "fixture"}
                if route == "deployment.queueList":
                    return [{"data": {"applicationId": "app-api"}, "state": "active"}] if waiting else []
                if route in ("deployment.all", "docker.getServiceContainersByAppName"):
                    return []
                self.fail(route)

            def finish_build(_):
                nonlocal waiting
                waiting = False

            def guard():
                if pr_changed:
                    raise preview_pr.Changed(preview_pr.Current("retain"))

            with self.subTest(after_build=after_build), patch.object(preview, "lifecycle", side_effect=lifecycle), \
                    patch.object(preview, "dokploy_call", side_effect=api), patch.object(preview_pr.time, "sleep", side_effect=finish_build):
                if after_build == "pr-changed":
                    with self.assertRaises(preview_pr.Changed):
                        infra.apply(preview_pr.Current("deploy", "feature/test", "a" * 40), guard)
                else:
                    infra.apply(preview_pr.Current("deploy", "feature/test", "a" * 40), guard)
            self.assertEqual(applied, [False, True] if after_build == "error" else [False])

    def test_unknown_migration_still_runs_app_readiness_checks(self):
        infra = preview_pr.Infrastructure(config(), 123, "proxy", "key")
        saved = state()
        migrator = copy.deepcopy(saved["values"]["root_module"]["resources"][2])
        migrator.update(address='dokploy_application.workload["migrator"]')
        migrator["values"].update(id="app-migrator", name="migrator", app_name="cashus-pr-123-migrator-id")
        saved["values"]["root_module"]["resources"].append(migrator)

        def api(endpoint, key, route, query=None, payload=None):
            if route == "application.one":
                return {"applicationId": query["applicationId"], "applicationStatus": "done", "appName": "fixture"}
            if route == "docker.getServiceContainersByAppName":
                return []
            self.fail(route)

        with patch.object(infra, "inspect", return_value=saved), \
                patch.object(preview, "dokploy_call", side_effect=api), \
                patch("dokploy_diagnostics.check_migrator", return_value=(False, "NOT VERIFIED: exit=1")), \
                patch.object(preview, "http_request", return_value=b"ok") as request:
            report = infra.report()
        self.assertIn("exit=1", report)
        self.assertIn("completion remains unknown", report)
        self.assertIn("API readiness: passed", report)
        self.assertIn("Release incomplete", report)
        self.assertEqual([call.args[0] for call in request.call_args_list],
                         ["https://pr-123.preview.example.test", "https://api-pr-123.preview.example.test/readyz"])

    def test_malformed_vercel_metadata_does_not_skip_readiness_checks(self):
        settings = config()
        settings["settings"].update(vercel_project_id="vercel-project", vercel_team_id="vercel-team")
        saved = state()
        saved["values"]["root_module"]["resources"].append({
            "address": "vercel_deployment.preview", "type": "vercel_deployment",
            "values": {"id": "deployment-123", "project_id": "vercel-project", "meta": {"cashus_preview_pr": "123"}}})
        infra = preview_pr.Infrastructure(settings, 123, "proxy", "key")

        def api(endpoint, key, route, query=None, payload=None):
            if route == "application.one":
                return {"applicationId": query["applicationId"], "applicationStatus": "done", "appName": "fixture"}
            if route == "docker.getServiceContainersByAppName":
                return []
            self.fail(route)

        for metadata in ([], None, {"meta": []}, {"meta": None}):
            with self.subTest(metadata=metadata), patch.object(infra, "inspect", return_value=saved), \
                    patch.object(preview, "dokploy_call", side_effect=api), \
                    patch.dict(os.environ, {"VERCEL_API_TOKEN": "fixture-token"}), \
                    patch.object(preview, "json_api", return_value=metadata), \
                    patch.object(preview, "http_request", return_value=b"ok") as request:
                report = infra.report()
                self.assertIn("Frontend build: unknown; observed revision unknown", report)
                self.assertIn("Frontend HTTPS: passed", report)
                self.assertIn("API readiness: passed", report)
                self.assertEqual(request.call_count, 2)

    def test_empty_cleanup_receipt_tracks_the_verified_state_generation(self):
        for second_generation in ("state-1", "state-2"):
            infra = preview_pr.Infrastructure(config(), 123, "proxy", "key")
            generations = iter(["state-1", second_generation])
            receipts = []

            def r2(config, method="GET", key="", query=None, body=None):
                if method == "PUT":
                    receipts.append(key)
                    return b""
                generation = next(generations)
                return (f'<ListBucketResult><IsTruncated>false</IsTruncated><Contents>'
                        f'<Key>previews/pr-123/terraform.tfstate</Key><ETag>"{generation}"</ETag>'
                        f'</Contents></ListBucketResult>').encode()

            with self.subTest(generation=second_generation), patch.object(preview, "lifecycle", return_value={}) as lifecycle, \
                    patch.object(preview_pr, "r2_request", side_effect=r2):
                if second_generation == "state-1":
                    infra.destroy(lambda: None)
                    self.assertEqual(receipts, ["previews/pr-123/cleanup/ecf6c46c238699bcf14efa7d9709218d80c4e37cd71def3d7dc8dff2614b3097"])
                else:
                    with self.assertRaises(preview_pr.PreviewError):
                        infra.destroy(lambda: None)
                    self.assertEqual(receipts, [])
                self.assertFalse(any(call.args[0].command == "destroy" for call in lifecycle.call_args_list))

    def test_reopened_pr_stops_before_database_apply(self):
        infra = preview_pr.Infrastructure(config(), 123, "proxy", "key")
        guard = Mock(side_effect=preview_pr.Changed(preview_pr.Current("retain")))
        with patch.object(preview, "lifecycle", return_value=state()) as lifecycle:
            with self.assertRaises(preview_pr.Changed):
                infra.destroy(guard)
        self.assertEqual([call.args[0].command for call in lifecycle.call_args_list], ["inspect"])


class ReconcileTest(unittest.TestCase):
    def test_new_head_before_apply_restarts_from_current_metadata(self):
        github, infra = services()
        old = preview_pr.Current("deploy", "feature/test", "a" * 40)
        new = preview_pr.Current("deploy", "feature/test", "b" * 40)
        github.current.side_effect = [old, new, new, new, new]
        applied = []

        def apply(current, guard):
            guard()
            applied.append(current.sha)

        infra.apply.side_effect = apply
        infra.report.return_value = "API: healthy; migration: unknown"
        preview_pr.reconcile(github, infra, 123)
        self.assertEqual(applied, ["b" * 40])
        self.assertIn("b" * 40, github.comment.call_args.args[1])

    def test_many_pushes_leave_a_safe_retry_not_a_recovery_block(self):
        github, infra = services()
        revision = 0

        def current(number):
            nonlocal revision
            revision += 1
            return preview_pr.Current("deploy", "feature/test", f"{revision:040x}")

        github.current.side_effect = current
        infra.apply.side_effect = lambda current, guard: guard()
        with self.assertRaises(preview_pr.PreviewError):
            preview_pr.reconcile(github, infra, 123)
        self.assertIn("safe execution boundaries", github.comment.call_args.args[1])
        self.assertNotIn(preview_pr.RECOVERY_MARKER, github.comment.call_args.args[1])

    def test_draft_before_first_apply_clears_its_own_unused_barrier(self):
        github, infra = services()
        opened = preview_pr.Current("deploy", "feature/test", "a" * 40)
        draft = preview_pr.Current("retain")
        github.current.side_effect = [opened, draft, draft, draft]
        infra.apply.side_effect = lambda current, guard: guard()
        infra.report.return_value = "No preview resources in state."
        preview_pr.reconcile(github, infra, 123)
        self.assertIn(preview_pr.RECOVERY_MARKER, github.comment.call_args_list[0].args[1])
        self.assertNotIn(preview_pr.RECOVERY_MARKER, github.comment.call_args.args[1])
        self.assertEqual(github.comment.call_count, 2)

    def test_close_during_creation_converges_to_destroy(self):
        github, infra = services()
        opened = preview_pr.Current("deploy", "feature/test", "a" * 40)
        closed = preview_pr.Current("destroy")
        github.current.side_effect = [opened, opened, closed, closed, closed, closed]
        infra.apply.side_effect = lambda current, guard: guard()
        infra.destroy.side_effect = lambda guard: guard()
        preview_pr.reconcile(github, infra, 123)
        infra.apply.assert_called_once()
        infra.destroy.assert_called_once()

    def test_reopen_before_destroy_blocks_database_deletion(self):
        github, infra = services()
        closed = preview_pr.Current("destroy")
        opened = preview_pr.Current("deploy", "feature/test", "b" * 40)
        github.current.side_effect = [closed, opened, opened, opened, opened]
        destroyed = []

        def destroy(guard):
            guard()
            destroyed.append(True)

        infra.destroy.side_effect = destroy
        infra.apply.side_effect = lambda current, guard: guard()
        infra.report.return_value = "Migration: unknown"
        preview_pr.reconcile(github, infra, 123)
        self.assertEqual(destroyed, [])
        infra.apply.assert_called_once()

    def test_cleanup_only_reopen_clears_its_own_safe_abort_marker(self):
        github, infra = services()
        closed = preview_pr.Current("destroy")
        opened = preview_pr.Current("deploy", "feature/test", "b" * 40)
        github.current.side_effect = [closed, opened, preview_pr.PreviewError("later lookup failed")]
        infra.destroy.side_effect = lambda guard: guard()
        preview_pr.reconcile(github, infra, 123, cleanup_only=True)
        self.assertEqual(github.current.call_count, 2)
        self.assertEqual(github.comment.call_count, 2)
        self.assertIn(preview_pr.RECOVERY_MARKER, github.comment.call_args_list[0].args[1])
        self.assertNotIn(preview_pr.RECOVERY_MARKER, github.comment.call_args.args[1])
        infra.apply.assert_not_called()

    def test_cleanup_only_preserves_preexisting_and_uncertain_write_markers(self):
        github, infra = services()
        github.recovery_required.return_value = True
        with self.assertRaises(preview_pr.PreviewError):
            preview_pr.reconcile(github, infra, 123, cleanup_only=True)
        github.comment.assert_not_called()
        infra.destroy.assert_not_called()
        for error in (preview.StateRecoveryError("private-state"), KeyboardInterrupt()):
            github, infra = services()
            github.current.side_effect = [preview_pr.Current("destroy"), preview_pr.Current("deploy")]
            infra.destroy.side_effect = error
            with self.subTest(error=type(error).__name__), self.assertRaises((preview.StateRecoveryError, KeyboardInterrupt)):
                preview_pr.reconcile(github, infra, 123, cleanup_only=True)
            self.assertIn(preview_pr.RECOVERY_MARKER, github.comment.call_args.args[1])
            self.assertNotIn("private-state", str(github.comment.call_args_list))
            infra.apply.assert_not_called()

    def test_dry_run_inspects_without_mutating_infrastructure_or_comments(self):
        for action in ("deploy", "destroy", "retain"):
            github, infra = services()
            github.current.return_value = preview_pr.Current(action)
            infra.inspect.return_value = state()
            with patch("builtins.print"):
                preview_pr.reconcile(github, infra, 123, dry_run=True)
            infra.apply.assert_not_called()
            infra.destroy.assert_not_called()
            github.comment.assert_not_called()
            infra.inspect.assert_called_once()

    def test_cleanup_and_dry_run_never_deploy_or_destroy_open_prs(self):
        for action in ("deploy", "retain"):
            for dry_run in (True, False):
                github, infra = services()
                github.current.return_value = preview_pr.Current(action)
                preview_pr.reconcile(github, infra, 123, cleanup_only=True, dry_run=dry_run)
                infra.apply.assert_not_called()
                infra.destroy.assert_not_called()

    def test_failures_report_fixed_status_without_exception_secrets(self):
        github, infra = services()
        github.current.return_value = preview_pr.Current("deploy", "feature/test", "a" * 40)
        infra.apply.side_effect = preview_pr.PreviewError("private-provider-secret")
        with self.assertRaises(preview_pr.PreviewError):
            preview_pr.reconcile(github, infra, 123)
        self.assertNotIn("private-provider-secret", str(github.comment.call_args))
        self.assertIn("incomplete", github.comment.call_args.args[1])
        infra.report.assert_called_once()

    def test_failed_fallback_task_inspection_keeps_cleanup_retryable(self):
        github, _ = services()
        github.current.return_value = preview_pr.Current("destroy")
        infra = preview_pr.Infrastructure(config(), 123, "proxy", "key")
        saved = state()
        saved["values"]["root_module"]["resources"].append({
            "address": "terraform_data.database_guard", "type": "terraform_data",
            "values": {"id": "guard-123", "input": {"pr": 123}}})
        applied = []

        def lifecycle(args, config, endpoint, key, guard=None, quiet=False):
            if args.command == "inspect":
                return saved
            self.assertEqual(args.command, "destroy")
            guard(saved)
            applied.append(True)

        def api(endpoint, key, route, query=None, payload=None):
            if route == "application.one":
                return {"applicationId": "app-api", "appName": "cashus-pr-123-api-random", "applicationStatus": "done"}
            if route in ("deployment.queueList", "deployment.all"):
                return []
            if route == "docker.getServiceContainersByAppName":
                return [{"containerId": "disappeared-task"}]
            if route == "docker.getConfig":
                return None
            self.fail(route)

        with patch.object(preview, "lifecycle", side_effect=lifecycle), \
                patch.object(preview_pr, "r2_request", return_value=b'{"encryption_version":"v0","encrypted_data":"fixture"}'), \
                patch.object(preview, "dokploy_call", side_effect=api), patch.object(preview, "http_request", return_value=b"ok"):
            with self.assertRaises(preview_pr.PreviewError):
                preview_pr.reconcile(github, infra, 123)
        self.assertEqual(applied, [])
        self.assertIn("incomplete", github.comment.call_args.args[1])
        self.assertNotIn(preview_pr.RECOVERY_MARKER, github.comment.call_args.args[1])

    def test_state_write_failure_sets_a_persistent_recovery_block(self):
        github, infra = services()
        github.current.return_value = preview_pr.Current("deploy", "feature/test", "a" * 40)
        infra.apply.side_effect = preview.StateRecoveryError("private-recovery-path")
        with self.assertRaises(preview_pr.PreviewError):
            preview_pr.reconcile(github, infra, 123)
        self.assertIn(preview_pr.RECOVERY_MARKER, github.comment.call_args_list[0].args[1])
        self.assertIn(preview_pr.RECOVERY_MARKER, github.comment.call_args.args[1])
        self.assertNotIn("private-recovery-path", str(github.comment.call_args))
        github.recovery_required.return_value = True
        infra.reset_mock()
        with self.assertRaises(preview_pr.PreviewError):
            preview_pr.reconcile(github, infra, 123)
        infra.apply.assert_not_called()
        infra.destroy.assert_not_called()

    def test_failed_prewrite_barrier_never_starts_mutation(self):
        github, infra = services()
        github.current.return_value = preview_pr.Current("deploy", "feature/test", "a" * 40)
        github.comment.side_effect = preview_pr.PreviewError("comment API unavailable")
        with self.assertRaises(preview_pr.PreviewError):
            preview_pr.reconcile(github, infra, 123)
        infra.apply.assert_not_called()
        infra.destroy.assert_not_called()

    def test_interruption_or_failed_recovery_comment_leaves_the_prewrite_barrier(self):
        for error in (KeyboardInterrupt(), preview.StateRecoveryError("private-state")):
            github, infra = services()
            github.current.return_value = preview_pr.Current("deploy", "feature/test", "a" * 40)
            saved = []

            def comment(number, body):
                if saved:
                    raise preview_pr.PreviewError("comment API unavailable")
                saved.append(body)

            github.comment.side_effect = comment
            github.recovery_required.side_effect = lambda number: bool(saved and preview_pr.RECOVERY_MARKER in saved[0])
            infra.apply.side_effect = error
            with self.subTest(error=type(error).__name__):
                with self.assertRaises((KeyboardInterrupt, preview_pr.PreviewError)):
                    preview_pr.reconcile(github, infra, 123)
                self.assertIn(preview_pr.RECOVERY_MARKER, saved[0])
                infra.reset_mock()
                with self.assertRaises(preview_pr.PreviewError):
                    preview_pr.reconcile(github, infra, 123)
                infra.apply.assert_not_called()
                infra.destroy.assert_not_called()


if __name__ == "__main__":
    unittest.main()
