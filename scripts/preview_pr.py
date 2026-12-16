#!/usr/bin/env python3
"""Reconcile GitHub PR events using trusted config and the existing preview state."""

import argparse
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import hmac
from html import escape
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import time
from types import SimpleNamespace
from urllib.parse import quote, urlencode
import xml.etree.ElementTree as ET

import preview
from preview import PreviewError

REPOSITORY = "itsLeonB/cashus"
MARKER = "<!-- cashus-preview:v1 -->"
RECOVERY_MARKER = "<!-- cashus-preview:recovery-required -->"


@dataclass(frozen=True)
class Current:
    action: str
    branch: str = ""
    sha: str = ""


class GitHub:
    def __init__(self, repository, token):
        if repository != REPOSITORY:
            raise preview.PreviewError("Use the trusted Cashus repository.")
        self.repository = repository
        self.headers = {"Authorization": "Bearer " + token, "Accept": "application/vnd.github+json",
                        "X-GitHub-Api-Version": "2022-11-28"}

    def api(self, path, method="GET", body=None):
        data = preview.http_request("https://api.github.com/repos/" + self.repository + path,
                                    self.headers, method, json.dumps(body).encode() if body is not None else None)
        return json.loads(data) if data else None

    def current(self, number, cleanup_only=False):
        pr = self.api(f"/pulls/{number}")
        if (pr.get("number") != number or pr["base"]["repo"]["full_name"] != self.repository):
            raise preview.PreviewError("PR repository identity could not be verified.")
        if pr["state"] == "closed":
            return Current("destroy")
        if pr["state"] != "open":
            raise preview.PreviewError("PR status is unknown.")
        if cleanup_only:
            return Current("retain")
        head, user = pr["head"], pr["user"]
        if (not isinstance(head.get("repo"), dict)
                or head["repo"].get("id") != pr["base"]["repo"]["id"]
                or head["repo"].get("full_name") != self.repository
                or user.get("type") != "User" or user["login"].endswith("[bot]")):
            return Current("retain")
        permission = self.api("/collaborators/" + quote(user["login"], safe="") + "/permission")
        if permission.get("permission") not in ("write", "maintain", "admin") or pr["draft"]:
            return Current("retain")
        if (not re.fullmatch(r"[0-9a-f]{40}", head["sha"])
                or not isinstance(head["ref"], str) or head["ref"].startswith("cashus-preview-alias/")):
            raise preview.PreviewError("PR source metadata is invalid.")
        return Current("deploy", head["ref"], head["sha"])

    def status(self, number):
        page = 1
        while True:
            comments = self.api(f"/issues/{number}/comments?per_page=100&page={page}")
            for comment in comments:
                if (comment.get("user", {}).get("login") == "github-actions[bot]"
                        and comment.get("body", "").startswith(MARKER)):
                    return comment
            if len(comments) < 100:
                return None
            page += 1

    def recovery_required(self, number):
        comment = self.status(number)
        return comment is not None and RECOVERY_MARKER in comment["body"]

    def comment(self, number, text):
        body = {"body": MARKER + "\n" + text}
        comment = self.status(number)
        if comment:
            self.api(f"/issues/comments/{int(comment['id'])}", "PATCH", body)
        else:
            self.api(f"/issues/{number}/comments", "POST", body)


