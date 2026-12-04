"""Native OpenTofu checks with encrypted local state and no cloud services."""

from pathlib import Path
import json
import os
import shutil
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import preview
import test_preview_safety


class GuardRecoveryTest(unittest.TestCase):
    def test_rearmed_guard_preserves_data_and_runs_before_each_database_retry(self):
        binary = shutil.which(os.environ.get("TOFU", "tofu"))
        if not binary:
            self.skipTest("OpenTofu is required for the native recovery check")
        with tempfile.TemporaryDirectory() as cache:
            for endpoint_present in (True, False):
                with self.subTest(endpoint_present=endpoint_present):
                    self.check_retry(binary, endpoint_present, cache)

    def check_retry(self, binary, endpoint_present, cache):
        fixture = test_preview_safety.PreviewSafetyCLITest()
        with fixture.cli() as (root, env, _):
            module = root / "infra/preview"
            (module / ".terraform.lock.hcl").write_text("")
            (module / "versions.tf").write_text('''terraform {
  required_version = "= 1.12.12"
  backend "local" {}
  encryption {
    key_provider "pbkdf2" "preview" {}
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
            dependency = "endpoint" if endpoint_present else "branch"
            branch = {"input": "keep-db"}
            endpoint = {"input": "keep-endpoint", "depends_on": ["terraform_data.branch"]}
            (endpoint if endpoint_present else branch)["provisioner"] = [{"local-exec": {"when": "destroy", "command": "exit 1"}}]
            resources = {"branch": branch,
                         "database_guard": {"input": {"pr": 123}, "depends_on": ["terraform_data." + dependency],
                                            "provisioner": [{"local-exec": {"when": "destroy", "command": "echo closure-checked"}}]},
                         "workload": {"depends_on": ["terraform_data.database_guard"]}}
            if endpoint_present:
                resources["endpoint"] = endpoint
            (module / "main.tf.json").write_text(json.dumps({"resource": {"terraform_data": resources}}))
            native_env = {key: value for key, value in env.items() if not key.startswith("TF_")}
            native_env["TF_ENCRYPTION"] = 'key_provider "pbkdf2" "preview" { passphrase = ' + json.dumps(env["CASHUS_PREVIEW_STATE_KEY"]) + ' }'

            def native(*arguments, expect=0):
                result = subprocess.run([binary, "-chdir=" + str(module), *arguments], env=native_env,
                                        text=True, capture_output=True, timeout=30)
                self.assertEqual(result.returncode, expect, result.stderr[-2000:])
                return result.stdout

            native("init", "-input=false")
            native("apply", "-auto-approve", "-input=false")
            native("destroy", "-auto-approve", "-input=false", expect=1)
            remaining = json.loads(native("show", "-json"))["values"]["root_module"]["resources"]
            before = {resource["address"]: resource["values"]["id"] for resource in remaining}
            self.assertNotIn("terraform_data.database_guard", before)
            guard_resources = {"neon_branch.preview": {"values": {
                "project_id": "fixture-project", "name": "cashus-pr-123", "parent_id": "fixture-parent"}}}
            if endpoint_present:
                guard_resources["neon_endpoint.preview"] = {"values": {
                    "project_id": "fixture-project", "type": "read_write", "autoscaling_limit_min_cu": 0.25}}
            original = preview.run_tofu

            def local_adapter(binary, recovery_module, arguments, process_env, recovery_dir=None):
                if arguments[0] == "init":
                    path = Path(recovery_module) / "guard.tf.json"
                    generated = json.loads(path.read_text())
                    guard = generated["resource"]["terraform_data"]["database_guard"]
                    self.assertEqual(guard["depends_on"], ["neon_" + dependency + ".preview"])
                    schema_module = root / "schema-validation"
                    schema_module.mkdir()
                    shutil.copyfile(path, schema_module / "guard.tf.json")
                    for name in ("versions.tf", ".terraform.lock.hcl"):
                        shutil.copyfile(test_preview_safety.ROOT / "infra/preview" / name, schema_module / name)
                    schema_env = dict(native_env, TF_DATA_DIR=str(schema_module / "data"), TF_PLUGIN_CACHE_DIR=cache)
                    for command in (("init", "-backend=false", "-input=false", "-lockfile=readonly"), ("validate", "-no-color")):
                        result = subprocess.run([binary, "-chdir=" + str(schema_module), *command], env=schema_env,
                                                text=True, capture_output=True, timeout=120)
                        self.assertEqual(result.returncode, 0, result.stderr[-2000:])
                    # Replace only the cloud storage adapter; keep the generated guard and its dependency.
                    generated["resource"].pop("neon_branch")
                    generated["resource"].pop("neon_endpoint", None)
                    generated["resource"]["terraform_data"]["branch"] = {"input": "keep-db"}
                    if endpoint_present:
                        generated["resource"]["terraform_data"]["endpoint"] = {
                            "input": "keep-endpoint", "depends_on": ["terraform_data.branch"]}
                    guard["depends_on"] = ["terraform_data." + dependency]
                    path.write_text(json.dumps(generated))
                    backend = Path(next(arg.split("=", 1)[1] for arg in arguments if arg.startswith("-backend-config=")))
                    self.assertEqual(json.loads(backend.read_text())["key"], "previews/pr-123/terraform.tfstate")
                    backend.write_text(json.dumps({"path": str(module / "terraform.tfstate")}))
                return original(binary, recovery_module, arguments, process_env, recovery_dir)

            config = preview.load_config(root / "config.json")
            args = SimpleNamespace(command="arm-database-guard", pr=123, confirm_pr=123, redeploy=False,
                                   branch=None, requested_sha=None, guard_resources=guard_resources)
            env["TOFU"] = binary
            with patch.dict(os.environ, env), patch.object(preview, "__file__", str(root / "scripts/preview.py")), \
                    patch.object(preview, "run_tofu", side_effect=local_adapter):
                preview.lifecycle(args, config, "http://127.0.0.1:9", "fixture-key", guard=lambda prior: None, quiet=True)
            after = {resource["address"]: resource["values"] for resource in
                     json.loads(native("show", "-json"))["values"]["root_module"]["resources"]}
            self.assertEqual(set(after), set(before) | {"terraform_data.database_guard"})
            self.assertTrue(all(after[address]["id"] == identifier for address, identifier in before.items()))
            self.assertEqual(after["terraform_data.database_guard"]["input"]["pr"], 123)
            graph = native("graph", "-type=plan-destroy")
            self.assertIn(f'"[root] terraform_data.{dependency} (destroy)" -> "[root] terraform_data.database_guard (destroy)"', graph)
            self.assertIn("closure-checked", native("destroy", "-auto-approve", "-input=false", expect=1))


if __name__ == "__main__":
    unittest.main()
