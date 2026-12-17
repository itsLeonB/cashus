#!/usr/bin/env python3
"""Trusted manual preview tooling. Run with Python 3.12+ and OpenTofu 1.12.12."""

import argparse
import base64
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import secrets
from shutil import copyfile
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse

from dokploy_diagnostics import curl_quote, inspect_object, ProbeError

DOKPLOY_VERSION = "v0.31.9"
ROUTING_BRANCH = "cashus-preview-alias/routing"

PUBLIC_RUNTIME = frozenset("""
APP_ENV APP_PORT APP_TIMEOUT APP_BUCKET_NAME_EXPENSE_BILL APP_BUCKET_NAME_TRANSFER_METHODS
AUTH_TOKEN_DURATION AUTH_REFRESH_TOKEN_DURATION AUTH_ISSUER AUTH_HASH_COST AUTH_STATE_STORE
ADMIN_AUTH_TOKEN_DURATION ADMIN_AUTH_ISSUER
DB_MAX_OPEN_CONNS DB_MAX_IDLE_CONNS DB_CONN_MAX_LIFETIME DB_SSL_MODE DB_SSL_ROOT_CERT
MIGRATE_CONNECT_TIMEOUT MIGRATE_LOCK_TIMEOUT MIGRATE_STATEMENT_TIMEOUT MIGRATE_TIMEOUT
MAIL_SENDER_MAIL MAIL_SENDER_NAME OAUTH_GOOGLE_CLIENT_ID
LLM_BASE_URL LLM_MODEL LANGFUSE_BASE_URL LANGFUSE_PUBLIC_KEY
PUSH_VAPID_PUBLIC_KEY PUSH_VAPID_SUBJECT NATS_STATE_STORE_BUCKET
FLAG_SUBSCRIPTION_PURCHASE_ENABLED PAYMENT_GATEWAY PAYMENT_ENV OTEL_ENABLED
OTEL_EXPORTER_OTLP_ENDPOINT OTEL_EXPORTER_OTLP_PROTOCOL OTEL_GO_X_CARDINALITY_LIMIT
OTEL_LOGS_EXPORTER OTEL_METRICS_EXPORTER OTEL_TRACES_EXPORTER
""".split())
PUBLIC_FRONTEND = frozenset("""
VITE_APP_ENV VITE_SUPPORT_EMAIL VITE_TURNSTILE_SITE_KEY VITE_FLAGSMITH_ENVIRONMENT_ID
VITE_FARO_COLLECTOR_URL VITE_USERJOT_PROJECT_ID VITE_VAPID_PUBLIC_KEY
VITE_MIDTRANS_CLIENT_KEY VITE_MIDTRANS_SNAP_JS_SRC VITE_SUBSCRIPTION_PURCHASE_ENABLED
""".split())

DEFAULT_KEYS = frozenset("""
APP_ENV APP_PORT APP_TIMEOUT AUTH_TOKEN_DURATION AUTH_REFRESH_TOKEN_DURATION AUTH_ISSUER
AUTH_HASH_COST AUTH_STATE_STORE ADMIN_AUTH_TOKEN_DURATION ADMIN_AUTH_ISSUER
DB_MAX_OPEN_CONNS DB_MAX_IDLE_CONNS DB_CONN_MAX_LIFETIME NATS_STATE_STORE_BUCKET
OTEL_GO_X_CARDINALITY_LIMIT FLAG_SUBSCRIPTION_PURCHASE_ENABLED
""".split())
REQUIRED_SECRETS = frozenset("""
MAIL_API_KEY OAUTH_GOOGLE_CLIENT_SECRET GOOGLE_SERVICE_ACCOUNT LLM_API_KEY LANGFUSE_SECRET_KEY
PAYMENT_SERVER_KEY DB_PASSWORD
""".split())


class PreviewError(Exception):
    """A fixed diagnostic that excludes credentials and cloud response bodies."""


class FrontendCertificatePending(PreviewError):
    """Only the owned frontend alias failed because its certificate is pending."""


class StateRecoveryError(PreviewError):
    """A state-write failure must block further mutations until recovery."""


class NotFoundError(PreviewError):
    """A confirmed upstream HTTP 404 with the NOT_FOUND API code."""


def https_origin(value):
    url = urllib.parse.urlsplit(value)
    if (url.scheme != "https" or not url.hostname or url.username or url.password
            or url.path not in ("", "/") or url.query or url.fragment):
        raise PreviewError("API origin must use HTTPS without credentials or a path.")
    return value.rstrip("/")


def http_request(url, headers, method="GET", body=None):
    origin = urllib.parse.urlsplit(url)
    loopback = origin.scheme == "http" and origin.hostname == "127.0.0.1"
    if origin.username or origin.password or (origin.scheme != "https" and not loopback):
        raise PreviewError("API requests require verified HTTPS or the authenticated loopback proxy.")
    # Match the existing diagnostics transport; the live Access endpoint rejects urllib clients.
    with tempfile.TemporaryDirectory(prefix="cashus-preview-http-") as directory:
        response = Path(directory) / "response"
        lines = ["url = " + curl_quote(url), "output = " + curl_quote(str(response))]
        lines += ["header = " + curl_quote(f"{key}: {value}") for key, value in headers.items()]
        if body is not None:
            payload = Path(directory) / "payload"
            payload.write_bytes(body)
            lines.append("data-binary = " + curl_quote("@" + str(payload)))
        command = ["curl", "--disable", "--globoff", "--silent", "--show-error", "--request", method,
                   "--proto", "=https,http", "--max-time", "30", "--max-filesize", "4000000",
                   "--config", "-", "--write-out", "%{http_code}"]
        if loopback:
            command += ["--noproxy", "*"]
        result = subprocess.run(command, input="\n".join(lines) + "\n", text=True, capture_output=True, timeout=35)
        if result.returncode:
            raise PreviewError(f"API transport failed (curl exit {result.returncode}); details withheld.")
        if not result.stdout.isdigit() or not 200 <= int(result.stdout) < 300:
            status = result.stdout if re.fullmatch(r"[0-9]{3}", result.stdout) else "unknown"
            if status == "404":
                try:
                    error = json.loads(response.read_bytes())
                except ValueError:
                    error = None
                if isinstance(error, dict) and error.get("code") == "NOT_FOUND":
                    raise NotFoundError("API request failed (HTTP 404); response body withheld.")
            raise PreviewError(f"API request failed (HTTP {status}); response body withheld.")
        return response.read_bytes()