def owned_resources(state, config, number):
    root = state.get("values", {}).get("root_module", {})
    if root.get("child_modules"):
        raise PreviewError("Unexpected modules in preview state; refusing mutation.")
    resources = {resource["address"]: resource for resource in root.get("resources", [])}
    values = {address: resource["values"] for address, resource in resources.items()}
    settings = config["settings"]
    name = f"cashus-pr-{number}"
    frontend = f"pr-{number}." + settings.get("base_domain", "cashus.online")
    api = f"api-pr-{number}." + settings.get("base_domain", "cashus.online")
    environment = values.get("dokploy_environment.preview", {}).get("id")
    branch = values.get("neon_branch.preview", {}).get("id")
    apps = {role: values.get(f'dokploy_application.workload["{role}"]', {}).get("id")
            for role in ("api", "worker", "migrator")}
    nats = values.get("dokploy_application.nats", {}).get("id")
    for address, resource in resources.items():
        value = resource["values"]
        valid = False
        if address == "neon_branch.preview":
            valid = (value.get("name") == name and value.get("project_id") == settings["neon_project_id"]
                     and value.get("id") != settings["neon_parent_branch_id"])
        elif address == "neon_endpoint.preview":
            valid = (branch is not None and value.get("branch_id") == branch
                     and value.get("project_id") == settings["neon_project_id"])
        elif address == "dokploy_environment.preview":
            valid = (value.get("name") == name and value.get("project_id") == settings["dokploy_project_id"]
                     and value.get("id") != config["production_environment_id"])
        elif address == "dokploy_network.preview":
            valid = value.get("name") == name
        elif address in ("dokploy_application.nats", *[f'dokploy_application.workload["{role}"]' for role in apps]):
            role = "nats" if address == "dokploy_application.nats" else address.split('"')[1]
            valid = (environment is not None and value.get("environment_id") == environment
                     and value.get("name") == role and value.get("app_name", "").startswith(name + "-" + role + "-")
                     and value.get("id") != config["production_application_id"])
        elif address == "dokploy_mount.nats":
            valid = (nats is not None and value.get("service_id") == nats
                     and re.fullmatch(re.escape(name) + r"-[0-9a-f]{12}-js", value.get("volume_name", "")) is not None)
        elif address == "dokploy_domain.api":
            valid = apps["api"] is not None and value.get("application_id") == apps["api"] and value.get("host") == api
        elif address in ("cloudflare_dns_record.api", "cloudflare_dns_record.frontend"):
            valid = (value.get("name") == (api if address.endswith(".api") else frontend)
                     and value.get("zone_id") == settings["cloudflare_zone_id"])
        elif address in ("vercel_alias.preview", "vercel_project_domain.preview", "vercel_deployment.preview"):
            if address == "vercel_alias.preview":
                valid = value.get("alias") == frontend
            elif address == "vercel_project_domain.preview":
                valid = value.get("domain") == frontend and value.get("project_id") == settings["vercel_project_id"]
            else:
                valid = (value.get("project_id") == settings["vercel_project_id"]
                         and value.get("meta", {}).get("cashus_preview_pr") == str(number))
        elif address == "random_id.owner" or address in [f'random_password.signing["{role}"]' for role in ("auth", "admin", "nats")]:
            valid = True
        elif address == "terraform_data.nats_volume":
            valid = re.fullmatch(re.escape(name) + r"-[0-9a-f]{12}-js", value.get("input", {}).get("name", "")) is not None
        elif address == "terraform_data.nats_start":
            valid = nats is not None and value.get("input", {}).get("application_id") == nats
        elif address == "terraform_data.frontend_tls_ready":
            valid = value.get("input", {}).get("url") == "https://" + frontend
        elif address == "terraform_data.backend_retry[0]":
            valid = (environment is not None and value.get("input", {}).get("environment_id") == environment
                     and value.get("input", {}).get("apps") == apps)
        elif address in ("terraform_data.access_guard", "terraform_data.database_guard"):
            valid = value.get("input", {}).get("pr") == number
            if address == "terraform_data.access_guard":
                expected = {role: {"id": app_id, "name": values.get(f'dokploy_application.workload["{role}"]', {}).get("app_name")}
                            for role, app_id in apps.items()}
                valid = valid and all(apps.values()) and value.get("input", {}).get("apps") == expected
        if resource["type"] != address.split(".", 1)[0] or not isinstance(value.get("id"), str) or not value["id"]:
            valid = False
        if not valid:
            raise PreviewError("State ownership does not match this PR; refusing mutation.")
    return resources


def runtime_state(app, endpoint, key):
    tasks = preview.dokploy_call(endpoint, key, "docker.getServiceContainersByAppName", {"appName": app["appName"]})
    observed = []
    for entry in tasks:
        task = preview.inspect_object(preview.dokploy_call(endpoint, key, "docker.getConfig", {"containerId": entry["containerId"]}))
        if task.get("ID") != entry["containerId"]:
            raise PreviewError("Runtime task identity does not match the selected app.")
        created = datetime.fromisoformat(task["CreatedAt"].replace("Z", "+00:00"))
        observed.append((created, task))
    if not observed:
        return "unknown"
    newest = max(item[0] for item in observed)
    latest = [task for created, task in observed if created == newest]
    if len(latest) != 1:
        return "unknown"
    task = latest[0]
    service = preview.inspect_object(preview.dokploy_call(endpoint, key, "docker.getConfig", {"containerId": task["ServiceID"]}))
    if service.get("ID") != task["ServiceID"] or service.get("Spec", {}).get("Name") != app["appName"]:
        raise PreviewError("Runtime service does not match the selected app.")
    status = task.get("Status", {})
    state = status.get("State")
    if state in ("failed", "rejected"):
        return "failed"
    if state == "complete":
        return "complete" if status.get("ContainerStatus", {}).get("ExitCode") == 0 else "failed"
    if state == "running":
        container_id = status["ContainerStatus"]["ContainerID"]
        container = preview.inspect_object(preview.dokploy_call(endpoint, key, "docker.getConfig", {"containerId": container_id}))
        if container.get("Id") == container_id and container.get("State", {}).get("Running") is True:
            return "running"
    return "unknown"


