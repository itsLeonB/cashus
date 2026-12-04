#!/usr/bin/env python3
"""One changed-path policy for local checks, Git hooks, and CI."""

import argparse
from contextlib import suppress
import fnmatch
import hashlib
import json
import os
from pathlib import Path
import signal
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
SCOPES = {"backend", "frontend", "scripts", "preview"}
ZERO = "0" * 40


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT).decode().strip()


def names(*args):
    output = subprocess.check_output(["git", *args], cwd=ROOT)
    return set(os.fsdecode(name) for name in output.split(b"\0") if name)


def diff(base, head):
    # Disabling rename detection includes both old and new paths, including cross-scope moves.
    return names("diff", "--no-renames", "--name-only", "-z", base, head)


def changes(args):
    if args.all:
        return None
    if args.ci:
        event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text())
        base = event.get("pull_request", {}).get("base", {}).get("sha") or event.get("before")
        if not base or set(base) == {"0"}:
            return None
        try:
            return diff(git("merge-base", base, args.head), args.head)
        except subprocess.CalledProcessError:
            return None
    if args.pre_push:
        paths = set()
        all_checks = False
        args.pushes_commits = False
        for line in sys.stdin:
            fields = line.split()
            if len(fields) != 4:
                raise ValueError("invalid pre-push input: expected four fields")
            _, local, _, remote = fields
            if local == ZERO:
                continue
            args.pushes_commits = True
            if git("rev-parse", local + "^{commit}") != git("rev-parse", "HEAD"):
                raise ValueError("pre-push must check the current HEAD; check out the pushed commit first")
            if git("status", "--porcelain"):
                raise ValueError("pre-push requires a clean worktree so checks match the pushed commit")
            if remote == ZERO:
                all_checks = True
                continue
            try:
                paths.update(diff(remote, local))
            except subprocess.CalledProcessError:
                # A remote tip missing locally must not skip checks.
                all_checks = True
        return None if all_checks else paths
    if args.staged:
        return names("diff", "--cached", "--no-renames", "--name-only", "-z")
    if args.base:
        base = git("merge-base", args.base, args.head)
    else:
        try:
            base = git("merge-base", "origin/main", args.head)
        except subprocess.CalledProcessError:
            return None
    paths = diff(base, args.head)
    if args.head == "HEAD":
        paths.update(names("diff", "--name-only", "--no-renames", "-z", "HEAD"))
        paths.update(names("ls-files", "--others", "--exclude-standard", "-z"))
    return paths


def selected_scopes(paths, rules):
    if paths is None:
        return SCOPES
    scopes = set()
    for path in paths:
        if path.endswith(".md") or path.startswith("docs/") or path == "LICENSE":
            continue
        matched = False
        for rule in rules:
            if any(fnmatch.fnmatchcase(path, pattern) for pattern in rule["paths"]):
                scopes.update(rule["scopes"])
                matched = True
        if not matched:
            scopes.update(SCOPES)  # Unknown shared inputs fail safe.
    return scopes


def fingerprint():
    """Bind receipts to all tracked/untracked inputs, not just a possibly dirty HEAD."""
    digest = hashlib.sha256()
    for name in sorted(names("ls-files", "--cached", "--others", "--exclude-standard", "-z")):
        path = ROOT / name
        digest.update(os.fsencode(name) + b"\0")
        if path.exists():
            digest.update(str(path.lstat().st_mode).encode() + b"\0")
        if path.is_symlink():
            digest.update(os.fsencode(os.readlink(path)))
        elif path.is_file():
            digest.update(path.read_bytes())
        else:
            digest.update(b"deleted")
    return digest.hexdigest()


def missing_tools(check):
    cwd = ROOT / check.get("cwd", ".")
    missing = []
    for tool in dict.fromkeys([check["command"][0], *check.get("requires", [])]):
        if "/" in tool:
            path = cwd / tool
            available = path.is_file() and os.access(path, os.X_OK)
        else:
            available = shutil.which(tool) is not None
        if not available:
            missing.append(tool)
    return missing


