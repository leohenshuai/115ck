"""Offline privacy regressions using synthetic inputs and mocked Keychain/network."""
import base64
import io
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import zipfile

from test_storage_safety import load_backend


class PrivacyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.backend = load_backend()

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_keychain_migration_verifies_before_removing_file(self):
        p = self.backend
        path = self.root / "fixture.json"
        original = {"cookie": "synthetic-only"}
        path.write_text(json.dumps(original), encoding="utf-8")
        store = Mock()
        store.read.side_effect = [None, b"bad readback"]
        with patch.object(p, "CONFIG_KEYCHAIN", store):
            with self.assertRaisesRegex(RuntimeError, "回读失败"):
                p._read_private_config(path)
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")), original)
        secured = {}
        store = SimpleNamespace(read=secured.get, write=secured.__setitem__)
        with patch.object(p, "CONFIG_KEYCHAIN", store):
            self.assertEqual(p._read_private_config(path), original)
            self.assertFalse(path.exists())
            self.assertEqual(p._read_private_config(path), original)
            p._clear_private_config(path)
            self.assertEqual(p._read_private_config(path), {})

    def test_cli_never_reads_or_overwrites_legacy_file_by_default(self):
        p = self.backend
        path = self.root / "fixture.json"
        path.write_text('{"legacy":true}', encoding="utf-8")
        with patch.object(p, "CONFIG_KEYCHAIN", None), patch.object(p, "EMBEDDED_MODE", False), \
                patch.object(p, "ALLOW_CLI_PLAINTEXT_CONFIG", False), patch.object(p, "_CLI_PRIVATE_CONFIGS", {}):
            self.assertEqual(p._read_private_config(path), {})
            p._write_private_config(path, {"in_memory": True})
            self.assertEqual(p._read_private_config(path), {"in_memory": True})
            p._clear_private_config(path)
        self.assertEqual(path.read_text(encoding="utf-8"), '{"legacy":true}')

    def test_default_zip_has_no_user_details(self):
        p = self.backend
        params = {"frontend_logs": "synthetic-directory.mkv", "client": {"user_agent": "synthetic-device"}}
        with patch.object(p, "_diagnostic_db_counts", return_value={}), \
                patch.object(p, "_diagnostic_file_states", return_value={}), \
                patch.object(p, "_record_diagnostic"), \
                patch.object(p, "_failure_rows", return_value=[{"item": {"original": "synthetic-file.mkv"}}]) as failures:
            response = p.build_diagnostic_zip(params)
            failures.assert_not_called()
            with zipfile.ZipFile(io.BytesIO(base64.b64decode(response["data_base64"]))) as archive:
                self.assertEqual(archive.namelist(), ["诊断摘要.json"])
                self.assertNotIn("synthetic", archive.read("诊断摘要.json").decode())
            response = p.build_diagnostic_zip(dict(params, detailed=True))
            with zipfile.ZipFile(io.BytesIO(base64.b64decode(response["data_base64"]))) as archive:
                self.assertIn("synthetic-device", archive.read("客户端信息.json").decode())
                self.assertIn("synthetic-file.mkv", archive.read("整理失败摘要.json").decode())

    def test_optional_vault_diagnostics_only_include_allowlisted_rows(self):
        p = self.backend
        prefix = "2026-12-15 11:46:02 +0000 "
        (self.root / "embedded_boot.log").write_text("\n".join(prefix + line for line in [
            "vault-diag: keychain-read -25300", "vault-diag: missing-no-create",
            "vault-diag: verifier-failed CK=synthetic-secret", "vault: unrelated synthetic-secret",
            "vault-diag: verifier-ok",
        ]) + "\n")
        with patch.object(p, "BASE_DIR", str(self.root)), patch.object(p, "EMBEDDED_MODE", True), \
                patch.object(p, "_diagnostic_db_counts", return_value={}), \
                patch.object(p, "_diagnostic_file_states", return_value={}), \
                patch.object(p, "_record_diagnostic"), patch.object(p, "_failure_rows", return_value=[]):
            for detailed in (False, True):
                response = p.build_diagnostic_zip({"detailed": detailed})
                with zipfile.ZipFile(io.BytesIO(base64.b64decode(response["data_base64"]))) as archive:
                    self.assertEqual("保险库诊断.json" in archive.namelist(), detailed)
                    if detailed:
                        entries = json.loads(archive.read("保险库诊断.json"))
                        self.assertEqual([e["event"] for e in entries], [
                            "keychain-read -25300", "missing-no-create", "verifier-ok",
                        ])

    def test_configured_external_requests_require_https(self):
        p = self.backend
        with patch.object(p, "_OPEN_EXTERNAL") as outbound, \
                patch.object(p, "_load_media_hook_config", return_value={}), patch.object(p, "fetch") as media:
            with self.assertRaisesRegex(ValueError, "HTTPS"):
                p._ai_chat({"base_url": "http://ai.example.invalid"}, "synthetic")
            result = p.trigger_media_refresh(["synthetic"], {"enabled": True, "url": "http://media.example.invalid"})
            self.assertEqual(result["state"], 0)
            outbound.assert_not_called()
            media.assert_not_called()

    def test_cloud_push_defaults_to_status_only(self):
        p = self.backend
        config = {"provider": "spt", "spt": "SPT_" + "fixtureOnly"}
        with patch.object(p, "fetch", return_value=(b'{"code":1000}', "")) as send:
            p.send_task_notification(config, "fixture-name", "fixture-directory", "success",
                                     url="https://fixture.example.invalid")
            payload = json.loads(send.call_args.args[1])
            self.assertNotIn("fixture-directory", payload["content"])
            self.assertNotIn("url", payload)
            p.send_task_notification(dict(config, external_details=True),
                                     "fixture-name", "fixture-directory", "success")
            self.assertIn("fixture-directory", json.loads(send.call_args.args[1])["content"])

    def test_embedded_session_requires_native_proof(self):
        p = self.backend
        origin = next(iter(p.ALLOWED_ORIGINS))
        handler = SimpleNamespace(headers={"Origin": origin}, _send_error=Mock())
        with patch.object(p, "EMBEDDED_MODE", True), patch.object(p, "NATIVE_SESSION_PROOF", "proof-fixture"):
            self.assertFalse(p.Handler._check_api(handler, "/api115/session"))
            self.assertEqual(handler._send_error.call_args.kwargs["code"], 403)
            handler.headers["X-115CK-Native-Session"] = "proof-fixture"
            self.assertTrue(p.Handler._check_api(handler, "/api115/session"))
        with patch.object(p, "EMBEDDED_MODE", False):
            self.assertTrue(p.Handler._check_api(handler, "/api115/session"))


if __name__ == "__main__":
    unittest.main()