def queued_builds(app_ids, endpoint, key):
    jobs = preview.dokploy_call(endpoint, key, "deployment.queueList")
    if not isinstance(jobs, list):
        raise PreviewError("Remote deployment queue is unknown.")
    return any(job.get("data", {}).get("applicationId") in app_ids
               and job.get("state") not in ("completed", "failed") for job in jobs)


def deployments_active(app_id, endpoint, key):
    try:
        deployments = preview.dokploy_call(endpoint, key, "deployment.all", {"applicationId": app_id})
    except preview.NotFoundError:
        return False
    if not isinstance(deployments, list):
        raise PreviewError("Remote build status is unknown.")
    return any(deployment.get("status") not in ("done", "error", "cancelled") for deployment in deployments)


def service_absent(app_name, endpoint, key):
    if preview.dokploy_call(endpoint, key, "settings.getDokployVersion") != preview.DOKPLOY_VERSION:
        raise PreviewError("Service inventory semantics differ from the reviewed Dokploy pin.")
    inventory = preview.dokploy_call(endpoint, key, "swarm.getNodeApps")
    # v0.31.9 catches errors as []; a nonempty, fully parsed service list proves success.
    if not isinstance(inventory, list) or not inventory:
        raise PreviewError("Service inventory is empty or unknown; absence is unverified.")
    names = set()
    for service in inventory:
        if (not isinstance(service, dict) or not isinstance(service.get("ID"), str)
                or not isinstance(service.get("Name"), str) or not re.fullmatch(r"[A-Za-z0-9]{12,64}", service["ID"])
                or not re.fullmatch(r"[A-Za-z0-9_.-]+", service["Name"]) or service["Name"] in names):
            raise PreviewError("Service inventory is malformed; absence is unverified.")
        names.add(service["Name"])
    return app_name not in names


def stop_access(apps, number, endpoint, key, guard):
    for app_id, app_name in apps.items():
        if (not re.fullmatch(r"[A-Za-z0-9_-]+", app_id)
                or not re.fullmatch(rf"cashus-pr-{number}-(?:api|worker|migrator|nats)-[A-Za-z0-9_-]+", app_name)):
            raise PreviewError("Stop target lacks a verified PR owner.")
        guard()
        try:
            app = preview.dokploy_call(endpoint, key, "application.one", {"applicationId": app_id})
        except preview.NotFoundError:
            # A failed delete may remove the app record but leave its Docker service.
            app = None
        if app is not None:
            if app.get("applicationId") != app_id or app.get("appName") != app_name or app.get("serverId"):
                raise PreviewError("Stop target does not match owned local application state.")
            if queued_builds({app_id}, endpoint, key):
                raise PreviewError("A remote build is queued; cleanup must retry after it finishes.")
            if deployments_active(app_id, endpoint, key):
                raise PreviewError("Remote builds may still be active; cleanup must retry after they finish.")
        history = preview.dokploy_call(endpoint, key, "docker.getServiceContainersByAppName", {"appName": app_name})
        service_ids = set()
        for entry in history:
            task = preview.inspect_object(preview.dokploy_call(endpoint, key, "docker.getConfig", {"containerId": entry["containerId"]}))
            if task.get("ID") != entry["containerId"] or not re.fullmatch(r"[A-Za-z0-9_-]+", task.get("ServiceID", "")):
                raise PreviewError("Stop target task identity is unverified.")
            service_ids.add(task["ServiceID"])
        if not service_ids and service_absent(app_name, endpoint, key):
            guard()
            continue
        if len(service_ids) != 1:
            raise PreviewError("Stop target has no unambiguous service ID; retain state and inspect.")
        service_id = service_ids.pop()
        if app is not None:
            guard()
            preview.dokploy_call(endpoint, key, "application.stop", payload={"applicationId": app_id})
        service = preview.dokploy_call(endpoint, key, "docker.getConfig", {"containerId": service_id})
        if service in (None, "", [], {}):
            # The installed API also returns null on inspect errors, not only absence.
            raise PreviewError("Service absence is unverified; retain state and inspect before cleanup.")
        service = preview.inspect_object(service)
        if (service.get("ID") != service_id or service.get("Spec", {}).get("Name") != app_name
                or service.get("Spec", {}).get("Mode", {}).get("Replicated", {}).get("Replicas") != 0):
            raise PreviewError("Owned app access has not stopped; refusing database deletion.")
        tasks = preview.dokploy_call(endpoint, key, "docker.getServiceContainersByAppName", {"appName": app_name})
        if not isinstance(tasks, list):
            raise PreviewError("Owned task status is unknown; refusing database deletion.")
        for entry in tasks:
            task = preview.inspect_object(preview.dokploy_call(endpoint, key, "docker.getConfig", {"containerId": entry["containerId"]}))
            if (task.get("ID") != entry["containerId"] or task.get("ServiceID") != service.get("ID")
                    or task.get("Status", {}).get("State") not in ("complete", "failed", "shutdown", "rejected", "remove")):
                raise PreviewError("Owned app tasks have not stopped; retry cleanup after they drain.")
    guard()


