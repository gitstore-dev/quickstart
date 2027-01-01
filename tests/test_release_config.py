"""Regression checks for the GitStore 0.1.0-alpha.12 configuration contract."""

import json
from pathlib import Path
import tomllib
import unittest


ROOT = Path(__file__).resolve().parents[1]


class ReleaseConfigTest(unittest.TestCase):
    def test_base_config_uses_current_schema(self):
        with (ROOT / "configs/gitstore.toml").open("rb") as config_file:
            config = tomllib.load(config_file)

        self.assertEqual(config["git_service"]["grpc_port"], 50051)
        self.assertEqual(config["api"]["admin_port"], 4000)
        self.assertEqual(config["api"]["storefront_port"], 4001)
        self.assertEqual(config["api"]["datastore"]["provider"], "simple")
        self.assertEqual(config["api"]["authentication"]["simple"]["users_file"],
                         "/etc/gitstore/users.yaml")
        self.assertEqual(config["api"]["authentication"]["simple"]["jwt"], {
            "secret": "local-development-jwt-secret-at-least-32-characters",
            "ttl": "24h",
            "issuer": "https://id.gitstore.dev",
            "refresh_grace": "60s",
        })
        self.assertEqual(config["api"]["authentication"]["provider"]["chain"],
                         ["simple", "serviceaccount", "anonymous"])
        self.assertEqual(config["grpc_auth"]["hmac_secret"], "local-development-grpc-hmac-secret")
        self.assertEqual(config["push_limits"], {"max_pack_size": "512MiB", "max_file_size": "100MiB"})
        self.assertNotIn("features", config)
        self.assertNotIn("datastore", config)
        self.assertNotIn("port", config["api"])

    def test_admin_graphql_consumers_use_the_named_admin_endpoint(self):
        config = (ROOT / "configs/gitstore.toml").read_text()
        compose = (ROOT / "compose.yml").read_text()
        caddy = (ROOT / "configs/proxy/Caddyfile").read_text()

        self.assertIn('api_uri = "http://api:4000/admin/graphql"', config)
        self.assertIn("./configs:/etc/gitstore:ro", compose)
        self.assertIn("${API_CONFIG_ARGS:---config-file /etc/gitstore/gitstore.toml}", compose)
        self.assertIn("rewrite * /admin/graphql", caddy)
        self.assertNotIn("rewrite * /graphql", caddy)

    def test_prod_profile_uses_scylla_oidc_opa_and_kratos_userdir(self):
        with (ROOT / "configs/prod/gitstore.prod.toml").open("rb") as config_file:
            config = tomllib.load(config_file)

        self.assertEqual(config["api"]["datastore"]["provider"], "scylla")
        self.assertEqual(
            config["api"]["datastore"]["scylla"]["hosts"].split(","),
            ["scylla-1:9042", "scylla-2:9042", "scylla-3:9042"],
        )
        self.assertEqual(config["api"]["watch"]["journal"]["retention"], "168h")
        self.assertEqual(config["api"]["watch"]["journal"]["cdc"]["confidence_window"], "500ms")
        self.assertIn("oidc", config["api"]["authentication"]["provider"]["chain"])
        self.assertEqual(config["api"]["authorization"]["provider"], "opa")
        self.assertTrue(config["api"]["authorization"]["opa"]["writes_enabled"])
        self.assertEqual(config["api"]["userdir"]["provider"], "kratos")
        self.assertEqual(config["api"]["userdir"]["kratos"]["admin_uri"], "http://kratos:4434")
        self.assertEqual(config["api"]["userdir"]["kratos"]["webhook_uri"], "http://0.0.0.0:8085")

    def test_kratos_registration_uses_a_supported_customer_profile(self):
        kratos = (ROOT / "configs/oidc/kratos/kratos.yml").read_text()
        schema = json.loads((ROOT / "configs/oidc/kratos/identity.schema.json").read_text())
        staff_schema = json.loads((ROOT / "configs/oidc/kratos/staff.schema.json").read_text())
        serviceaccount_schema = json.loads(
            (ROOT / "configs/oidc/kratos/serviceaccount.schema.json").read_text()
        )
        hooks = (ROOT / "configs/oidc/kratos/gitstore-hooks.yml").read_text()
        webhook = (ROOT / "configs/oidc/kratos/webhook.jsonnet").read_text()

        self.assertIn("version: v26.2.0", kratos)
        self.assertIn("default_schema_id: customer", kratos)
        self.assertIn("- id: staff", kratos)
        self.assertIn("- id: customer", kratos)
        self.assertIn("- id: serviceAccount", kratos)
        self.assertIn("smtps://mailslurper:1025/?skip_ssl_verify=true", kratos)
        self.assertNotIn("test:test@", kratos)
        self.assertEqual(schema["title"], "GitStore Customer")
        self.assertEqual(staff_schema["title"], "GitStore Staff")
        self.assertEqual(serviceaccount_schema["title"], "GitStore ServiceAccount")
        self.assertEqual(schema["properties"]["traits"]["required"], ["username", "email"])
        self.assertIn("/internal/userdir/kratos/registration", hooks)
        self.assertIn("/internal/userdir/kratos/settings-password", hooks)
        self.assertIn("/internal/userdir/kratos/settings", hooks)
        self.assertIn("metadata_admin", webhook)

    def test_policy_uses_v1beta1_controller_permissions(self):
        policy = (ROOT / "configs/policy.yaml").read_text()
        self.assertIn("apiVersion: rbac.authorization.gitstore.dev/v1beta1", policy)
        self.assertIn("kind: RbacLocalConfiguration", policy)
        self.assertIn(
            "resources: [namespace, repository, categoryTaxonomy, product, productVariant, collection, file, translation]",
            policy,
        )
        self.assertIn(
            "resources: [namespace/status, repository/status, categoryTaxonomy/status, product/status, productVariant/status, file/status, translation/status]",
            policy,
        )
        self.assertIn("verbs: [purge]", policy)
        self.assertIn("resources: [product/management]", policy)
        self.assertIn("verbs: [read, list]", policy)

    def test_bootstrap_supports_the_shell_free_api_image(self):
        compose = (ROOT / "compose.yml").read_text()
        self.assertIn("--serviceaccount-signing-key-file /run/secrets/serviceaccount-signing-key", compose)
        self.assertNotIn("/app/gitctl", compose)
        self.assertNotIn("/bin/sh", compose)
        self.assertNotIn("build:", compose)
        self.assertIn("/run/controller-secrets/gitstore-controller-manager-signing-key", compose)
        self.assertIn("/run/controller-secrets/gitstore-controller-manager-signing-key.json", compose)
        self.assertIn("/run/controller-public-keys/gitstore-controller-manager-public-key.pem", compose)
        self.assertNotIn("/run/controller-bootstrap/serviceaccount.toml", compose)


if __name__ == "__main__":
    unittest.main()
