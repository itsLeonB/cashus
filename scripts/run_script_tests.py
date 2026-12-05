"""Run offline script tests: fast fixtures or required native OpenTofu checks."""

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import unittest


NATIVE_TESTS = (
    "test_preview_guard_recovery.",
    "test_preview_safety.PreviewSafetyCLITest.test_hcl_passphrase_is_literal_even_with_template_markers",
)


def test_cases(tests):
    for test in tests:
        if isinstance(test, unittest.TestSuite):
            yield from test_cases(test)
        else:
            yield test


def suite(group):
    loader = unittest.TestLoader()
    tests = loader.discover(str(Path(__file__).parent), pattern="test_*.py")
    if loader.errors:
        raise ImportError("\n".join(loader.errors))
    return unittest.TestSuite(test for test in test_cases(tests)
                              if test.id().startswith(NATIVE_TESTS) == (group == "native"))


def require_native_tool():
    binary = shutil.which(os.environ.get("TOFU", "tofu"))
    if binary:
        result = subprocess.run([binary, "version", "-json"], capture_output=True, text=True, timeout=10)
        if result.returncode == 0 and json.loads(result.stdout).get("terraform_version") == "1.12.12":
            os.environ["TOFU"] = str(Path(binary).resolve())
            return
    raise RuntimeError("OpenTofu 1.12.12 is required for native tests; prepare it and set TOFU to its path.")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("group", choices=("fast", "native"))
    args = parser.parse_args(argv)
    if args.group == "native":
        try:
            require_native_tool()
        except (RuntimeError, OSError, ValueError, TypeError, AttributeError, subprocess.SubprocessError):
            print("OpenTofu 1.12.12 is required for native tests; prepare it and set TOFU to its path.", file=sys.stderr)
            return 1
    try:
        tests = suite(args.group)
    except ImportError as error:
        print(f"Script test discovery failed:\n{error}", file=sys.stderr)
        return 1
    result = unittest.TextTestRunner(verbosity=2).run(tests)
    return 0 if result.wasSuccessful() and not result.skipped else 1


if __name__ == "__main__":
    sys.exit(main())