def r2_request(config, method="GET", key="", query=None, body=None):
    host = config["r2_account_id"] + ".r2.cloudflarestorage.com"
    path = "/" + quote(config["state_bucket"], safe="") + "/" + quote(key, safe="/")
    query = "&".join(quote(k, safe="") + "=" + quote(v, safe="") for k, v in sorted((query or {}).items()))
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    digest = hashlib.sha256(body or b"").hexdigest()
    headers = {"host": host, "x-amz-content-sha256": digest, "x-amz-date": stamp}
    signed = ";".join(sorted(headers))
    canonical = method + "\n" + path + "\n" + query + "\n" + "".join(k + ":" + headers[k] + "\n" for k in sorted(headers)) + "\n" + signed + "\n" + digest
    scope = stamp[:8] + "/auto/s3/aws4_request"
    signing_key = ("AWS4" + preview.secret_env("R2_SECRET_ACCESS_KEY")).encode()
    for part in (stamp[:8], "auto", "s3", "aws4_request"):
        signing_key = hmac.new(signing_key, part.encode(), hashlib.sha256).digest()
    text = "AWS4-HMAC-SHA256\n" + stamp + "\n" + scope + "\n" + hashlib.sha256(canonical.encode()).hexdigest()
    signature = hmac.new(signing_key, text.encode(), hashlib.sha256).hexdigest()
    headers["Authorization"] = ("AWS4-HMAC-SHA256 Credential=" + preview.secret_env("R2_ACCESS_KEY_ID") + "/" + scope
                                + ", SignedHeaders=" + signed + ", Signature=" + signature)
    return preview.http_request("https://" + host + path + ("?" + query if query else ""), headers, method, body)


def state_objects(config, prefix="previews/"):
    objects, seen = {}, set()
    query = {"list-type": "2", "prefix": prefix}
    while True:
        try:
            root = ET.fromstring(r2_request(config, query=query))
        except ET.ParseError:
            raise PreviewError("State inventory response is invalid.") from None
        # R2 may include the standard S3 XML namespace.
        for element in root.iter():
            element.tag = element.tag.rsplit("}", 1)[-1]
        for entry in root.findall("Contents"):
            key = entry.findtext("Key")
            if not key:
                raise PreviewError("State inventory contains a missing object key.")
            objects[key] = entry.findtext("ETag")
        if root.findtext("IsTruncated") == "false":
            return objects
        token = root.findtext("NextContinuationToken")
        if root.findtext("IsTruncated") != "true" or not token or token in seen:
            raise PreviewError("State inventory pagination is incomplete; refusing cleanup discovery.")
        seen.add(token)
        query["continuation-token"] = token


def cleanup_receipt_key(number, generation):
    return f"previews/pr-{number}/cleanup/" + hashlib.sha256(generation.encode()).hexdigest()


def state_numbers(config):
    objects = state_objects(config)
    numbers = set()
    for key, generation in objects.items():
        match = re.fullmatch(r"previews/pr-([1-9][0-9]*)/terraform\.tfstate", key)
        if match:
            if not generation:
                raise PreviewError("State inventory lacks its generation; refusing cleanup discovery.")
            number = int(match[1])
            if cleanup_receipt_key(number, generation) not in objects:
                numbers.add(number)
    return numbers


def nats_startup_pending(resources):
    return (any(address not in resources for address in (
        "dokploy_application.nats", "dokploy_mount.nats", "terraform_data.nats_start"))
        or resources["terraform_data.nats_start"].get("tainted") is True)


