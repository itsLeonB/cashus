"""Exercise shared tool installers without downloading or installing tools."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class SetupToolsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="tool setup ")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "scripts").mkdir()
        shutil.copy(ROOT / "scripts/setup-tools.sh", self.root / "scripts/setup-tools.sh")
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.env = {**os.environ, "PATH": str(self.bin) + os.pathsep + os.environ["PATH"]}

    def test_go_tools_install_into_the_repository_bin_directory(self):
        record = self.root / "commands.jsonl"
        go = self.bin / "go"
        go.write_text(f'''#!{sys.executable}
import json, os, sys
with open({str(record)!r}, 'a') as output:
    output.write(json.dumps([sys.argv[1:], os.environ.get('GOBIN')]) + '\\n')
''')
        go.chmod(0o755)
        result = subprocess.run(["sh", "scripts/setup-tools.sh", "go"], cwd=self.root,
                                env=self.env, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        commands = [json.loads(line) for line in record.read_text().splitlines()]
        self.assertEqual(commands, [
            [["-C", str(self.root / "backend"), "install", "github.com/golangci/golangci-lint/v2/cmd/golangci-lint@latest"], str(self.root / ".tools/bin")],
            [["-C", str(self.root / "backend"), "install", "github.com/securego/gosec/v2/cmd/gosec@latest"], str(self.root / ".tools/bin")],
        ])

    def test_opentofu_checksum_failure_does_not_install_a_binary(self):
        curl = self.bin / "curl"
        curl.write_text(f'''#!{sys.executable}
from pathlib import Path
import sys
Path(sys.argv[sys.argv.index('--output') + 1]).write_bytes(b'invalid release archive')
''')
        curl.chmod(0o755)
        uname = self.bin / "uname"
        uname.write_text('#!/bin/sh\ncase "$1" in -s) echo Linux ;; -m) echo x86_64 ;; esac\n')
        uname.chmod(0o755)
        result = subprocess.run(["sh", "scripts/setup-tools.sh", "preview"], cwd=self.root,
                                env=self.env, capture_output=True, text=True, timeout=15)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.root / ".tools/bin/tofu").exists())

    def test_unsupported_platform_accepts_only_a_working_pinned_manual_binary(self):
        uname = self.bin / "uname"
        uname.write_text('#!/bin/sh\ncase "$1" in -s) echo Darwin ;; -m) echo arm64 ;; esac\n')
        uname.chmod(0o755)
        directory = self.root / ".tools/bin"
        directory.mkdir(parents=True)
        tofu = directory / "tofu"
        for output, code, expected in (("OpenTofu v1.12.12", 0, 0),
                                       ("OpenTofu v1.12.13", 0, 1),
                                       ("OpenTofu v1.12.12", 1, 1)):
            with self.subTest(output=output, code=code):
                tofu.write_text(f"#!/bin/sh\necho '{output}'\nexit {code}\n")
                tofu.chmod(0o755)
                before = tofu.read_bytes()
                result = subprocess.run(["sh", "scripts/setup-tools.sh", "preview"], cwd=self.root,
                                        env=self.env, capture_output=True, text=True, timeout=15)
                self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
                self.assertEqual(tofu.read_bytes(), before)
        tofu.unlink()
        result = subprocess.run(["sh", "scripts/setup-tools.sh", "preview"], cwd=self.root,
                                env=self.env, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 1)
        self.assertIn("install the pinned release", result.stderr)

    def test_setup_tools_uses_the_same_installers_as_ci(self):
        result = subprocess.run(["make", "-n", "setup-tools"], cwd=ROOT,
                                capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        for command in ("scripts/python.sh --setup", "scripts/setup-tools.sh go",
                        "scripts/setup-tools.sh preview", "bun install --frozen-lockfile"):
            self.assertIn(command, result.stdout)


if __name__ == "__main__":
    unittest.main()
