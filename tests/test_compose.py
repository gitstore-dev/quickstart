"""Daemon-free checks for the dev/prod Compose contract."""

import json
import os
from pathlib import Path
import subprocess
import unittest


ROOT = Path(__file__).resolve().parents[1]
SECRETS = (
    "HYDRA_DB_PASSWORD", "HYDRA_SECRETS_SYSTEM", "HYDRA_SECRETS_COOKIE",
    "GITSTORE_OIDC_CLIENT_SECRET", "KRATOS_DB_PASSWORD", "KRATOS_SECRETS_COOKIE",
    "KRATOS_SECRETS_DEFAULT", "KRATOS_UI_COOKIE_SECRET", "KRATOS_UI_CSRF_SECRET",
)


def compose(profile="dev", proxy="none", operator=True, tag="latest", cluster_prefix="172.30.11"):
    env = os.environ.copy()
    env["GITSTORE_TAG"] = tag
    env["SCYLLA_CLUSTER_SUBNET_PREFIX"] = cluster_prefix
    env["COMPOSE_ENV_FILES"] = str(ROOT / "env.example")
    env.update({name: "test-only-" + "a" * 32 for name in SECRETS})
    env["GITSTORE_PROXY_OPERATOR_USERNAME"] = "operator" if operator else ""
    env["GITSTORE_PROXY_OPERATOR_PASSWORD_HASH"] = (
        "$2a$14$Zkx19XLiW6VYouLHR5NmfOFU0z2GTNmpkT/5qqR7hx4IjWJPDhjvG"
        if operator else ""
    )
    return subprocess.run(
        ["make", "--no-print-directory", "-s", "config", f"PROFILE={profile}", f"PROXY={proxy}"],
        cwd=ROOT, env=env, text=True, capture_output=True,
    )


def resolved_config(result):
    conversion = subprocess.run(
        ["docker", "compose", "--profile", "local", "-f", "-", "config",
         "--format", "json", "--no-interpolate"],
        input=result.stdout, cwd=ROOT, text=True, capture_output=True,
    )
    if conversion.returncode:
        raise AssertionError(conversion.stderr)
    return json.loads(conversion.stdout)