class Infrastructure:
    def __init__(self, config, number, endpoint, key):
        self.config, self.number, self.endpoint, self.key = config, number, endpoint, key

    def run(self, command, current=None, guard=None, redeploy=False, guard_resources=None):
        args = SimpleNamespace(command=command, pr=self.number, confirm_pr=self.number, redeploy=redeploy,
                               branch=current.branch if current else None, requested_sha=current.sha if current else None,
                               guard_resources=guard_resources)
        recovery = Path(preview.__file__).resolve().parent.parent / ".preview" / f"pr-{self.number}"
        if command != "inspect" and any(recovery.glob("recovery-*.log")):
            raise preview.StateRecoveryError("Private recovery output exists; recover state before retrying mutations.")
        return preview.lifecycle(args, self.config, self.endpoint, self.key, guard=guard, quiet=True)

    def inspect(self):
        state = self.run("inspect")
        owned_resources(state, self.config, self.number)
        return state

    def apply(self, current, guard):
        state = self.inspect()
        resources = owned_resources(state, self.config, self.number)
        # Drain prior asynchronous builds before submitting another branch-HEAD release.
        self.wait_for_builds(resources, guard)
        repair_startup = nats_startup_pending(resources)
        retry = self.backend_failed(resources)

        def before_apply(prior):
            owned_resources(prior, self.config, self.number)
            guard()

        guard()
        self.run("apply", current, before_apply, redeploy=retry)
        self.wait_for_builds(owned_resources(self.inspect(), self.config, self.number), guard)
        if repair_startup:
            resources = owned_resources(self.inspect(), self.config, self.number)
            if not nats_startup_pending(resources) and self.backend_failed(resources):
                guard()
                self.run("apply", current, before_apply, redeploy=True)
                self.wait_for_builds(owned_resources(self.inspect(), self.config, self.number), guard)

    def backend_failed(self, resources):
        startup_pending = nats_startup_pending(resources)
        retry = False
        for resource in resources.values():
            if resource["type"] == "dokploy_application":
                try:
                    app = preview.dokploy_call(self.endpoint, self.key, "application.one", {"applicationId": resource["values"]["id"]})
                except preview.NotFoundError:
                    continue
                if app.get("applicationId") != resource["values"]["id"]:
                    raise PreviewError("Retry target does not match owned application state.")
                if resource["address"] == "dokploy_application.nats":
                    if app.get("applicationStatus") in ("error", "idle") and not startup_pending:
                        raise PreviewError("NATS requires operator recovery; workload retries cannot restart it.")
                    continue
                if app.get("applicationStatus") in ("error", "idle"):
                    retry = True
                    continue
                try:
                    retry |= runtime_state(app, self.endpoint, self.key) == "failed"
                except (PreviewError, preview.ProbeError, KeyError, TypeError, ValueError):
                    pass
        return retry and not startup_pending

    def wait_for_builds(self, resources, guard):
        deadline = time.monotonic() + 600
        while True:
            guard()
            app_ids = {r["values"]["id"] for r in resources.values() if r["type"] == "dokploy_application"}
            active = queued_builds(app_ids, self.endpoint, self.key) if app_ids else False
            for resource in resources.values():
                if resource["type"] == "dokploy_application":
                    active |= deployments_active(resource["values"]["id"], self.endpoint, self.key)
            if not active:
                return
            if time.monotonic() >= deadline:
                raise PreviewError("Remote builds remain active; retain state and retry after they finish.")
            time.sleep(10)

    def destroy(self, guard):
        state = self.inspect()
        resources = owned_resources(state, self.config, self.number)
        if not resources:
            self.record_cleanup(guard)
            return
        self.wait_for_builds(resources, guard)
        guard()
        if (any(address in resources for address in ("neon_branch.preview", "neon_endpoint.preview"))
                and "terraform_data.database_guard" not in resources):
            def before_arm(prior):
                owned_resources(prior, self.config, self.number)
                guard()

            self.run("arm-database-guard", guard=before_arm, guard_resources=resources)
            resources = owned_resources(self.inspect(), self.config, self.number)
        encrypted = None
        if resources:
            encrypted = r2_request(self.config, key=f"previews/pr-{self.number}/terraform.tfstate")
            envelope = json.loads(encrypted)
            if not envelope.get("encryption_version") or not envelope.get("encrypted_data") or "resources" in envelope:
                raise PreviewError("Remote state encryption is unverified; refusing cleanup.")
            r2_request(self.config, "PUT", key=f"previews/pr-{self.number}/backups/{secrets.token_hex(16)}.tfstate", body=encrypted)

        def before_destroy(prior):
            owned = owned_resources(prior, self.config, self.number)
            guard()
            # Saved-plan serial checks cover changes after this encrypted-byte comparison.
            if owned and (encrypted is None or r2_request(self.config, key=f"previews/pr-{self.number}/terraform.tfstate") != encrypted):
                raise PreviewError("State changed since its encrypted backup; replan before cleanup.")
            # Partial creates may fail before saving their final access barrier.
            if "terraform_data.access_guard" not in owned:
                apps = {r["values"]["id"]: r["values"]["app_name"] for r in owned.values()
                        if r["type"] == "dokploy_application" and r["address"] != "dokploy_application.nats"}
                stop_access(apps, self.number, self.endpoint, self.key, guard)
            guard()

        self.run("destroy", guard=before_destroy)
        self.record_cleanup(guard)

    def record_cleanup(self, guard):
        key = f"previews/pr-{self.number}/terraform.tfstate"

        def generation():
            objects = state_objects(self.config, prefix=key)
            if key in objects and not objects[key]:
                raise PreviewError("State generation is unknown; cleanup receipt withheld.")
            return objects.get(key)

        before = generation()
        if owned_resources(self.inspect(), self.config, self.number):
            raise PreviewError("Cleanup left resources in state; retry the retained state.")
        guard()
        if generation() != before:
            raise PreviewError("State changed during cleanup verification; receipt withheld.")
        if before:
            r2_request(self.config, "PUT", key=cleanup_receipt_key(self.number, before), body=b"")

    def report(self):
        state = self.inspect()
        resources = owned_resources(state, self.config, self.number)
        if not resources:
            return "No preview resources in state."
        base = self.config["settings"].get("base_domain", "cashus.online")
        frontend, api = f"https://pr-{self.number}.{base}", f"https://api-pr-{self.number}.{base}"
        lines = [f"Frontend: {frontend}", f"API: {api}"]
        requested = state.get("values", {}).get("outputs", {}).get("preview", {}).get("value", {}).get("requested_sha", "")
        if re.fullmatch(r"[0-9a-f]{40}", requested):
            lines.append(f"Last state-requested head: `{requested}`; not a verified deployed revision.")
        for role in ("nats", "api", "worker", "migrator"):
            address = "dokploy_application.nats" if role == "nats" else f'dokploy_application.workload["{role}"]'
            resource = resources.get(address)
            status, runtime = "unknown", "unknown"
            if resource:
                try:
                    app = preview.dokploy_call(self.endpoint, self.key, "application.one", {"applicationId": resource["values"]["id"]})
                    if app.get("applicationId") != resource["values"]["id"]:
                        raise PreviewError("Component identity does not match state.")
                    status = app.get("applicationStatus")
                    if status not in ("idle", "running", "done", "error"):
                        status = "unknown"
                    runtime = runtime_state(app, self.endpoint, self.key)
                except (PreviewError, preview.ProbeError, KeyError, TypeError, ValueError):
                    runtime = "unknown"
            lines.append(f"{role}: deployment {status}; runtime {runtime}; observed build revision unknown")
        migration = "unknown"
        migrator = resources.get('dokploy_application.workload["migrator"]')
        if migrator:
            from dokploy_diagnostics import check_migrator
            _, evidence = check_migrator(os.environ, migrator["values"]["id"])
            # This diagnostic returns fixed text and checked numeric fields, never raw metadata.
            migration = evidence
        lines.append("Migration: " + migration + " Requested-release completion remains unknown.")
        deployment = resources.get("vercel_deployment.preview")
        if deployment:
            identifier = quote(deployment["values"]["id"], safe="")
            query = urlencode({"teamId": self.config["settings"]["vercel_team_id"]})
            status, revision = "unknown", "unknown"
            try:
                metadata = preview.json_api(f"https://api.vercel.com/v13/deployments/{identifier}?{query}",
                                            {"Authorization": "Bearer " + preview.secret_env("VERCEL_API_TOKEN")})
                if not isinstance(metadata, dict) or not isinstance(metadata.get("meta", {}), dict):
                    raise PreviewError("Frontend metadata is malformed; revision remains unknown.")
                observed = metadata.get("meta", {}).get("githubCommitSha", "")
                revision = observed if re.fullmatch(r"[0-9a-f]{40}", observed) else "unknown"
                observed = metadata.get("readyState")
                status = observed if observed in ("QUEUED", "BUILDING", "READY", "ERROR", "CANCELED") else "unknown"
            except (PreviewError, KeyError, TypeError, ValueError):
                pass
            lines.append(f"Frontend build: {status}; observed revision {revision}")
        for label, url in (("Frontend HTTPS", frontend), ("API readiness", api + "/readyz")):
            try:
                preview.http_request(url, {})
                status = "passed"
            except PreviewError:
                status = "not ready"
            lines.append(f"{label}: {status}")
        lines.append("Release incomplete: migration association is unverified; deployment records alone do not prove readiness.")
        return "\n\n".join(lines)


