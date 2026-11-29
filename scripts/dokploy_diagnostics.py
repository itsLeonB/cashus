#!/usr/bin/env python3
"""Read-only Dokploy access/migrator checks and offline disposable-test payloads."""

import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from urllib.parse import urlencode, urljoin, urlsplit


def curl_quote(value):
    if any(character in value for character in "\r\n\0"):
        raise ValueError("Configuration values must be single-line strings.")
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def request_config(env):
    host = env.get("DOKPLOY_HOST", "")
    token = env.get("DOKPLOY_TOKEN", "")
    if not host or not token:
        raise ValueError("Export DOKPLOY_HOST and DOKPLOY_TOKEN first.")
    origin = urlsplit(host)
    if (origin.scheme != "https" or not origin.hostname or origin.username
            or origin.password or origin.path not in ("", "/")
            or origin.query or origin.fragment):
        raise ValueError("DOKPLOY_HOST must be an HTTPS origin without a path or credentials.")
    headers = [("x-api-key", token)]
    client_id = env.get("CF_CLIENT_ID", "")
    client_secret = env.get("CF_CLIENT_SECRET", "")
    if bool(client_id) != bool(client_secret):
        raise ValueError("Export both CF_CLIENT_ID and CF_CLIENT_SECRET, or neither.")
    if client_id:
        headers.extend([
            ("CF-Access-Client-Id", client_id),
            ("CF-Access-Client-Secret", client_secret),
        ])
    url = host.rstrip("/") + "/api/project.all"
    lines = ["url = " + curl_quote(url)]
    lines.extend("header = " + curl_quote(f"{key}: {value}") for key, value in headers)
    return url, lines


def response_summary(status, headers, body, url):
    fields = {}
    for line in headers.splitlines():
        if line.startswith("HTTP/"):
            fields = {}
        elif ":" in line:
            key, value = line.split(":", 1)
            fields[key.lower()] = value.strip()
    ray = fields.get("cf-ray", "")
    suffix = f"; request ID {ray}" if re.fullmatch(r"[a-fA-F0-9]+-[A-Za-z]+", ray) else ""
    if status in (301, 302, 303, 307, 308):
        target = urlsplit(urljoin(url, fields.get("location", "")))
        source = urlsplit(url)
        same_origin = (target.scheme, target.netloc) == (source.scheme, source.netloc)
        return False, f"HTTP {status}: redirect blocked (same origin: {same_origin}){suffix}"
    if status == 200:
        try:
            projects = json.loads(body)
        except ValueError:
            projects = None
        if isinstance(projects, list) and all(
                isinstance(project, dict) and isinstance(project.get("projectId"), str)
                for project in projects):
            return True, f"HTTP 200: Dokploy project metadata verified ({len(projects)} projects){suffix}"
        return False, f"HTTP 200: unexpected response; API access is not verified{suffix}"
    lower = body.lower()
    if "cloudflare access" in lower or "access policy" in lower:
        detail = "response indicates Cloudflare Access denial"
    elif "cf-chl-" in lower or "/cdn-cgi/challenge-platform/" in lower:
        detail = "response indicates a Cloudflare challenge"
    else:
        detail = "request failed; denial source is unconfirmed"
    return False, f"HTTP {status}: {detail}{suffix}"


class ProbeError(Exception):
    """A safe diagnostic message, never raw response or transport text."""


