"""Fixture provenance and privacy checks. No provider or network access."""

from copy import deepcopy
import json
from pathlib import Path
import re
import unittest

import preview

CONTRACTS = Path(__file__).parent / "fixtures" / "preview"


def load_contract(name):
    return json.loads((CONTRACTS / (name + ".json")).read_text())


class PreviewContractFixtureTest(unittest.TestCase):
    def assert_sample_safe(self, value):
        # Allow projections only: raw inspect Config/Env, auth headers and logs must fail.
        keys = {
            "application", "applicationId", "appName", "applicationStatus", "deploy_result",
            "service_tasks", "containerId", "task", "ID", "ServiceID", "Status", "State",
            "ContainerStatus", "ContainerID", "service", "Spec", "Name", "container", "Id",
            "Running", "Health", "deployment", "deploymentId", "title", "status",
            "domain", "verified", "alias_failure", "body", "error", "code",
        }
        if isinstance(value, dict):
            self.assertLessEqual(set(value), keys)
            for child in value.values():
                self.assert_sample_safe(child)
        elif isinstance(value, list):
            for child in value:
                self.assert_sample_safe(child)
        elif isinstance(value, str):
            self.assertTrue(value in {"running", "done", "error", "healthy", "cert_missing"}
                            or re.fullmatch(r"fixture-[a-z]+(?:-[a-z]+)*", value),
                            "Samples require enum values or invented fixture-* identifiers")
        else:
            self.assertTrue(value is None or type(value) is bool or type(value) is int and value == 400)

    def test_fixtures_are_versioned_public_source_projections_not_captures(self):
        self.assertEqual({p.name for p in CONTRACTS.iterdir()},
                         {"dokploy-v0.31.9.json", "vercel-v5.9.1.json"})
        for name, kind in (("dokploy-v0.31.9", "source-derived"),
                           ("vercel-v5.9.1", "synthetic-scenario")):
            with self.subTest(fixture=name):
                fixture = load_contract(name)
                self.assertEqual(set(fixture), {"kind", "versions", "scope", "sources",
                                                "derivation", "parent_observations", "data"})
                self.assertEqual(fixture["kind"], kind)
                self.assertIn("not", fixture["scope"])
                self.assertTrue(fixture["derivation"])
                self.assertTrue(fixture["parent_observations"])
                for url in fixture["sources"].values():
                    self.assertRegex(url, r"^https://github\.com/(?:Dokploy/dokploy/blob/v0\.31\.9/"
                                     r"|moby/moby/blob/v28\.0\.0/"
                                     r"|vercel/terraform-provider-vercel/blob/v5\.9\.1/)[A-Za-z0-9_./-]+$")
                self.assert_sample_safe(fixture["data"])
                self.assertNotRegex(json.dumps(fixture), r"(?i)authorization|x-api-key|cf-access-client|"
                                    r"-----BEGIN|(?:password|token|secret)\s*[\"']?\s*[:=]|"
                                    r"\$\{\{|config\.local\.json|\.envrc")

    def test_fixture_versions_match_the_preview_pins(self):
        pins = (CONTRACTS.parents[2] / "infra/preview/versions.tf").read_text()
        dokploy = load_contract("dokploy-v0.31.9")["versions"]
        vercel = load_contract("vercel-v5.9.1")["versions"]
        self.assertEqual(dokploy["dokploy"], preview.DOKPLOY_VERSION)
        for provider, version in (("dokploy", dokploy["dokploy_provider"]),
                                  ("vercel", vercel["vercel_provider"])):
            self.assertRegex(pins, provider + r"\s*=\s*\{[^}]*version\s*=\s*\"= "
                             + re.escape(version) + r'"')

    def test_inspect_identity_casing_and_links_match_the_contract(self):
        data = load_contract("dokploy-v0.31.9")["data"]
        self.assertEqual(set(data["task"]), {"ID", "ServiceID", "Status"})
        self.assertEqual(set(data["service"]), {"ID", "Spec"})
        self.assertEqual(set(data["container"]), {"Id", "State"})
        self.assertEqual(data["service_tasks"][0]["containerId"], data["task"]["ID"])
        self.assertEqual(data["task"]["ServiceID"], data["service"]["ID"])
        self.assertEqual(data["task"]["Status"]["ContainerStatus"]["ContainerID"], data["container"]["Id"])
        self.assertEqual(data["application"]["appName"], data["service"]["Spec"]["Name"])
        self.assertEqual(set(data["deployment"]), {"applicationId", "deploymentId", "title", "status"})
        self.assertEqual(data["deployment"]["applicationId"], data["application"]["applicationId"])

    def test_privacy_guard_rejects_raw_config_auth_logs_and_real_identifiers(self):
        data = load_contract("dokploy-v0.31.9")["data"]
        for target, extra in (
            ("application", {"env": "FIXTURE_PASSWORD=not-a-real-password"}),
            ("container", {"Config": {"Env": ["FIXTURE_PASSWORD=not-a-real-password"]}}),
            ("container", {"Health": {"Log": [{"Output": "private-inspect-output"}]}}),
            ("application", {"Authorization": "Bearer not-a-real-token"}),
            ("application", {"config": {"accountId": "not-a-real-account"}}),
            ("application", {"applicationId": "not-a-fixture-identifier"}),
        ):
            with self.subTest(target=target, fields=list(extra)):
                sample = deepcopy(data)
                sample[target].update(extra)
                with self.assertRaises(AssertionError):
                    self.assert_sample_safe(sample)


if __name__ == "__main__":
    unittest.main()