class Changed(Exception):
    """The PR changed at an execution boundary; resolve it again."""

    def __init__(self, current):
        super().__init__("The PR changed at an execution boundary.")
        self.current = current


def reconcile(github, infra, number, cleanup_only=False, dry_run=False):
    if not dry_run and github.recovery_required(number):
        raise PreviewError("State recovery is required; refusing further mutation.")
    started = False
    observed = None
    for _ in range(5):
        current = observed if observed is not None else github.current(number)
        observed = None
        if cleanup_only and current.action != "destroy":
            if started:
                github.comment(number, "Cleanup stopped after observing that the PR reopened. Existing state retained.")
            return
        if dry_run:
            state = infra.inspect()
            addresses = [resource["address"] for resource in state.get("values", {}).get("root_module", {}).get("resources", [])]
            print(json.dumps({"pr": number, "action": current.action, "resources": sorted(addresses), "dry_run": True}))
            return

        def guard():
            observed = github.current(number)
            if observed != current:
                raise Changed(observed)

        metadata = (f"\nRequested branch: <code>{escape(current.branch)}</code>\nRequested head: `{current.sha}` (branch HEAD builds, not a deployed-SHA guarantee)."
                    if current.sha else "")
        try:
            if current.action == "retain":
                status = infra.report()
                guard()
                if status != "No preview resources in state." or started:
                    github.comment(number, "Preview retained; no deployment while draft or ineligible.\n" + status)
                return
            # Persist before mutation: interruption or a later comment failure cannot erase the barrier.
            github.comment(number, RECOVERY_MARKER + "\n" + ("Preview cleanup in progress." if current.action == "destroy"
                                    else "Preview deployment in progress.") + metadata)
            started = True
            if current.action == "destroy":
                infra.destroy(guard)
                result = "OpenTofu cleanup finished; app access stopped. Runtime-object removal remains unverified; encrypted state and backups retained. Inspect Docker remnants before closing cleanup acceptance."
            else:
                infra.apply(current, guard)
                result = infra.report()
            guard()
            github.comment(number, result + metadata)
            return
        except Changed as changed:
            observed = changed.current
            continue
        except preview.StateRecoveryError:
            github.comment(number, RECOVERY_MARKER + "\nPreview incomplete: state recovery required. Do not retry apply or cleanup until you recover and verify the existing encrypted state.")
            raise
        except (PreviewError, preview.ProbeError, OSError, ValueError, TypeError, KeyError, AttributeError):
            # Re-check before reporting a failed older release over a newer PR state.
            if github.current(number) != current:
                continue
            details = "Component checks unavailable; inspect the retained state."
            try:
                details = infra.report()
            except (PreviewError, preview.ProbeError, OSError, ValueError, TypeError, KeyError, AttributeError):
                pass
            if github.current(number) != current:
                continue
            github.comment(number, "Preview incomplete: deployment or cleanup failed. State retained; inspect the trusted run.\n" + details + metadata)
            raise PreviewError("PR preview incomplete; raw errors withheld. Retain state and inspect before retry.") from None
    github.comment(number, "PR kept changing at safe execution boundaries; state retained. A later run will reconcile current metadata.")
    raise PreviewError("PR kept changing; state retained. A later event or reconciliation must retry.")