def get_response(env, route, query, runner):
    if route not in ("project.all", "application.one", "docker.getConfig",
                     "docker.getServiceContainersByAppName"):
        raise ValueError("Unsupported read-only route.")
    origin_url, lines = request_config(env)
    url = origin_url.removesuffix("project.all") + route
    if query:
        url += "?" + urlencode(query)
    lines[0] = "url = " + curl_quote(url)
    with tempfile.TemporaryDirectory(prefix="dokploy-check-") as directory:
        body_path = Path(directory) / "body"
        headers_path = Path(directory) / "headers"
        lines.extend([
            "output = " + curl_quote(str(body_path)),
            "dump-header = " + curl_quote(str(headers_path)),
        ])
        # Keep credentials off argv and ignore user curl settings, including redirects.
        result = runner([
            "curl", "--disable", "--globoff", "--silent", "--show-error", "--request", "GET",
            "--proto", "=https", "--max-time", "20", "--max-filesize", "1048576",
            "--config", "-", "--write-out", "%{http_code}",
        ], input="\n".join(lines) + "\n", text=True, capture_output=True, timeout=25)
        if result.returncode:
            raise ProbeError(f"curl failed (exit {result.returncode}); check connectivity, TLS, or proxy settings.")
        try:
            status = int(result.stdout.strip())
        except ValueError:
            raise ProbeError("curl returned an invalid HTTP status.") from None
        return (url, status, headers_path.read_text(errors="replace"),
                body_path.read_text(errors="replace"))


def check_access(env, runner=None):
    try:
        url, status, headers, body = get_response(env, "project.all", {}, runner or subprocess.run)
        return response_summary(status, headers, body, url)
    except ProbeError as error:
        return False, str(error)


def read_json(env, route, query, runner):
    _, status, _, body = get_response(env, route, query, runner)
    if status != 200:
        raise ProbeError(f"HTTP {status}: API read failed; process result is unknown.")
    try:
        return json.loads(body)
    except ValueError:
        raise ProbeError("Unexpected API response; process result is unknown.") from None


def inspect_object(value):
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            raise ProbeError("Invalid Docker inspect response.") from None
    if isinstance(value, list) and len(value) == 1:
        value = value[0]
    if not isinstance(value, dict):
        raise ProbeError("Invalid Docker inspect response.")
    return value


def restart_condition(policy):
    if policy is None:
        return "unset"
    if isinstance(policy, dict):
        condition = policy.get("Condition")
        if condition in ("none", "any", "on-failure"):
            return condition
    return "unknown"