@contextmanager
def dokploy_proxy(origin, credentials):
    origin = https_origin(origin)
    token = credentials.get("DOKPLOY_TOKEN", "")
    if not token:
        raise PreviewError("Export DOKPLOY_TOKEN.")
    upstream_headers = {"x-api-key": token, "Content-Type": "application/json"}
    client_id = credentials.get("CF_CLIENT_ID", "")
    client_secret = credentials.get("CF_CLIENT_SECRET", "")
    if bool(client_id) != bool(client_secret):
        raise PreviewError("Export both Cloudflare Access credentials, or neither.")
    if client_id:
        upstream_headers.update({"CF-Access-Client-Id": client_id, "CF-Access-Client-Secret": client_secret})
    key = secrets.token_urlsafe(32)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            self.forward()

        def do_POST(self):
            self.forward()

        def forward(self):
            self.connection.settimeout(5)
            if not hmac.compare_digest(self.headers.get("x-api-key", "").encode(), key.encode()):
                self.send_error(403)
                return
            if not re.fullmatch(r"/api/[A-Za-z][A-Za-z0-9]*\.[A-Za-z][A-Za-z0-9]*(?:\?[^\r\n#]*)?", self.path):
                self.send_error(400)
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 <= length <= 1_000_000 or self.headers.get("Transfer-Encoding"):
                    raise ValueError
                body = self.rfile.read(length) if self.command == "POST" else None
                if body is not None and len(body) != length:
                    raise ValueError
                data = http_request(origin + self.path, upstream_headers, self.command, body)
                status = 200
            except NotFoundError:
                data = b'{"code":"NOT_FOUND","message":"Not found"}'
                status = 404
            except (PreviewError, OSError, ValueError):
                self.send_error(502, "Upstream API request failed; details withheld")
                return
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", key
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def load_config(path):
    config = json.loads(Path(path).read_text())
    if not isinstance(config, dict):
        raise PreviewError("Config must be a JSON object.")
    for section, allowed in (("runtime", PUBLIC_RUNTIME), ("frontend", PUBLIC_FRONTEND)):
        values = config.get(section, {})
        if not isinstance(values, dict):
            raise PreviewError(f"{section} must be a JSON object.")
        for key, value in values.items():
            if key not in allowed:
                raise PreviewError(f"Unsupported {section} key: {key}")
            if not isinstance(value, str) or any(c in value for c in "\r\n\0"):
                raise PreviewError(f"Invalid {section} value for {key}")
    fields = {
        "settings": {"base_domain", "dokploy_project_id", "github_id", "neon_project_id", "neon_parent_branch_id",
                     "database_user", "database_name", "vercel_project_id", "vercel_team_id", "cloudflare_zone_id",
                     "api_dns_target", "secret_provider"},
        "infisical": {"site_url", "project_id", "environment", "path"},
    }
    root_fields = set(fields) | {"production_environment_id", "production_application_id", "r2_account_id", "state_bucket", "runtime", "frontend"}
    if set(config) != root_fields:
        raise PreviewError("Use exactly the fields in config.example.json; do not add credentials.")
    for section, names in fields.items():
        if not isinstance(config[section], dict) or set(config[section]) != names:
            raise PreviewError(f"Use exactly the documented {section} fields; do not add credentials.")
        if any(not isinstance(v, str) or not v or any(c in v for c in "\r\n\0") for v in config[section].values()):
            raise PreviewError(f"Invalid {section} input; use nonempty single-line strings.")
    for name in ("production_environment_id", "production_application_id", "r2_account_id", "state_bucket"):
        if not isinstance(config[name], str) or not re.fullmatch(r"[A-Za-z0-9_.-]+", config[name]):
            raise PreviewError(f"Invalid non-secret input: {name}")
    if not re.fullmatch(r"[A-Za-z0-9_-]+", config["settings"]["secret_provider"]):
        raise PreviewError("Invalid secrets provider name.")
    return config


def preview_inputs(config, defaults, keys):
    if len(keys) != len(set(keys)):
        raise PreviewError("Duplicate preview key names; use one flat preview folder without imports.")
    for key in keys:
        if not re.fullmatch(r"[A-Z][A-Z0-9_]*", key):
            raise PreviewError("Preview keys must be uppercase environment variable names.")
        if re.match(r"(?:DOKPLOY_|NEON_API_|VERCEL_|CLOUDFLARE_|CF_CLIENT_|R2_|AWS_|INFISICAL_|TF_|TOFU_|GITHUB_|GH_|CASHUS_PREVIEW_)", key):
            raise PreviewError(f"Management credential key is forbidden in the preview scope: {key}")
    missing = REQUIRED_SECRETS - set(keys)
    if missing:
        raise PreviewError("Missing preview secret keys: " + ", ".join(sorted(missing)))
    allowed = {key: value for key, value in defaults.items() if key in DEFAULT_KEYS}
    return {
        "runtime_defaults": allowed | config.get("runtime", {}),
        "frontend_defaults": config.get("frontend", {}),
        "preview_keys": sorted(keys),
    }


def json_api(url, headers, payload=None):
    data = http_request(url, headers, "POST" if payload is not None else "GET",
                        json.dumps(payload).encode() if payload is not None else None)
    try:
        return json.loads(data) if data else None
    except ValueError:
        raise PreviewError("Unexpected API response; body withheld.") from None


def dokploy_call(endpoint, key, route, query=None, payload=None):
    origin = urllib.parse.urlsplit(endpoint)
    if (origin.scheme != "http" or origin.hostname != "127.0.0.1" or not origin.port
            or origin.path or origin.query or origin.fragment or origin.username):
        raise PreviewError("Dokploy operations require the trusted loopback proxy.")
    url = endpoint + "/api/" + route
    if query:
        url += "?" + urllib.parse.urlencode(query)
    return json_api(url, {"x-api-key": key, "Content-Type": "application/json"}, payload)


def secret_env(name):
    value = os.environ.get(name, "")
    if not value or any(c in value for c in "\r\n\0"):
        raise PreviewError(f"Export a single-line {name}.")
    return value