def github_client():
    return GitHub(os.environ.get("GITHUB_REPOSITORY", REPOSITORY), preview.secret_env("GITHUB_TOKEN"))


def closed_check(number):
    if os.environ.get("CASHUS_PREVIEW_AUTOMATION") == "1" and github_client().current(number).action != "destroy":
        raise PreviewError("PR is no longer closed; retaining its database and remaining resources.")


def discover(github, config, dispatch=False, dry_run=False, cleanup_only=False):
    numbers = state_numbers(config)
    if not cleanup_only:
        page = 1
        while True:
            pulls = github.api(f"/pulls?state=open&per_page=100&page={page}")
            numbers.update(int(pr["number"]) for pr in pulls)
            if len(pulls) < 100:
                break
            page += 1
    unverified = []
    if cleanup_only:
        closed = set()
        for number in sorted(numbers):
            try:
                if github.current(number, cleanup_only=True).action == "destroy":
                    closed.add(number)
            except (PreviewError, preview.ProbeError, OSError, ValueError, TypeError, KeyError, AttributeError):
                unverified.append(number)
                print(f"PR {number}: status unverified; cleanup dispatch skipped.", file=sys.stderr)
        numbers = closed
    failed_dispatches = []
    for number in sorted(numbers):
        if dispatch and not dry_run:
            try:
                github.api("/actions/workflows/preview.yml/dispatches", "POST", {
                    "ref": "main", "inputs": {"pr": str(number), "dry_run": "false", "cleanup_only": str(cleanup_only).lower()}})
            except (PreviewError, preview.ProbeError, OSError, ValueError, TypeError, KeyError, AttributeError):
                failed_dispatches.append(number)
                print(f"PR {number}: workflow dispatch outcome unverified.", file=sys.stderr)
    print(json.dumps({"prs": sorted(numbers), "dry_run": dry_run,
                      "unverified_prs": unverified, "failed_dispatch_prs": failed_dispatches}))
    if unverified or failed_dispatches:
        raise PreviewError("Some PR lookups or workflow dispatches failed; see the reported PR numbers.")