def check_migrator(env, application_id, runner=None):
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,150}", application_id):
        raise ValueError("Invalid application ID.")
    runner = runner or subprocess.run
    try:
        app = read_json(env, "application.one", {"applicationId": application_id}, runner)
        if not isinstance(app, dict) or app.get("applicationId") != application_id:
            raise ProbeError("Application identity could not be verified.")
        app_name = app.get("appName")
        if not isinstance(app_name, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,150}", app_name):
            raise ProbeError("Application service name could not be verified.")
        server_id = app.get("serverId")
        if server_id is not None and (not isinstance(server_id, str)
                                     or not re.fullmatch(r"[A-Za-z0-9_-]{1,150}", server_id)):
            raise ProbeError("Application server identity could not be verified.")
        server = {"serverId": server_id} if server_id else {}
        tasks = read_json(env, "docker.getServiceContainersByAppName", {"appName": app_name, **server}, runner)
        if not isinstance(tasks, list) or not 1 <= len(tasks) <= 10:
            return False, "UNKNOWN: no bounded task history to verify process success."
        observed = []
        service_ids = set()
        for item in tasks:
            task_id = item.get("containerId")
            if not isinstance(task_id, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,150}", task_id):
                raise ProbeError("Task identity could not be verified.")
            task = inspect_object(read_json(env, "docker.getConfig", {"containerId": task_id, **server}, runner))
            task_service = task.get("ServiceID")
            if not isinstance(task_service, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,150}", task_service):
                raise ProbeError("Task service identity could not be verified.")
            service_ids.add(task_service)
            try:
                # Python 3.10 cannot parse Docker's RFC3339 nanoseconds directly.
                stamp = re.fullmatch(r"(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(?:\.(\d{1,9}))?(Z|[+-]\d{2}:\d{2})", task["CreatedAt"])
                if stamp is None:
                    raise ValueError
                created = datetime.fromisoformat(stamp[1] + stamp[3].replace("Z", "+00:00"))
                nanoseconds = int((stamp[2] or "").ljust(9, "0"))
            except (KeyError, TypeError, ValueError):
                raise ProbeError("Task creation time is unknown.") from None
            observed.append((created, nanoseconds, task))
        if len(service_ids) != 1:
            raise ProbeError("Task history crosses services; target identity is unknown.")
        service_id = service_ids.pop()
        # The image and service can share a name; inspect only the task's service ID.
        service = inspect_object(read_json(env, "docker.getConfig", {"containerId": service_id, **server}, runner))
        spec = service.get("Spec", {})
        if service.get("ID") != service_id or spec.get("Name") != app_name:
            raise ProbeError("Docker service does not match the selected application.")
        saved = restart_condition(app.get("restartPolicySwarm"))
        runtime = restart_condition(spec.get("TaskTemplate", {}).get("RestartPolicy"))
        policy = f"saved restart={saved}; runtime restart={runtime}"
        replicas = spec.get("Mode", {}).get("Replicated", {}).get("Replicas")
        if type(replicas) is int and replicas >= 0:
            policy += f"; desired replicas={replicas}"
        latest = max(observed, key=lambda item: item[:2])[2]
        state = latest.get("Status", {}).get("State")
        exit_code = latest.get("Status", {}).get("ContainerStatus", {}).get("ExitCode")
        state = state if state in ("complete", "failed", "running", "starting", "rejected", "shutdown") else "unknown"
        exit_text = str(exit_code) if type(exit_code) is int else "unknown"
        details = f"{policy}; newest observed task={state}; exit={exit_text}."
        if (type(app.get("replicas")) is not int or app["replicas"] != 1
                or type(replicas) is not int or replicas not in (0, 1)):
            return False, f"FAIL: {details} Require one configured replica and at most one runtime replica."
        if saved != "none" or runtime != "none":
            return False, f"FAIL: {details} Set both saved and runtime restart policy to none."
        if state != "complete" or type(exit_code) is not int or exit_code != 0:
            return False, f"NOT VERIFIED: {details} A done deployment is not process success."
        return True, f"PASS: {details} Deployment-attempt mapping is unverified; this is task evidence only."
    except ProbeError as error:
        return False, str(error)
    except (AttributeError, KeyError, TypeError):
        return False, "Unexpected metadata; process result is unknown."


def test_payload(application_id, result):
    if not re.fullmatch(r"[A-Za-z0-9_-]+", application_id):
        raise ValueError("Use an application ID containing letters, digits, underscores, or dashes.")
    if result not in ("success", "failure"):
        raise ValueError("Test result must be success or failure.")
    return {
        "applicationId": application_id,
        "sourceType": "docker",
        "dockerImage": "alpine:3.22",
        "command": "sleep 15" if result == "success" else "false",
        "replicas": 1,
        "modeSwarm": None,
        "restartPolicySwarm": {"Condition": "none"},
        "memoryLimit": str(128 * 1024 * 1024),
        "cpuLimit": str(250_000_000),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("check", help="Check API access without displaying project data.")
    migrator = commands.add_parser("migrator", help="Read saved/runtime restart policy and actual task exit.")
    migrator.add_argument("--application-id", required=True)
    payload = commands.add_parser("payload", help="Print test JSON only; never send it.")
    payload.add_argument("--application-id", required=True)
    payload.add_argument("--result", choices=("success", "failure"), default="success")
    args = parser.parse_args()
    try:
        if args.command == "payload":
            print(json.dumps(test_payload(args.application_id, args.result), indent=2))
            return 0
        if args.command == "migrator":
            success, message = check_migrator(os.environ, args.application_id)
        else:
            success, message = check_access(os.environ)
        print(message)
        return 0 if success else 1
    except ValueError:
        print("Invalid configuration. Check required variables, HTTPS origin, and single-line values.", file=sys.stderr)
    except (OSError, subprocess.TimeoutExpired):
        print("Access check could not finish. Check curl availability, network access, and local file access.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
