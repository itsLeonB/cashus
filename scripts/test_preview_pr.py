"""Offline checks at the PR lifecycle and GitHub/provider API boundaries."""

import copy
from datetime import datetime, timezone
import os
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


def config():
    return {"settings": {"base_domain": "preview.example.test", "neon_project_id": "neon-project",
                         "neon_parent_branch_id": "production", "dokploy_project_id": "dokploy-project"},
            "production_application_id": "production-app", "production_environment_id": "production-env"}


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
                 b'<Contents><Key>previews/pr-123/terraform.tfstate</Key></Contents>'
                 b'<Contents><Key>production/terraform.tfstate</Key></Contents></ListBucketResult>',
                 b'<ListBucketResult><IsTruncated>false</IsTruncated>'
                 b'<Contents><Key>previews/pr-124/terraform.tfstate</Key></Contents>'
                 b'<Contents><Key>previews/pr-125/backups/one.tfstate</Key></Contents></ListBucketResult>']
        with patch.object(preview_pr, "r2_request", side_effect=pages) as request:
            self.assertEqual(preview_pr.state_numbers({}), {123, 124})
        self.assertEqual(request.call_args.kwargs["query"]["continuation-token"], "a+b/")

    def test_unknown_pagination_fails_instead_of_silently_missing_states(self):
        with patch.object(preview_pr, "r2_request", return_value=b'<ListBucketResult><IsTruncated>true</IsTruncated></ListBucketResult>'):
            with self.assertRaises(preview_pr.PreviewError):
                preview_pr.state_numbers({})


class StopAccessTest(unittest.TestCase):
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
            guard = Mock(side_effect=preview_pr.Changed)
            with self.assertRaises(preview_pr.Changed):
                infra.run("destroy", guard=guard)
            commands = [entry["command"] for entry in fixture.calls(root)]
        self.assertEqual(commands, ["init", "plan", "show"])
        guard.assert_called_once_with({})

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

    def test_reopened_pr_stops_before_database_apply(self):
        infra = preview_pr.Infrastructure(config(), 123, "proxy", "key")
        guard = Mock(side_effect=preview_pr.Changed)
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
