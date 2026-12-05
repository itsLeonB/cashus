"""Command recovery checks with encrypted native state and no cloud services."""

from pathlib import Path
import copy
import json
import os
import shlex
import shutil
import subprocess
import sys
import unittest
from unittest.mock import patch

import preview
import preview_pr
import test_preview_pr


class GuardRecoveryTest(unittest.TestCase):
    def test_rearmed_guard_preserves_data_and_runs_before_each_database_retry(self):
        binary = shutil.which(os.environ.get("TOFU", "tofu"))
        self.assertIsNotNone(binary, "OpenTofu 1.12.12 is required; set TOFU to the pinned binary")
        for endpoint_present in (True, False):
            for entrypoint in ("manual", "automated"):
                with self.subTest(endpoint_present=endpoint_present, entrypoint=entrypoint):
                    self.check_retry(binary, endpoint_present, entrypoint)

    def check_retry(self, binary, endpoint_present, entrypoint):
        commands = test_preview_pr.PRCommandTest()
        scripts = str(Path(preview_pr.__file__).resolve().parent)
        with commands.command_fixture() as (root, fixture, api):
            os.environ["TOFU"] = binary
            os.environ["PYTHONPATH"] = scripts
            module = root / "infra/preview"
            state_path = root / "state/previews/pr-123/terraform.tfstate"
            state_path.parent.mkdir(parents=True)
            api.state_bytes = state_path.read_bytes
            pull_path, events, allow_delete = root / "pull.json", root / "events", root / "allow-delete"
            pull_path.write_text(json.dumps(api.pull))
            (module / ".terraform.lock.hcl").write_text("")
            (module / "versions.tf").write_text('''terraform {
  required_version = "= 1.12.12"
  backend "local" {}
  encryption {
    key_provider "pbkdf2" "preview" {
      iterations = 200000
    }
    method "aes_gcm" "preview" { keys = key_provider.pbkdf2.preview }
    state {
      method = method.aes_gcm.preview
      enforced = true
    }
    plan {
      method = method.aes_gcm.preview
      enforced = true
    }
  }
}
''')

            def python_command(source):
                return shlex.join([sys.executable, "-c", source])

            # Exercise the real in-apply command too; only its GitHub API reads use a fixture.
            closed_check = python_command(
                "import json, sys; from pathlib import Path; from unittest.mock import patch; import preview_pr; "
                f"Path({str(events)!r}).open('a').write('closure-check\\n'); "
                f"reply=json.loads(Path({str(pull_path)!r}).read_text()); "
                "patch.object(preview_pr.GitHub, 'api', return_value=reply).start(); "
                "sys.argv=['preview_pr.py', 'internal-closed-check']; sys.exit(preview_pr.main())")
            delete_database = python_command(
                "import sys; from pathlib import Path; "
                f"events=Path({str(events)!r}); events.open('a').write('database-attempt\\n'); "
                f"allowed=Path({str(allow_delete)!r}).exists(); "
                "events.open('a').write('database-deleted\\n' if allowed else 'database-retained\\n'); "
                "sys.exit(0 if allowed else 1)")
            dependency = "endpoint" if endpoint_present else "branch"
            branch = {"input": {"project_id": "neon-project", "name": "cashus-pr-123", "parent_id": "production"}}
            endpoint = {"input": {"project_id": "neon-project", "branch_id": "${terraform_data.branch.id}",
                                   "type": "read_write", "autoscaling_limit_min_cu": 0.25},
                        "depends_on": ["terraform_data.branch"]}
            (endpoint if endpoint_present else branch)["provisioner"] = [{
                "local-exec": {"when": "destroy", "command": delete_database}}]
            resources = {"branch": branch, "database_guard": {
                "input": {"pr": 123}, "depends_on": ["terraform_data." + dependency],
                "provisioner": [{"local-exec": {"when": "destroy", "command": closed_check,
                                                 "environment": {"PREVIEW_PR_NUMBER": "${self.input.pr}"}}}]}}
            if endpoint_present:
                resources["endpoint"] = endpoint
            (module / "main.tf.json").write_text(json.dumps({"resource": {"terraform_data": resources}}))
            native_env = {key: value for key, value in os.environ.items() if not key.startswith("TF_")}
            native_env["TF_ENCRYPTION"] = 'key_provider "pbkdf2" "preview" { passphrase = ' + json.dumps(os.environ["CASHUS_PREVIEW_STATE_KEY"]) + ' }'

            def native(*arguments):
                result = subprocess.run([binary, "-chdir=" + str(module), *arguments], env=native_env,
                                        text=True, capture_output=True, timeout=30)
                self.assertEqual(result.returncode, 0, result.stderr[-1500:])
                return result.stdout

            def native_resources():
                return {resource["address"]: resource["values"] for resource in
                        json.loads(native("show", "-json")).get("values", {}).get("root_module", {}).get("resources", [])}

            def encrypted(path):
                envelope = json.loads(path.read_bytes())
                self.assertTrue(envelope["encrypted_data"])
                self.assertTrue(envelope["encryption_version"])
                self.assertNotIn("resources", envelope)
                return path.read_bytes()

            native("init", "-input=false", "-backend-config=path=" + str(state_path))
            native("apply", "-auto-approve", "-input=false")
            initial = native_resources()
            self.assertIn("terraform_data.branch", initial)
            initial_bytes = encrypted(state_path)
            lineage = json.loads(initial_bytes)["lineage"]
            repaired = []
            operations = []
            reopen_on_destroy = False
            original = preview.run_tofu

            def cloud_addresses(value):
                """Map only the local storage stand-ins to their cloud API schema."""
                if isinstance(value, list):
                    return [cloud_addresses(item) for item in value]
                if not isinstance(value, dict):
                    return value
                value = {key: cloud_addresses(item) for key, item in value.items()}
                address = value.get("address")
                if address in ("terraform_data.branch", "terraform_data.endpoint"):
                    kind = "neon_branch" if address.endswith("branch") else "neon_endpoint"
                    value.update(address=kind + ".preview", type=kind)
                    if "values" in value:
                        saved = value["values"]
                        value["values"] = {"id": saved["id"], **saved["input"]}
                return value

            def local_adapter(binary, selected_module, arguments, env, recovery_dir=None):
                nonlocal reopen_on_destroy
                selected_module = Path(selected_module)
                arming = selected_module.name == "guard-recovery"
                operations.append((arguments[0], arming))
                if arguments[0] == "init":
                    if arming:
                        path = selected_module / "guard.tf.json"
                        generated = json.loads(path.read_text())
                        guard = generated["resource"]["terraform_data"]["database_guard"]
                        self.assertEqual(guard["depends_on"], ["neon_" + dependency + ".preview"])
                        # Substitute built-in storage only; preserve the generated guard and dependency.
                        self.assertEqual("neon_endpoint" in generated["resource"], endpoint_present)
                        branch_config = generated["resource"].pop("neon_branch")["preview"]
                        endpoint_config = generated["resource"].pop("neon_endpoint", {}).get("preview")
                        local = generated["resource"]["terraform_data"]
                        local["branch"] = {"input": branch_config}
                        if endpoint_config is not None:
                            endpoint_config["branch_id"] = endpoint_config["branch_id"].replace("neon_branch.preview.id", "terraform_data.branch.id")
                            local["endpoint"] = {"input": endpoint_config, "depends_on": ["terraform_data.branch"]}
                        guard["depends_on"] = ["terraform_data." + dependency]
                        path.write_text(json.dumps(generated))
                    backend = Path(next(arg.split("=", 1)[1] for arg in arguments if arg.startswith("-backend-config=")))
                    settings = json.loads(backend.read_text())
                    self.assertEqual(settings["key"], "previews/pr-123/terraform.tfstate")
                    self.assertEqual(settings["bucket"], api.config["state_bucket"])
                    self.assertTrue(settings["use_lockfile"])
                    backend.write_text(json.dumps({"path": str(state_path)}))
                if arguments[0] == "show" and len(arguments) > 2:
                    encrypted(Path(arguments[-1]))
                if arguments[0] == "apply" and not arming and reopen_on_destroy:
                    # Change GitHub after the outer guard, while the native lock protects the saved plan.
                    reopen_on_destroy = False
                    api.pull = test_preview_pr.pull()
                    pull_path.write_text(json.dumps(api.pull))
                state_before = state_path.read_bytes()
                result = original(binary, selected_module, arguments, env, recovery_dir)
                if arguments[0] == "init":
                    self.assertTrue(state_path.read_bytes() == state_before, "Native init changed the retained state")
                if arguments[0] == "apply" and arming:
                    after = native_resources()
                    repaired.append(copy.deepcopy(after))
                    self.assertEqual(set(after), set(initial))
                    for address, value in initial.items():
                        if address != "terraform_data.database_guard":
                            self.assertEqual(after[address], value, "Guard repair changed retained database data")
                    self.assertNotEqual(after["terraform_data.database_guard"]["id"], initial["terraform_data.database_guard"]["id"])
                    self.assertEqual(json.loads(encrypted(state_path))["lineage"], lineage)
                if arguments[0] == "show":
                    return json.dumps(cloud_addresses(json.loads(result)))
                return result

            with patch.object(preview, "run_tofu", side_effect=local_adapter):
                manual = ("destroy", "--pr", "123", "--confirm-pr", "123")
                automated = ("reconcile", "--pr", "123", "--cleanup-only")
                first_module = preview if entrypoint == "manual" else preview_pr
                first_args = manual if entrypoint == "manual" else automated
                result, _, error = commands.command(root, *first_args, module=first_module)
                self.assertEqual(result, 1, (error, operations, sorted(native_resources()), events.read_text() if events.exists() else "no-events"))
                remaining = native_resources()
                self.assertNotIn("terraform_data.database_guard", remaining)
                for address, value in remaining.items():
                    self.assertEqual(value, initial[address])
                self.assertEqual(events.read_text().splitlines(), ["closure-check", "database-attempt", "database-retained"])
                self.assertNotEqual(encrypted(state_path), initial_bytes)
                if entrypoint == "automated":
                    self.assertNotIn(preview_pr.RECOVERY_MARKER, api.comment["body"])

                # A manual retry must not delete a database whose saved closure guard is gone.
                before = state_path.read_bytes()
                result, _, error = commands.command(root, *manual, module=preview)
                self.assertEqual(result, 1)
                self.assertIn("#retry-a-partial-cleanup", error)
                self.assertTrue(state_path.read_bytes() == before, "Refused manual retry changed the state")
                self.assertEqual(events.read_text().count("database-attempt"), 1)

                # The documented automated recovery repairs metadata, then safely aborts on reopen.
                reopen_on_destroy = True
                result, _, error = commands.command(root, *automated)
                self.assertEqual(result, 0, error)
                self.assertEqual(len(repaired), 1)
                self.assertEqual(native_resources(), repaired[-1])
                self.assertEqual(events.read_text().count("database-attempt"), 1)
                self.assertEqual(events.read_text().count("closure-check"), 2)
                self.assertIn("reopened", api.comment["body"])
                self.assertNotIn(preview_pr.RECOVERY_MARKER, api.comment["body"])
                self.assertEqual(api.receipts, [])
                self.assertTrue(api.backups)

                # Close again and resolve the provider failure; only a fresh guarded retry may delete data.
                api.pull = test_preview_pr.pull(state="closed", head={"repo": None})
                pull_path.write_text(json.dumps(api.pull))
                allow_delete.touch()
                result, _, error = commands.command(root, *automated)
                self.assertEqual(result, 0, error)
                self.assertEqual(native_resources(), {})
                self.assertEqual(events.read_text().splitlines(), ["closure-check", "database-attempt", "database-retained",
                    "closure-check", "closure-check", "database-attempt", "database-deleted"])
                self.assertEqual(len(api.receipts), 1)
                self.assertIn("cleanup finished", api.comment["body"])
                self.assertNotIn(preview_pr.RECOVERY_MARKER, api.comment["body"])
                self.assertEqual(json.loads(encrypted(state_path))["lineage"], lineage)
                self.assertTrue(all(json.loads(data).get("encrypted_data") for data in api.backups.values()))
                self.assertTrue(all(json.loads(data)["lineage"] == lineage for data in api.backups.values()))


if __name__ == "__main__":
    unittest.main()
