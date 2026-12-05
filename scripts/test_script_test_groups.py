"""Checks for offline script-test selection and required native tools."""

import contextlib
import io
import os
from pathlib import Path
import shutil
import subprocess
import sys
import unittest
from unittest.mock import patch

import run_script_tests
import test_preview_safety


class ScriptTestGroupsTest(unittest.TestCase):
    def test_fast_and_native_partition_the_full_suite_without_skips(self):
        all_ids = {test.id() for test in run_script_tests.test_cases(
            unittest.defaultTestLoader.discover(str(Path(__file__).parent), pattern="test_*.py"))}
        fast = {test.id() for test in run_script_tests.suite("fast")}
        native = {test.id() for test in run_script_tests.suite("native")}
        self.assertTrue(fast)
        self.assertTrue(native)
        self.assertFalse(fast & native)
        self.assertEqual(fast | native, all_ids)
        self.assertIn("test_preview_guard_recovery.GuardRecoveryTest.test_rearmed_guard_preserves_data_and_runs_before_each_database_retry", native)
        self.assertIn("test_preview_safety.PreviewSafetyCLITest.test_hcl_passphrase_is_literal_even_with_template_markers", native)

    def test_fast_group_does_not_require_native_tool(self):
        with patch.object(run_script_tests, "require_native_tool") as preflight, \
                patch.object(run_script_tests, "suite", return_value=unittest.TestSuite()), \
                contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(run_script_tests.main(["fast"]), 0)
        preflight.assert_not_called()

    def test_each_group_returns_failure_for_a_failing_test(self):
        class BrokenTest(unittest.TestCase):
            def runTest(self):
                self.fail("deliberate group failure")

        for group in ("fast", "native"):
            with self.subTest(group=group), \
                    patch.object(run_script_tests, "require_native_tool"), \
                    patch.object(run_script_tests, "suite", return_value=unittest.TestSuite([BrokenTest()])), \
                    contextlib.redirect_stderr(io.StringIO()) as output:
                self.assertEqual(run_script_tests.main([group]), 1)
                self.assertIn("deliberate group failure", output.getvalue())

    def test_skipped_tests_do_not_count_as_complete_verification(self):
        class SkippedTest(unittest.TestCase):
            @unittest.skip("deliberate skip")
            def runTest(self):
                pass

        for group in ("fast", "native"):
            with self.subTest(group=group), \
                    patch.object(run_script_tests, "require_native_tool"), \
                    patch.object(run_script_tests, "suite", return_value=unittest.TestSuite([SkippedTest()])), \
                    contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(run_script_tests.main([group]), 1)

    def test_native_command_fails_clearly_when_tool_is_missing(self):
        env = dict(os.environ, TOFU="/missing/cashus-test-tofu", PYTHONDONTWRITEBYTECODE="1")
        result = subprocess.run([sys.executable, str(Path(run_script_tests.__file__)), "native"],
                                env=env, text=True, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 1)
        self.assertIn("OpenTofu 1.12.12 is required", result.stderr)
        self.assertNotIn("skipped", result.stderr)
        self.assertNotIn("Traceback", result.stderr)

    def test_each_group_rejects_native_module_import_failure(self):
        with test_preview_safety.PreviewSafetyCLITest().cli() as (root, env, _):
            runner = root / "scripts/run_script_tests.py"
            shutil.copyfile(run_script_tests.__file__, runner)
            (runner.parent / "test_preview_guard_recovery.py").write_text(
                'raise RuntimeError("deliberate native import failure")\n')
            (runner.parent / "test_preview_safety.py").write_text(
                "import unittest\nclass PreviewSafetyCLITest(unittest.TestCase):\n"
                "    def test_hcl_passphrase_is_literal_even_with_template_markers(self):\n"
                "        pass\n")
            for group in ("fast", "native"):
                with self.subTest(group=group):
                    result = subprocess.run([sys.executable, str(runner), group], env=env,
                                            text=True, capture_output=True, timeout=10)
                    self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                    self.assertIn("deliberate native import failure", result.stderr)
                    self.assertNotIn("OK", result.stderr)

    def test_native_requires_exact_pin_before_running_tests(self):
        for version in ("1.12.11", "1.12.13"):
            with self.subTest(version=version), patch.object(run_script_tests.shutil, "which", return_value="/fixture/tofu"), \
                    patch.object(run_script_tests.subprocess, "run", return_value=subprocess.CompletedProcess(
                        [], 0, '{"terraform_version":"' + version + '"}', "")), \
                    patch.object(run_script_tests, "suite") as tests, \
                    contextlib.redirect_stderr(io.StringIO()) as output:
                self.assertEqual(run_script_tests.main(["native"]), 1)
                self.assertIn("OpenTofu 1.12.12 is required", output.getvalue())
                tests.assert_not_called()


if __name__ == "__main__":
    unittest.main()