class ComposeProfilesTest(unittest.TestCase):
    def test_dev_and_prod_with_and_without_proxy(self):
        for profile in ("dev", "prod"):
            for proxy in ("none", "caddy"):
                with self.subTest(profile=profile, proxy=proxy):
                    result = compose(profile, proxy)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    resolved = resolved_config(result)
                    services = resolved["services"]
                    api = services["api"]
                    configs = ["/etc/gitstore/gitstore.toml"]

                    if profile == "dev":
                        self.assertNotIn("scylla-1", services)
                        self.assertNotIn("hydra", services)
                    else:
                        configs.append("/etc/gitstore/prod/gitstore.prod.toml")
                        self.assertIn("scylla-1", services)
                        self.assertIn("scylla-2", services)
                        self.assertIn("scylla-3", services)
                        self.assertIn("hydra", services)
                        self.assertIn("kratos", services)
                        self.assertIn("kratos-selfservice-ui", services)
                        self.assertEqual(services["hydra"]["image"], "oryd/hydra:v26.2.0")
                        self.assertEqual(services["kratos"]["image"], "oryd/kratos:v26.2.0")
                        self.assertEqual(services["kratos-selfservice-ui"]["image"],
                                         "oryd/kratos-selfservice-ui-node:v26.2.0")
                        self.assertEqual(
                            services["kratos"]["command"],
                            ["serve", "--config",
                             "/etc/config/kratos/kratos.yml,/etc/config/kratos/gitstore-hooks.yml",
                             "--dev", "--watch-courier"],
                        )
                        kratos_mounts = {
                            volume["target"] for volume in services["kratos"]["volumes"]
                        }
                        self.assertIn("/etc/config/kratos/gitstore-hooks.yml", kratos_mounts)
                        self.assertIn("/etc/config/kratos/webhook.jsonnet", kratos_mounts)
                        self.assertIn("/etc/config/kratos/staff.schema.json", kratos_mounts)
                        self.assertIn("/etc/config/kratos/serviceaccount.schema.json", kratos_mounts)
                        self.assertIn("scylla-init", api["depends_on"])
                        self.assertEqual(resolved["networks"]["gitstore"]["ipam"]["config"],
                                         [{"subnet": "172.30.11.0/24"}])
                        for i in range(1, 4):
                            self.assertEqual(
                                services[f"scylla-{i}"]["networks"]["gitstore"]["ipv4_address"],
                                f"172.30.11.{10 + i}",
                            )
                            self.assertEqual(
                                next(v for v in services[f"scylla-{i}"]["volumes"]
                                     if v["target"] == "/var/lib/scylla")["source"],
                                f"scylla-{i}-data",
                            )

                    self.assertEqual(api["command"], ["/app/api"] + [
                        arg for path in configs for arg in ("--config-file", path)
                    ] + ["--serviceaccount-signing-key-file", "/run/secrets/serviceaccount-signing-key"])
                    self.assertEqual(api["healthcheck"]["test"],
                                     ["CMD", "/app/api", "gitctl", "healthcheck"])
                    if profile == "prod":
                        enrollment = services["serviceaccount-enrollment"]
                        self.assertEqual(enrollment["command"][:3],
                                         ["/app/api", "gitctl", "enroll-serviceaccount"])
                        self.assertEqual(enrollment["user"], "0:0")
                        self.assertEqual(
                            enrollment["depends_on"]["controller-credential-bootstrap"]["condition"],
                            "service_completed_successfully",
                        )
                        self.assertEqual(
                            enrollment["command"][enrollment["command"].index("--identity-output-path") + 1],
                            "/run/controller-bootstrap/serviceaccount.toml",
                        )
                    else:
                        self.assertNotIn("serviceaccount-enrollment", services)
                    controller = services["controller-manager"]
                    self.assertEqual(controller["command"], ["/app/controller-manager"] + [
                        arg for path in configs for arg in ("--config-file", path)
                    ])
                    self.assertNotIn("extra_hosts", controller)
                    self.assertNotIn("GITSTORE_API__AUTHENTICATION__OIDC__ISSUER_URI",
                                     controller.get("environment", {}))
                    self.assertFalse(any(v.get("target") == "/run/proxy-ca"
                                         for v in controller["volumes"]))
                    for name, component, volume in (
                        ("api-credential-bootstrap", "api", ["api-serviceaccount-secrets"]),
                        ("controller-credential-bootstrap", "controller", [
                            "controller-serviceaccount-secrets",
                            "controller-serviceaccount-public-keys",
                        ]),
                    ):
                        preparation = services[name]
                        self.assertEqual(preparation["image"], api["image"])
                        self.assertEqual(preparation["user"], "0:0")
                        self.assertNotIn("build", preparation)
                        self.assertEqual(preparation["command"][:4],
                                         ["/app/api", "gitctl", "bootstrap", component])
                        self.assertEqual(preparation["network_mode"], "none")
                        self.assertEqual([v["source"] for v in preparation["volumes"]], volume)

                    if proxy == "caddy":
                        published = {
                            name: sorted(int(p["published"]) for p in service.get("ports", []))
                            for name, service in services.items() if service.get("ports")
                        }
                        self.assertEqual(published, {"proxy": [80, 443]})
                        self.assertFalse(any(v.get("target") == "/data" for v in api["volumes"]))
                        self.assertFalse(any(v.get("target") == "/run/proxy-ca"
                                             for v in services["controller-manager"]["volumes"]))
                        if profile == "prod":
                            self.assertIn(
                                "/run/proxy-ca",
                                [v.get("target") for v in api["volumes"]],
                            )
                            self.assertEqual(
                                api["environment"]["GITSTORE_API__AUTHENTICATION__OIDC__ISSUER_URI"],
                                "https://localhost/sso/",
                            )
                            self.assertEqual(api["depends_on"]["proxy"]["condition"],
                                             "service_healthy")
                    else:
                        self.assertEqual(
                            {name: sorted(int(p["published"]) for p in service.get("ports", []))
                             for name, service in services.items() if service.get("ports")},
                            {"api": [4000, 9000]} if profile == "dev" else {
                                "api": [4000, 9000], "hydra": [4444], "kratos": [4433],
                                "kratos-selfservice-ui": [4455], "oidc-bridge": [4445],
                                "mailslurper": [4436, 4437],
                            },
                        )

    def test_prod_uses_oidc_and_proxy_operator_only_when_needed(self):
        for proxy, operator, success in (("caddy", False, False), ("caddy", True, True),
                                         ("none", False, True)):
            with self.subTest(proxy=proxy, operator=operator):
                result = compose("prod", proxy, operator)
                self.assertEqual(result.returncode == 0, success, result.stderr)

    def test_prod_scylla_nodes_use_distinct_racks(self):
        result = compose("prod")
        self.assertEqual(result.returncode, 0, result.stderr)
        services = resolved_config(result)["services"]

        rack_arguments = []
        for i in range(1, 4):
            with self.subTest(node=i):
                command = services[f"scylla-{i}"]["command"]
                rack_arguments.extend(arg for arg in command if arg.startswith("--rack="))
                self.assertIn("--dc=datacenter1", command)
                self.assertIn(f"--rack=rack{i}", command)
                self.assertIn("--endpoint-snitch=GossipingPropertyFileSnitch", command)
        self.assertEqual(rack_arguments, ["--rack=rack1", "--rack=rack2", "--rack=rack3"])

    def test_invalid_profile_and_proxy_are_rejected(self):
        for selector, value, message in (("PROFILE", "typo", "PROFILE must be"),
                                         ("PROXY", "typo", "PROXY must be")):
            with self.subTest(selector=selector):
                result = subprocess.run(
                    ["make", "--no-print-directory", "-s", "config", f"{selector}={value}"],
                    cwd=ROOT, text=True, capture_output=True,
                )
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(message, result.stderr)


if __name__ == "__main__":
    unittest.main()
