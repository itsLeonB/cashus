"""Check generated guard modules with providers initialized by make test-preview."""

import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

import preview


def main(binary):
    source = Path(__file__).resolve().parent.parent / "infra/preview"
    with tempfile.TemporaryDirectory() as directory:
        module = Path(directory)
        for name in ("versions.tf", ".terraform.lock.hcl"):
            shutil.copyfile(source / name, module / name)
        for endpoint_present in (True, False):
            resources = {"neon_branch.preview": {"values": {
                "project_id": "fixture-project", "name": "cashus-pr-123", "parent_id": "fixture-parent"}}}
            if endpoint_present:
                resources["neon_endpoint.preview"] = {"values": {
                    "project_id": "fixture-project", "type": "read_write", "autoscaling_limit_min_cu": 0.25}}
            configuration, _ = preview.database_guard_configuration(123, resources)
            (module / "guard.tf.json").write_text(json.dumps(configuration))
            subprocess.run([binary, "-chdir=" + str(module), "validate", "-no-color"], check=True)


if __name__ == "__main__":
    main(sys.argv[1])