def env_entries(text):
    # Dokploy uses dotenv: quoted values can span lines and contain apparent keys.
    pattern = r'''^\s*(?:export\s+)?([\w.-]+)(?:\s*=\s*?|:\s+?)(\s*'(?:\\'|[^'])*'|\s*"(?:\\"|[^"])*"|\s*`(?:\\`|[^`])*`|[^#\r\n]+)?\s*(?:#.*)?$'''
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    if "\u2028" in text or "\u2029" in text:
        raise PreviewError("Unsupported dotenv line separators in production settings.")
    # JavaScript whitespace includes BOM but not Python's extra control characters.
    whitespace = " \t\n\r\v\f\u00a0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a\u202f\u205f\u3000\ufeff"
    pattern = pattern.replace(r"\s", "[" + re.escape(whitespace) + "]")
    entries = {}
    for match in re.finditer(pattern, text, re.MULTILINE | re.ASCII):
        value = (match[2] or "").strip(whitespace)
        quote = value[:1]
        if len(value) >= 2 and quote in ("'", '"', "`") and value[-1] == quote:
            value = value[1:-1]
        if quote == '"':
            value = value.replace("\\n", "\n").replace("\\r", "\r")
        entries[match[1]] = value
    return entries


def production_defaults(config, endpoint, key):
    projects = dokploy_call(endpoint, key, "project.all")
    project = next((p for p in projects if p.get("projectId") == config["settings"]["dokploy_project_id"]), None)
    if not project:
        raise PreviewError("The permanent Dokploy project is not accessible.")
    environment = next((e for e in project.get("environments", []) if e.get("environmentId") == config["production_environment_id"]), None)
    app = dokploy_call(endpoint, key, "application.one", {"applicationId": config["production_application_id"]})
    if not environment or app.get("environmentId") != environment["environmentId"]:
        raise PreviewError("Production default source does not match the configured project/environment.")
    scopes = {"project": env_entries(project.get("env")), "environment": env_entries(environment.get("env"))}
    source = env_entries(app.get("env"))

    def resolve(name):
        value = source.get(name, "").strip()
        for _ in range(5):
            match = re.fullmatch(r"\$\{\{\s*(project|environment)\.([A-Za-z_][A-Za-z0-9_]*)\s*\}\}", value)
            if not match:
                break
            value = scopes[match[1]].get(match[2], "").strip()
        if "${{" in value or any(c in value for c in "\r\n\0"):
            raise PreviewError(f"Cannot safely resolve allowed production setting {name}.")
        return value

    if resolve("FLAG_SUBSCRIPTION_PURCHASE_ENABLED").lower() != "false":
        raise PreviewError("Production subscription purchases must remain disabled.")
    for name, field in (("DB_USER", "database_user"), ("DB_NAME", "database_name")):
        if resolve(name) != config["settings"][field]:
            raise PreviewError(f"Configured {field} does not match the inherited production identity.")
    raw_cookie_domain = resolve("AUTH_COOKIE_DOMAIN").lower()
    cookie_domain = raw_cookie_domain.removeprefix(".")
    if raw_cookie_domain and (len(cookie_domain) > 253 or not re.fullmatch(
            r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)*[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", cookie_domain)):
        raise PreviewError("Cannot safely parse the production cookie domain.")
    base = config["settings"].get("base_domain", "cashus.online").lower()
    preview_host = "api-pr-1." + base
    if cookie_domain and (preview_host == cookie_domain or preview_host.endswith("." + cookie_domain)):
        raise PreviewError("Production cookie scope includes preview hosts. Owner must narrow it before deployment; old cookies also need handling.")
    # Filter here, before any data reaches variables, plans or state.
    return {name: resolve(name) for name in DEFAULT_KEYS if name in source}


def discover_keys(config, endpoint, key):
    scope = config["infisical"]
    providers = dokploy_call(endpoint, key, "vaultProvider.all")
    matches = [p for p in providers if p.get("name") == config["settings"]["secret_provider"]]
    if len(matches) != 1 or matches[0].get("providerType") != "infisical":
        raise PreviewError("Expected one existing Infisical provider; it stays outside PR state.")
    provider = matches[0]
    saved = provider.get("config", {})
    expected = {"siteUrl": https_origin(scope["site_url"]), "projectId": scope["project_id"],
                "environmentSlug": scope["environment"], "secretPath": scope["path"]}
    if any(saved.get(name, "").rstrip("/") != value.rstrip("/") for name, value in expected.items()):
        raise PreviewError("Dokploy provider and discovery scope do not match.")
    assignments = provider.get("assignments", [])
    if not any(a.get("projectId") == config["settings"]["dokploy_project_id"] and not a.get("environmentId") for a in assignments):
        raise PreviewError("The permanent secrets provider must cover new environments in the Cashus project.")
    query = urllib.parse.urlencode({"projectId": scope["project_id"], "environment": scope["environment"],
        "secretPath": scope["path"], "viewSecretValue": "false", "recursive": "false",
        "includeImports": "false", "expandSecretReferences": "false"})
    response = json_api(https_origin(scope["site_url"]) + "/api/v4/secrets?" + query,
                        {"Authorization": "Bearer " + secret_env("INFISICAL_TOKEN")})
    entries = response.get("secrets")
    if not isinstance(entries, list) or not all(s.get("secretValueHidden") is True for s in entries):
        raise PreviewError("Infisical did not confirm name-only discovery; response withheld.")
    return [s["secretKey"] for s in entries]


def validate_public_values(inputs):
    required = """APP_BUCKET_NAME_EXPENSE_BILL APP_BUCKET_NAME_TRANSFER_METHODS MAIL_SENDER_MAIL MAIL_SENDER_NAME
OAUTH_GOOGLE_CLIENT_ID LANGFUSE_PUBLIC_KEY LANGFUSE_BASE_URL LLM_BASE_URL LLM_MODEL""".split()
    available = set(inputs["runtime_defaults"]) | set(inputs["preview_keys"])
    missing = set(required) - available
    if missing:
        raise PreviewError("Supply test-service config keys: " + ", ".join(sorted(missing)))
    runtime = {key: value for key, value in inputs["runtime_defaults"].items()
               if key not in inputs["preview_keys"] and key not in {"PUSH_VAPID_PUBLIC_KEY", "PUSH_VAPID_SUBJECT"}}
    frontend = {key: value for key, value in inputs["frontend_defaults"].items()
                if key not in {"VITE_VAPID_PUBLIC_KEY", "VITE_SUBSCRIPTION_PURCHASE_ENABLED", "VITE_TURNSTILE_SITE_KEY"}}
    for values in (runtime, frontend):
        if any(not value or "REPLACE" in value for value in values.values()):
            raise PreviewError("Replace empty/example config values before deployment.")


def check_routing_branch():
    root = Path(__file__).resolve().parent.parent
    remote = "refs/remotes/origin/" + ROUTING_BRANCH
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    if os.environ.get("CASHUS_PREVIEW_AUTOMATION") == "1":
        token = base64.b64encode(("x-access-token:" + secret_env("GITHUB_TOKEN")).encode()).decode()
        env.update({"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "http.https://github.com/.extraheader",
                    "GIT_CONFIG_VALUE_0": "AUTHORIZATION: basic " + token})
    try:
        subprocess.run(["git", "fetch", "--no-tags", "origin", "refs/heads/" + ROUTING_BRANCH + ":" + remote],
                       cwd=root, env=env, check=True, capture_output=True, timeout=45)
        result = subprocess.run(["git", "show", remote + ":frontend/vercel.json"],
                                cwd=root, env=env, check=True, capture_output=True, text=True, timeout=10)
        config = json.loads(result.stdout)
    except (OSError, subprocess.SubprocessError, ValueError):
        raise PreviewError("Cannot read the permanent routing branch; create it with Git deployments disabled first.") from None
    if (not isinstance(config, dict) or not isinstance(config.get("git"), dict)
            or config["git"].get("deploymentEnabled") is not False):
        raise PreviewError("The permanent routing branch must disable Git deployments in frontend/vercel.json.")


def cloud_preflight(config):
    check_routing_branch()
    settings = config["settings"]
    zone = json_api("https://api.cloudflare.com/client/v4/zones/" + settings["cloudflare_zone_id"],
                    {"Authorization": "Bearer " + secret_env("CLOUDFLARE_API_TOKEN")})["result"]
    base = settings["base_domain"]
    if (not (base == zone.get("name") or base.endswith("." + zone.get("name", "")))
            or zone.get("account", {}).get("id") != config["r2_account_id"]):
        raise PreviewError("Base domain, Cloudflare zone and R2 account do not match.")
    neon = json_api("https://console.neon.tech/api/v2/projects/" + settings["neon_project_id"] + "/branches/" + settings["neon_parent_branch_id"],
                    {"Authorization": "Bearer " + secret_env("NEON_API_KEY")})["branch"]
    if neon.get("protected") or neon.get("name") != "production":
        raise PreviewError("Neon parent must be production with inherited passwords. Do not change its protection or credentials automatically.")
    headers = {"Authorization": "Bearer " + secret_env("VERCEL_API_TOKEN")}
    query = urllib.parse.urlencode({"teamId": settings["vercel_team_id"]})
    project = json_api("https://api.vercel.com/v9/projects/" + settings["vercel_project_id"] + "?" + query, headers)
    if project.get("rootDirectory") != "frontend" or any(project.get(k) for k in ("ssoProtection", "passwordProtection", "trustedIps")):
        raise PreviewError("Vercel must build frontend/ and allow public app-auth-only previews. Shared settings are owner-managed.")
    if (project.get("link", {}).get("productionBranch") or "").startswith("cashus-preview-alias/"):
        raise PreviewError("Vercel's production branch may not use the reserved preview-alias namespace.")
    for entry in project.get("env", []):
        if "preview" in entry.get("target", []) and entry.get("key") not in PUBLIC_FRONTEND | {"VITE_SITE_URL", "VITE_API_BASE_URL"}:
            raise PreviewError("Review non-public Vercel preview environment keys before allowing PR builds.")
    dns = json_api("https://api.vercel.com/v6/domains/" + settings.get("base_domain", "cashus.online") + "/config?" + query,
                   headers)
    targets = sorted(dns.get("recommendedCNAME", []), key=lambda record: record["rank"])
    if not targets or not re.fullmatch(r"[A-Za-z0-9.-]+", targets[0]["value"]):
        raise PreviewError("Vercel did not supply a current CNAME target for the permanent base domain.")
    return targets[0]["value"].rstrip(".")


def tofu_failure_details(output):
    # Pinned 1.12.12 JSON UI: diagnostics carry address/detail; log.state carries emergency state.
    state_failure = bool(re.search(r"Failed\s+to\s+persist\s+state\s+to\s+backend", output))
    metadata = set()
    certificate_only = True
    vercel = {"vercel_alias.preview": "alias", "vercel_deployment.preview": "deployment"}
    dokploy = {"dokploy_environment.preview", "dokploy_network.preview", "dokploy_application.nats",
               'dokploy_application.workload["api"]', 'dokploy_application.workload["worker"]',
               'dokploy_application.workload["migrator"]', "dokploy_mount.nats", "dokploy_domain.api"}
    for line in output.splitlines():
        try:
            event = json.loads(line)
        except (ValueError, RecursionError):
            if line.strip():
                certificate_only = False
            continue
        if not isinstance(event, dict) or event.get("@module") != "tofu.ui":
            certificate_only = False
            continue
        diagnostic = event.get("diagnostic")
        if event.get("@level") == "error" or (isinstance(diagnostic, dict) and diagnostic.get("severity") == "error"):
            if not (event.get("type") == "diagnostic" and event.get("@level") == "error"
                    and isinstance(diagnostic, dict) and isinstance(diagnostic.get("summary"), str)
                    and diagnostic.get("severity") == "error"
                    and diagnostic.get("address") == "vercel_alias.preview"
                    and isinstance(diagnostic.get("detail"), str)
                    and diagnostic["detail"].startswith("Could not create alias, unexpected error: cert_missing - ")):
                certificate_only = False
        if (event.get("type") == "log" and event.get("@message") == "Emergency state dump"
                and "state" in event):
            state_failure = True
        diagnostic = event.get("diagnostic")
        if event.get("type") != "diagnostic" or not isinstance(diagnostic, dict):
            continue
        if diagnostic.get("summary") == "Failed to persist state to backend":
            state_failure = True
        address, detail = diagnostic.get("address"), diagnostic.get("detail")
        if (event.get("@level") != "error" or diagnostic.get("severity") != "error"
                or not isinstance(diagnostic.get("summary"), str)
                or not isinstance(address, str) or not isinstance(detail, str)):
            continue
        # Only these pinned provider formats and literal owned addresses yield metadata.
        if address in vercel:
            prefix = f"Could not create {vercel[address]}, unexpected error: "
            code = re.match(re.escape(prefix) + r"(cert_missing|git_branch_not_found) - ", detail)
            if code:
                metadata.add(f"resource={address} code={code[1]}")
        elif address in dokploy:
            status = re.fullmatch(
                r"(?:GET|POST) /(?:application|environment|network|mount|domain)\.[A-Za-z]+: "
                r"[\s\S]* \(code [^,\r\n]*, http ([1-5][0-9]{2})\)", detail)
            if status:
                metadata.add(f"resource={address} HTTP={status[1]}")
    return state_failure, sorted(metadata), certificate_only and metadata == {"resource=vercel_alias.preview code=cert_missing"}


def run_tofu(binary, module, arguments, env, recovery_dir=None):
    result = subprocess.run([binary, "-chdir=" + str(module), *arguments], env=env,
                            text=True, encoding="utf-8", errors="replace", capture_output=True)
    if result.returncode:
        state_failure, metadata, certificate_only = tofu_failure_details(result.stdout + "\n" + result.stderr)
        if recovery_dir is not None and state_failure:
            try:
                with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", prefix="recovery-", suffix=".log",
                                                 dir=recovery_dir, delete=False) as recovery:
                    recovery.write(result.stdout + "\n" + result.stderr)
                    recovery.flush()
                    os.fsync(recovery.fileno())
            except OSError:
                raise StateRecoveryError("State persistence failed and recovery output could not be saved. Do not retry; remote state may be incomplete.") from None
            raise StateRecoveryError(f"State persistence failed. Private recovery output: {recovery.name}. Do not retry until state recovery is complete.")
        if arguments[0] == "apply" and result.returncode < 0:
            raise StateRecoveryError("OpenTofu apply was killed; state write outcome is unknown. Do not retry until state recovery is complete.")
        safe_details = " Safe diagnostics: " + "; ".join(metadata) + "." if metadata else ""
        if metadata:
            print("OpenTofu safe diagnostics: " + "; ".join(metadata), file=sys.stderr, flush=True)
        error = FrontendCertificatePending if arguments[0] == "apply" and certificate_only and not state_failure else PreviewError
        raise error(f"OpenTofu {arguments[0]} failed (exit {result.returncode}); raw output withheld, remote state retained." + safe_details)
    return result.stdout


def check_plan(plan, destroying=False):
    allowed = {"random_id", "random_password", "neon_branch", "neon_endpoint", "dokploy_environment", "dokploy_network",
               "dokploy_application", "dokploy_mount", "dokploy_domain", "terraform_data", "vercel_deployment",
               "vercel_project_domain", "vercel_alias", "cloudflare_dns_record"}
    actions = []
    for resource in plan.get("resource_changes", []):
        if resource.get("mode") != "managed":
            raise PreviewError("Preview plans may not read provider data sources across the state boundary.")
        address = resource["address"]
        change = resource["change"]["actions"]
        if (resource["type"] == "vercel_project_domain" and any(action in change for action in ("create", "update"))
                and (resource["change"].get("after") or {}).get("git_branch") != ROUTING_BRANCH):
            raise PreviewError("Preview domains must use the permanent non-deploying routing branch.")
        if resource["type"] not in allowed:
            raise PreviewError("Plan includes an unapproved resource type.")
        if not destroying and "delete" in change and address not in {"vercel_deployment.preview", "terraform_data.nats_start", "terraform_data.frontend_tls_ready", "terraform_data.backend_retry[0]"}:
            raise PreviewError(f"Refusing replacement/deletion of retained preview resource {address}.")
        if change != ["no-op"]:
            actions.append({"resource": address, "actions": change})
    return actions


def database_guard_configuration(number, guard_resources):
    branch = guard_resources["neon_branch.preview"]["values"]
    endpoint = guard_resources.get("neon_endpoint.preview", {}).get("values")
    recovery_values = {"pr": number, "branch": {name: branch.get(name) for name in ("project_id", "name", "parent_id")}}
    resources = {
        "neon_branch": {"preview": {name: "${var.recovery.branch." + name + "}" for name in recovery_values["branch"]}},
        "terraform_data": {"database_guard": {"input": {"pr": "${var.recovery.pr}"},
            "depends_on": ["neon_endpoint.preview" if endpoint else "neon_branch.preview"]}}}
    if endpoint:
        recovery_values["endpoint"] = {"project_id": endpoint["project_id"], "type": endpoint.get("type", "read_write"),
                                       "autoscaling_limit_min_cu": endpoint.get("autoscaling_limit_min_cu", 0.25)}
        resources["neon_endpoint"] = {"preview": {name: "${var.recovery.endpoint." + name + "}"
            for name in recovery_values["endpoint"]}}
        resources["neon_endpoint"]["preview"]["branch_id"] = "${neon_branch.preview.id}"
    return {"variable": {"recovery": {"type": "any"}}, "resource": resources}, recovery_values


def lifecycle(args, config, endpoint, proxy_key, guard=None, quiet=False):
    arming_guard = args.command == "arm-database-guard"
    destroying = args.command in ("destroy", "inspect", "arm-database-guard")
    if args.redeploy and args.command not in ("plan", "apply"):
        raise PreviewError("Use --redeploy only with plan or apply.")
    settings = config["settings"]
    base = settings.get("base_domain", "cashus.online")
    if not re.fullmatch(r"[a-z0-9][a-z0-9.-]+[a-z0-9]", base):
        raise PreviewError("Invalid base domain.")
    if destroying:
        inputs = {"runtime_defaults": {}, "frontend_defaults": {}, "preview_keys": []}
        target = "unused.invalid"
    else:
        diagnostic = args.command == "check"
        if diagnostic:
            print("Checking Dokploy version.", flush=True)
        if dokploy_call(endpoint, proxy_key, "settings.getDokployVersion") != DOKPLOY_VERSION:
            raise PreviewError(f"Installed Dokploy version differs from the reviewed {DOKPLOY_VERSION} pin.")
        if diagnostic:
            print("Checking production default boundaries.", flush=True)
        defaults = production_defaults(config, endpoint, proxy_key)
        if diagnostic:
            print("Checking Infisical scope and name-only discovery.", flush=True)
        inputs = preview_inputs(config, defaults, discover_keys(config, endpoint, proxy_key))
        if diagnostic:
            print("Checking public preview inputs.", flush=True)
        validate_public_values(inputs)
        if diagnostic:
            print("Checking permanent cloud inputs and public access.", flush=True)
        target = cloud_preflight(config)
    if args.command == "check":
        print("Preview inputs, scoped key discovery, permanent inputs and public access checks passed. No resources changed.")
        if getattr(args, "pr", None) is not None:
            print(json.dumps(frontend_diagnostic(config, args.pr)))
        return
    if not args.pr or args.pr < 1:
        raise PreviewError("Supply a positive --pr number.")
    if args.command in ("apply", "destroy", "arm-database-guard") and args.confirm_pr != args.pr:
        raise PreviewError("Mutation requires --confirm-pr matching --pr.")
    if not destroying and (not args.branch or not re.fullmatch(r"[0-9a-f]{40}", args.requested_sha or "")):
        raise PreviewError("Supply --branch and the full --requested-sha. Builds use branch HEAD, not a SHA pin.")
    if args.branch:
        if args.branch.startswith("cashus-preview-alias/"):
            raise PreviewError("The cashus-preview-alias/ namespace is reserved for non-built domain selectors.")
        result = subprocess.run(["git", "check-ref-format", "--branch", args.branch], capture_output=True)
        if result.returncode or result.stdout.strip() != args.branch.encode():
            raise PreviewError("Invalid source branch; use its literal name, not checkout shorthand.")
    binary = os.environ.get("TOFU", str(Path(__file__).resolve().parents[1] / ".tools/bin/tofu"))
    env = {key: value for key, value in os.environ.items()
           if key != "AWS_SESSION_TOKEN" and not key.startswith(("TF_", "DOKPLOY_", "CF_CLIENT_", "INFISICAL_", "R2_", "CASHUS_PREVIEW_STATE_"))}
    env.update({"DOKPLOY_ENDPOINT": endpoint, "DOKPLOY_API_KEY": proxy_key, "TF_IN_AUTOMATION": "1",
                "AWS_ACCESS_KEY_ID": secret_env("R2_ACCESS_KEY_ID"), "AWS_SECRET_ACCESS_KEY": secret_env("R2_SECRET_ACCESS_KEY")})
    for name in ("NEON_API_KEY", "VERCEL_API_TOKEN", "CLOUDFLARE_API_TOKEN"):
        env[name] = secret_env(name)
    version = json.loads(subprocess.run([binary, "version", "-json"], env=env, capture_output=True, text=True, check=True).stdout)
    if version["terraform_version"] != "1.12.12":
        raise PreviewError("Use the pinned OpenTofu 1.12.12 release.")
    passphrase = secret_env("CASHUS_PREVIEW_STATE_KEY")
    if len(passphrase) < 32:
        raise PreviewError("CASHUS_PREVIEW_STATE_KEY must have at least 32 characters; back it up before use.")
    literal = json.dumps(passphrase, ensure_ascii=False).replace("${", "$${").replace("%{", "%%{")
    env["TF_ENCRYPTION"] = 'key_provider "pbkdf2" "preview" { passphrase = ' + literal + ' }'
    root = Path(__file__).resolve().parent.parent
    module = root / "infra" / "preview"
    workspace = root / ".preview" / f"pr-{args.pr}"
    workspace.mkdir(mode=0o700, parents=True, exist_ok=True)
    workspace.chmod(0o700)
    backend = {"bucket": config["state_bucket"], "key": f"previews/pr-{args.pr}/terraform.tfstate", "region": "auto",
               "endpoints": {"s3": f"https://{config['r2_account_id']}.r2.cloudflarestorage.com"},
               "use_path_style": True, "use_lockfile": True, "skip_credentials_validation": True,
               "skip_region_validation": True, "skip_requesting_account_id": True, "skip_metadata_api_check": True,
               "skip_s3_checksum": True}
    inputs.update({"settings": settings, "pr_number": args.pr, "source_branch": args.branch or "deleted-branch",
                   "requested_sha": args.requested_sha or "0" * 40, "frontend_dns_target": target,
                   "redeploy_nonce": secrets.token_hex(16) if args.redeploy else ""})
    # Plans stay encrypted; input files contain references/public defaults, never resolved secrets.
    with tempfile.TemporaryDirectory(prefix="run-", dir=workspace) as directory:
        directory = Path(directory)
        env["TF_DATA_DIR"] = str(directory / "data")
        backend_path = directory / "backend.json"
        variables = directory / "inputs.tfvars.json"
        plan = directory / "preview.tfplan"
        backend_path.write_text(json.dumps(backend))
        variables.write_text(json.dumps(inputs))
        if arming_guard:
            # Persist dependencies too: destroy uses saved state, not newly added config edges.
            configuration, recovery_values = database_guard_configuration(args.pr, args.guard_resources)
            recovery_module = directory / "guard-recovery"
            recovery_module.mkdir(mode=0o700)
            for name in ("versions.tf", ".terraform.lock.hcl"):
                copyfile(module / name, recovery_module / name)
            (recovery_module / "guard.tf.json").write_text(json.dumps(configuration))
            variables.write_text(json.dumps({"recovery": recovery_values}))
            module = recovery_module
        run_tofu(binary, module, ["init", "-json", "-reconfigure", "-input=false", "-lockfile=readonly", "-backend-config=" + str(backend_path)], env)
        if args.command == "inspect":
            return json.loads(run_tofu(binary, module, ["show", "-json"], env))
        command = ["plan", "-json", "-input=false", "-lock-timeout=60s", "-out=" + str(plan)]
        if arming_guard:
            command.extend(["-target=terraform_data.database_guard", "-var-file=" + str(variables)])
        else:
            command.append("-var-file=" + str(variables))
            if destroying:
                command.append("-destroy")
        for attempt in range(2):
            run_tofu(binary, module, command, env)
            planned = json.loads(run_tofu(binary, module, ["show", "-json", str(plan)], env))
            actions = check_plan(planned, destroying)
            if arming_guard and any(change != {"resource": "terraform_data.database_guard", "actions": ["create"]} for change in actions):
                raise PreviewError("Guard recovery may only create the missing closure marker; refusing other changes.")
            if not quiet:
                print(json.dumps({"pr": args.pr, "changes": actions}))
            if args.command == "plan":
                return
            if guard:
                guard(planned.get("prior_state", {}))
            if destroying:
                changes = {resource["address"]: resource["change"]["actions"] for resource in planned.get("resource_changes", [])}
                if (any("delete" in changes.get(address, []) for address in ("neon_branch.preview", "neon_endpoint.preview"))
                        and changes.get("terraform_data.database_guard") != ["delete"]):
                    raise PreviewError("Database deletion requires a fresh in-apply closure guard. "
                                       "For a closed GitHub PR, use cleanup-only workflow recovery: "
                                       "docs/deployment/preview-local-access.md#retry-a-partial-cleanup.")
            try:
                run_tofu(binary, module, ["apply", "-json", "-input=false", "-lock-timeout=60s", str(plan)], env, recovery_dir=workspace)
                break
            except FrontendCertificatePending:
                if args.command != "apply" or attempt:
                    raise
                print("Waiting up to 30 minutes for the frontend certificate before a fresh plan and one retry.",
                      file=sys.stderr, flush=True)
                wait_for_frontend_tls(f"https://pr-{args.pr}.{base}")
        if arming_guard:
            return
        if destroying:
            if not quiet:
                print("OpenTofu destroy finished. Keep encrypted remote state until live resource cleanup is verified.")
        else:
            output = run_tofu(binary, module, ["output", "-json", "preview"], env)
            if not quiet:
                print(output)
            return json.loads(output)


def redeploy_apps(apps, environment_id, source_branch, endpoint, key):
    if not isinstance(apps, dict) or set(apps) != {"api", "worker", "migrator"}:
        raise PreviewError("Redeploy requires the three backend application IDs from PR state.")
    for role, app_id in apps.items():
        if not isinstance(app_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", app_id):
            raise PreviewError("Invalid owned backend application ID.")
        app = dokploy_call(endpoint, key, "application.one", {"applicationId": app_id})
        if (app.get("applicationId") != app_id or app.get("environmentId") != environment_id
                or app.get("name") != role or app.get("branch") != source_branch):
            raise PreviewError("Redeploy target does not match the PR environment, role and source branch in state.")
    # Submit all three before handling any result; migration success never gates the apps.
    with ThreadPoolExecutor(max_workers=3) as pool:
        list(pool.map(lambda app_id: dokploy_call(endpoint, key, "application.deploy", payload={"applicationId": app_id}), apps.values()))


def nats_runtime_healthy(app, endpoint, key):
    tasks = dokploy_call(endpoint, key, "docker.getServiceContainersByAppName", {"appName": app["appName"]})
    # shortcut: inspect at most ten tasks; add history paging if NATS updates exceed this bound.
    for entry in tasks[:10]:
        try:
            task = dokploy_call(endpoint, key, "docker.getConfig", {"containerId": entry["containerId"]})
            if task in (None, "", [], {}):
                return False
            task = inspect_object(task)
        except NotFoundError:
            return False
        if task.get("ID") != entry["containerId"]:
            raise PreviewError("NATS runtime task does not match its listed identity.")
        status = task.get("Status", {})
        if status.get("State") != "running":
            continue
        service_id = task["ServiceID"]
        service = inspect_object(dokploy_call(endpoint, key, "docker.getConfig", {"containerId": service_id}))
        if service.get("ID") != service_id or service.get("Spec", {}).get("Name") != app["appName"]:
            raise PreviewError("NATS runtime service does not match its owned application.")
        container_id = status["ContainerStatus"]["ContainerID"]
        try:
            container = dokploy_call(endpoint, key, "docker.getConfig", {"containerId": container_id})
            if container in (None, "", [], {}):
                return False
            container = inspect_object(container)
        except NotFoundError:
            return False
        if container.get("Id") != container_id:
            raise PreviewError("NATS runtime container does not match its owned task.")
        if (container.get("State", {}).get("Running")
                and container.get("State", {}).get("Health", {}).get("Status") == "healthy"):
            return True
    return False


def frontend_diagnostic(config, number):
    if type(number) is not int or number < 1:
        raise PreviewError("Supply a positive PR number for frontend diagnostics.")
    settings = config["settings"]
    base = settings.get("base_domain", "cashus.online")
    host = f"pr-{number}.{base}"
    query = urllib.parse.urlencode({"teamId": settings["vercel_team_id"]})
    headers = {"Authorization": "Bearer " + secret_env("VERCEL_API_TOKEN")}

    lookup_status = {}

    def read(label, route):
        try:
            data = json_api("https://api.vercel.com" + route + "?" + query, headers)
            lookup_status[label] = "ok" if isinstance(data, dict) else "invalid"
            return data if isinstance(data, dict) else {}
        except PreviewError as error:
            match = re.fullmatch(r"API request failed \(HTTP ([0-9]{3})\); response body withheld\.", str(error))
            lookup_status[label] = "http_" + match[1] if match else "unavailable"
            return {}

    domain = read("project_domain", f"/v9/projects/{urllib.parse.quote(settings['vercel_project_id'], safe='')}/domains/{host}")
    dns = read("dns", f"/v6/domains/{host}/config")
    alias = read("alias", f"/v4/aliases/{host}")
    certificates = read("certificates", "/v8/certs")
    certs = certificates.get("certs")
    valid = None if not isinstance(certs, list) else any(
        isinstance(cert, dict) and isinstance(cert.get("cns"), list)
        and (host in cert["cns"] or "*." + base in cert["cns"])
        and type(cert.get("expiresAt")) in (int, float) and cert["expiresAt"] > time.time() * 1000
        for cert in certs)
    configured = dns.get("configuredBy")
    return {"host": host, "lookup_status": lookup_status,
            "domain_verified": domain.get("verified") is True if domain else None,
            "routing_branch_matches": domain.get("gitBranch") == ROUTING_BRANCH if domain else None,
            "dns_configured_by": configured if configured in ("CNAME", "A", "http", "dns-01", None) else "unknown",
            "dns_misconfigured": dns.get("misconfigured") is True if dns else None,
            "http01_supported": "http-01" in dns.get("acceptedChallenges", []) if dns else None,
            "alias_matches_project": alias.get("alias") == host and alias.get("projectId") == settings["vercel_project_id"] if alias else None,
            "alias_has_deployment": bool(alias.get("deploymentId")) if alias else None,
            "matching_valid_certificate_in_page": valid,
            "more_certificate_pages": bool(certificates.get("pagination", {}).get("next")) if certificates else None,
            "tls_ready": frontend_tls_ready("https://" + host)}


def frontend_tls_ready(url):
    try:
        parsed = urllib.parse.urlsplit(url)
        port = 443 if parsed.port is None else parsed.port
    except ValueError:
        raise PreviewError("Invalid frontend TLS URL.") from None
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username is not None
            or parsed.password is not None or port < 1 or parsed.path not in ("", "/") or parsed.query or parsed.fragment):
        raise PreviewError("Frontend TLS checks require an HTTPS origin without credentials.")
    try:
        with socket.create_connection((parsed.hostname, port), timeout=5) as connection:
            with ssl.create_default_context().wrap_socket(connection, server_hostname=parsed.hostname):
                return True
    except OSError:
        return False


def wait_for_frontend_tls(url):
    deadline = time.monotonic() + 1800
    while time.monotonic() < deadline:
        if frontend_tls_ready(url):
            return
        time.sleep(5)
    raise PreviewError("Frontend certificate is not ready after 30 minutes; retain state and inspect Vercel TLS before retry.")


def internal_operation(command):
    if command == "internal-frontend-tls-ready":
        wait_for_frontend_tls(secret_env("PREVIEW_FRONTEND_URL"))
        return
    endpoint = secret_env("DOKPLOY_ENDPOINT")
    key = secret_env("DOKPLOY_API_KEY")
    if command == "internal-redeploy":
        redeploy_apps(json.loads(secret_env("PREVIEW_BACKEND_APPS")), secret_env("PREVIEW_ENVIRONMENT_ID"),
                      secret_env("PREVIEW_SOURCE_BRANCH"), endpoint, key)
        return
    if command == "internal-volume-remove":
        name = secret_env("PREVIEW_VOLUME_NAME")
        if not re.fullmatch(r"cashus-pr-[1-9][0-9]*-[0-9a-f]{12}-js", name):
            raise PreviewError("Refusing to remove a volume without the PR ownership name from state.")
        volumes = dokploy_call(endpoint, key, "dockerVolume.getVolumes", {})
        if not any(v.get("Name") == name for v in volumes):
            return
        dokploy_call(endpoint, key, "dockerVolume.removeVolume", payload={"volumeName": name})
        if any(v.get("Name") == name for v in dokploy_call(endpoint, key, "dockerVolume.getVolumes", {})):
            raise PreviewError("Owned volume still exists; retain state and inspect before retry.")
        return
    app_id = secret_env("PREVIEW_APPLICATION_ID")
    if not re.fullmatch(r"[A-Za-z0-9_-]+", app_id):
        raise PreviewError("Invalid owned NATS application ID.")
    # Deploy returns no ID; the title binds the queued job to this submission.
    title = "cashus-preview-nats-" + secrets.token_hex(16)
    dokploy_call(endpoint, key, "application.deploy", payload={"applicationId": app_id, "title": title})
    deadline = time.monotonic() + 300
    while time.monotonic() < deadline:
        app = dokploy_call(endpoint, key, "application.one", {"applicationId": app_id})
        if app.get("applicationId") != app_id:
            raise PreviewError("NATS deployment application identity does not match PR state.")
        matches = [d for d in dokploy_call(endpoint, key, "deployment.all", {"applicationId": app_id}) if d.get("title") == title]
        if len(matches) > 1:
            raise PreviewError("NATS deployment identity is ambiguous; retain state.")
        deployment = matches[0] if matches else None
        if deployment:
            if (deployment.get("applicationId") != app_id
                    or not re.fullmatch(r"[A-Za-z0-9_-]+", deployment.get("deploymentId") or "")):
                raise PreviewError("NATS deployment does not match its submitted application.")
            if deployment.get("status") == "error" or app.get("applicationStatus") == "error":
                raise PreviewError("NATS deployment failed; preserve state and retry explicitly.")
            if (deployment.get("status") == "done" and app.get("applicationStatus") == "done"
                    and nats_runtime_healthy(app, endpoint, key)):
                return
        time.sleep(5)
    raise PreviewError("NATS deployment status timed out; server work may continue. Retain state.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("check", "plan", "apply", "destroy", "internal-nats-start", "internal-volume-remove", "internal-redeploy", "internal-frontend-tls-ready"))
    parser.add_argument("--config")
    parser.add_argument("--pr", type=int)
    parser.add_argument("--branch")
    parser.add_argument("--requested-sha")
    parser.add_argument("--confirm-pr", type=int)
    parser.add_argument("--redeploy", action="store_true", help="Request all three backend branch-HEAD deployments again, without replacing resources.")
    args = parser.parse_args()
    try:
        if sys.version_info < (3, 12):
            raise PreviewError("Use scripts/python.sh; run make setup-python to install the pinned runtime.")
        if args.command.startswith("internal-"):
            internal_operation(args.command)
            return 0
        if not args.config:
            raise PreviewError("Supply --config with trusted non-secret inputs.")
        config = load_config(args.config)
        if any(name.startswith("TF_LOG") and value for name, value in os.environ.items()):
            raise PreviewError("Unset TF_LOG variables; provider diagnostics can expose secrets.")
        with dokploy_proxy(secret_env("DOKPLOY_HOST"), os.environ) as (endpoint, key):
            lifecycle(args, config, endpoint, key)
        return 0
    except (PreviewError, ProbeError) as error:
        print(str(error), file=sys.stderr)
    except (OSError, ValueError, TypeError, KeyError, AttributeError, StopIteration, subprocess.SubprocessError):
        print("Preview operation failed; raw configuration/API output withheld. Retain remote state.", file=sys.stderr)
    except KeyboardInterrupt:
        print("Interrupted. Remote work may continue; retain state and inspect before retry.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
