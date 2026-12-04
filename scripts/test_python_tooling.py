"""Test the supported Python command at its process boundary."""

import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class PythonToolingTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "scripts").mkdir()
        shutil.copy(ROOT / "scripts/python.sh", self.root / "scripts/python.sh")
        for name in (".uv-version", ".python-version"):
            shutil.copy(ROOT / name, self.root / name)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        for name in ("dirname", "tr"):
            (self.bin / name).symlink_to(shutil.which(name))

    def run_python(self, **env):
        return subprocess.run(
            ["/bin/sh", str(self.root / "scripts/python.sh"), "-c", "print('ran Python')"],
            env={**os.environ, "PATH": str(self.bin), **env},
            capture_output=True, text=True, timeout=15)

    def test_missing_uv_fails_with_setup_command(self):
        result = self.run_python()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("uv is missing; run make setup-python", result.stderr)
        self.assertNotIn("ran Python", result.stdout)

    def test_incompatible_uv_is_rejected_before_running_python(self):
        binary = self.bin / "uv"
        binary.write_text("#!/bin/sh\necho 'uv 0.0.0'\n")
        binary.chmod(0o755)
        result = self.run_python()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Expected uv", result.stderr)
        self.assertIn("make setup-python", result.stderr)
        self.assertNotIn("ran Python", result.stdout)

    def test_missing_managed_python_fails_without_downloading_or_using_host(self):
        uv = ROOT / ".tools/bin/uv"
        if not uv.exists():
            uv = Path(shutil.which("uv"))
        (self.bin / "uv").symlink_to(uv)
        result = self.run_python(UV_PYTHON_INSTALL_DIR=str(self.root / "empty-runtimes"),
                                 UV_PYTHON_DOWNLOADS="automatic")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("is missing; run make setup-python while online", result.stderr)
        self.assertNotIn("Downloading", result.stderr)
        self.assertNotIn("ran Python", result.stdout)

    def test_preview_lifecycle_hooks_use_the_supported_command(self):
        source = (ROOT / "infra/preview/main.tf").read_text()
        hooks = re.findall(r'interpreter\s*=\s*(\[[^\n]+\])', source)
        self.assertEqual(len(hooks), 6)
        for hook in hooks:
            with self.subTest(hook=hook):
                command = [part.replace("${path.module}", str(ROOT / "infra/preview"))
                           for part in json.loads(hook)]
                self.assertEqual(Path(command[1]).resolve(), ROOT / "scripts/python.sh")
                result = subprocess.run([*command, "--help"], cwd="/tmp",
                                        capture_output=True, text=True, timeout=15)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("usage:", result.stdout)

    def test_preview_action_shell_resolves_on_path_and_runs_pinned_python(self):
        action = (ROOT / ".github/actions/setup-preview/action.yml").read_text()
        shell = shlex.split(re.search(r"shell: (.+\{0\})", action).group(1))
        # The runner resolves custom shell executables on PATH, not from the checkout.
        self.assertTrue(Path(shell[0]).is_absolute() or "/" not in shell[0], shell[0])
        self.assertIsNotNone(shutil.which(shell[0]))
        script = self.root / "action-step.py"
        script.write_text("import sys; print('.'.join(map(str, sys.version_info[:3])))\n")
        result = subprocess.run([part.replace("{0}", str(script)) for part in shell],
                                cwd=ROOT, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "3.12.13")

    def test_make_ignores_an_incompatible_python_override(self):
        result = subprocess.run(["make", "check-python", "PYTHON=/missing/python"],
                                cwd=ROOT, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("3.12.13", result.stdout)
        self.assertIn("OpenSSL", result.stdout)

    def test_conflicting_host_python_cannot_change_the_selected_runtime(self):
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / "python3"
            binary.write_text("#!/bin/sh\necho 'incompatible host Python' >&2\nexit 91\n")
            binary.chmod(0o755)
            result = subprocess.run(
                ["sh", str(ROOT / "scripts/python.sh"), "-c",
                 "import json,ssl,sys; ssl.create_default_context(); "
                 "print(json.dumps([list(sys.version_info[:3]), ssl.OPENSSL_VERSION]))"],
                cwd=directory, env={**os.environ, "PATH": directory + os.pathsep + os.environ["PATH"],
                                    "UV_PYTHON": "/missing/python", "UV_PYTHON_DOWNLOADS": "never"},
                capture_output=True, text=True, timeout=15)
            self.assertEqual(result.returncode, 0, result.stderr)
            version, tls = json.loads(result.stdout)
            self.assertEqual(version, [3, 12, 13])
            self.assertTrue(tls.startswith("OpenSSL "), tls)


if __name__ == "__main__":
    unittest.main()