def run_check(check, output_log=None):
    started = time.monotonic()
    log_saved = False
    try:
        with tempfile.TemporaryFile(mode="w+t", encoding="utf-8", errors="replace") as output:
            process = subprocess.Popen(check["command"], cwd=ROOT / check.get("cwd", "."),
                                       stdout=output, stderr=subprocess.STDOUT, start_new_session=True)
            try:
                code = process.wait(timeout=check["timeout"])
            except subprocess.TimeoutExpired:
                with suppress(ProcessLookupError):
                    os.killpg(process.pid, signal.SIGTERM)
                cleanup_deadline = time.monotonic() + 20  # DB cleanup traps can take 15 seconds.
                while time.monotonic() < cleanup_deadline:
                    process.poll()  # Reap the leader without assuming its descendants exited.
                    try:
                        os.killpg(process.pid, 0)
                    except ProcessLookupError:
                        break
                    time.sleep(0.1)
                else:
                    with suppress(ProcessLookupError):
                        os.killpg(process.pid, signal.SIGKILL)
                process.wait()
                code = 124
            if code != 0:
                if output_log:
                    try:
                        output_log.parent.mkdir(parents=True, exist_ok=True)
                        with open(output_log, "w", opener=lambda path, flags: os.open(path, flags, 0o600)) as log:
                            output.seek(0)
                            shutil.copyfileobj(output, log)
                        log_saved = True
                    except OSError as error:
                        print(f"{check['id']}: could not save check log: {error}", file=sys.stderr)
                output.seek(0)
                shutil.copyfileobj(output, sys.stdout)
    except OSError as error:
        print(f"{check['id']}: {error}", file=sys.stderr)
        code = 127
    return "passed" if code == 0 else "failed", code, round(time.monotonic() - started, 2), log_saved


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--all", action="store_true")
    source.add_argument("--ci", action="store_true", help="read the GitHub event base; missing history selects all checks")
    source.add_argument("--base")
    source.add_argument("--staged", action="store_true")
    source.add_argument("--pre-push", action="store_true")
    parser.add_argument("--head", default="HEAD")
    parser.add_argument("--phase", choices=("quick", "full"), default="full")
    parser.add_argument("--scope", choices=sorted(SCOPES), action="append")
    parser.add_argument("--check", action="append", help="limit execution to named checks in the plan")
    parser.add_argument("--plan", action="store_true", help="print the selected plan as JSON without running it")
    parser.add_argument("--github-output", help="append scope booleans for CI job selection")
    parser.add_argument("--results", help="write a verification receipt (never reused to skip hook/CI checks)")
    args = parser.parse_args()
    if sys.version_info < (3, 12):
        parser.error("Python 3.12+ is required")
    try:
        policy = json.loads((ROOT / "scripts/checks.json").read_text())
        paths = changes(args)
        scopes = selected_scopes(paths, policy["rules"])
        if args.scope:
            scopes &= set(args.scope)
        known = {check["id"] for check in policy["checks"]}
        if args.check and not set(args.check) <= known:
            raise ValueError("unknown check ID")
        checks = []
        for check in policy["checks"]:
            selected = (check["scope"] in scopes
                        and (args.phase == "full" or check["phase"] == "quick")
                        and (not args.check or check["id"] in args.check))
            checks.append({**check, "selected": selected})
        plan = {"sha": git("rev-parse", "HEAD"), "phase": args.phase,
                "paths": sorted(paths) if paths is not None else None, "checks": checks}
        if args.github_output:
            with open(args.github_output, "a") as output:
                for scope in sorted(SCOPES):
                    output.write(f"{scope}={str(scope in scopes).lower()}\n")
        if args.plan:
            print(json.dumps(plan, indent=2))
            return 0
        if args.head != "HEAD" and git("rev-parse", args.head) != plan["sha"]:
            raise ValueError("execution requires --head to match checked-out HEAD")
        if args.staged and paths & names("diff", "--name-only", "-z"):
            raise ValueError("staged files have unstaged edits; stage or stash those edits before checking")
        before = fingerprint()
        if args.pre_push and args.pushes_commits and git("status", "--porcelain"):
            raise ValueError("pre-push requires a clean worktree so checks match the pushed commit")
        receipt = {"sha": plan["sha"], "input_sha256": before, "phase": args.phase,
                   "invocation": sys.argv[1:], "paths": plan["paths"], "checks": []}
        prerequisites = {check["id"]: missing_tools(check) for check in checks if check["selected"]}
        prerequisites = {name: missing for name, missing in prerequisites.items() if missing}
        for name, missing in prerequisites.items():
            print(f"FAILED prerequisites for {name}: {', '.join(missing)}. "
                  "Run make setup-tools; see README.md for platform prerequisites.", file=sys.stderr)
        receipt["missing_prerequisites"] = prerequisites
        failed = bool(prerequisites)
        for check in checks:
            output_log = Path(str(Path(args.results).resolve()) + ".logs") / f"{check['id']}.log" if args.results else None
            log_saved = False
            if check["id"] in prerequisites:
                status, code, seconds = "failed", 127, 0
            elif check["selected"] and not prerequisites:
                status, code, seconds, log_saved = run_check(check, output_log)
            else:
                status, code, seconds = "skipped", None, 0
            if status == "failed":
                print(f"FAILED {check['id']} (exit {code}): {' '.join(check['command'])}", flush=True)
            failed |= status == "failed"
            result = {**check, "status": status, "exit_code": code, "seconds": seconds}
            if log_saved:
                result["output_log"] = str(output_log)
            receipt["checks"].append(result)
        receipt["inputs_unchanged"] = before == fingerprint() and receipt["sha"] == git("rev-parse", "HEAD")
        if not receipt["inputs_unchanged"]:
            print("FAILED inputs changed during checks; rerun affected checks", file=sys.stderr)
            failed = True
        if args.results:
            path = Path(args.results)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(receipt, indent=2) + "\n")
        return int(failed)
    except (ValueError, OSError, KeyError, subprocess.CalledProcessError) as error:
        print(f"check plan failed: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