def canonical_pr(value):
    if not re.fullmatch(r"[1-9][0-9]*", value):
        raise argparse.ArgumentTypeError("Use a positive PR number without signs, spaces or leading zeroes.")
    return int(value)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("reconcile", "discover", "validate-pr", "internal-stop", "internal-closed-check"))
    parser.add_argument("--config")
    parser.add_argument("--pr", type=canonical_pr)
    parser.add_argument("--cleanup-only", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--dispatch", action="store_true")
    args = parser.parse_args()
    try:
        if sys.version_info < (3, 12):
            raise PreviewError("Use Python 3.12 or newer.")
        if any(name.startswith("TF_LOG") and value for name, value in os.environ.items()):
            raise PreviewError("Unset TF_LOG variables; provider diagnostics can expose secrets.")
        if args.command == "validate-pr":
            if args.pr is None:
                raise PreviewError("Supply a positive --pr number.")
            print(args.pr)
            return 0
        if args.command.startswith("internal-"):
            number = int(preview.secret_env("PREVIEW_PR_NUMBER"))
            if number < 1:
                raise PreviewError("PR number must be positive.")
            if args.command == "internal-closed-check":
                closed_check(number)
            else:
                targets = json.loads(preview.secret_env("PREVIEW_STOP_APPS"))
                if not isinstance(targets, dict) or set(targets) != {"api", "worker", "migrator"}:
                    raise PreviewError("Stop targets must contain the three owned backend roles.")
                apps = {app["id"]: app["name"] for app in targets.values()}
                if len(apps) != 3:
                    raise PreviewError("Stop target identities must be distinct.")
                stop_access(apps, number, preview.secret_env("DOKPLOY_ENDPOINT"), preview.secret_env("DOKPLOY_API_KEY"),
                            lambda: closed_check(number))
            return 0
        if not args.config:
            raise PreviewError("Supply --config with trusted public inputs.")
        config = preview.load_config(args.config)
        github = github_client()
        if args.command == "discover":
            discover(github, config, args.dispatch, args.dry_run, args.cleanup_only)
        else:
            if not args.pr or args.pr < 1:
                raise PreviewError("Supply a positive --pr number.")
            # Internal destroy hooks also re-check closure while OpenTofu holds its native lock.
            os.environ["CASHUS_PREVIEW_AUTOMATION"] = "1"
            with preview.dokploy_proxy(preview.secret_env("DOKPLOY_HOST"), os.environ) as (endpoint, key):
                reconcile(github, Infrastructure(config, args.pr, endpoint, key), args.pr, args.cleanup_only, args.dry_run)
        return 0
    except (PreviewError, preview.ProbeError, OSError, ValueError, TypeError, KeyError, AttributeError, ET.ParseError, subprocess.SubprocessError):
        print("PR preview operation incomplete; raw output withheld. Retain state and inspect the trusted run.", file=sys.stderr)
    except KeyboardInterrupt:
        print("Interrupted; remote builds may continue. Retain state and reconcile after they finish.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
