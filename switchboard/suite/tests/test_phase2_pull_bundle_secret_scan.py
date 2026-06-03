from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from suite.walls.git_gateway.secret_scan import scan_pull_bundle_secrets, validate_pull_bundle_secret_scan


class Phase2PullBundleSecretScanTests(unittest.TestCase):
    def scan(self, files: dict[str, bytes | str], **kwargs):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for relative, content in files.items():
                path = root / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                if isinstance(content, bytes):
                    path.write_bytes(content)
                else:
                    path.write_text(content, encoding="utf-8")
            return scan_pull_bundle_secrets(root, **kwargs)

    def test_safe_text_files_pass_pull_import_lane(self):
        result = self.scan({"README.md": "hello\n", "app.py": "print('safe')\n"})
        validate_pull_bundle_secret_scan(result)
        self.assertEqual(result.status, "clean")
        self.assertEqual(result.lane, "pull_bundle_import")
        self.assertEqual(result.scanned_files, 2)
        self.assertTrue(result.no_git_execution)
        self.assertTrue(result.no_network)

    def test_suspicious_credentials_record_findings_for_local_import(self):
        fake_value = "fake_" + "x" * 24
        result = self.scan({"config.env": f"SERVICE_API_KEY='{fake_value}'\n"})
        validate_pull_bundle_secret_scan(result)
        payload = result.to_mapping()
        self.assertEqual(payload["status"], "findings")
        self.assertEqual(payload["findings"], [{"rule_id": "credential_assignment", "path": "config.env", "line": 1, "severity": "high"}])
        self.assertNotIn(fake_value, repr(payload))

    def test_provider_token_prefix_blocks_without_leaking_value(self):
        fake_token = "sk-" + "test" * 8
        result = self.scan({"src/settings.py": f"TOKEN = '{fake_token}'\n"})
        finding = result.to_mapping()["findings"][0]
        self.assertEqual(result.status, "findings")
        self.assertEqual(finding["rule_id"], "provider_token_prefix")
        self.assertEqual(finding["path"], "src/settings.py")
        self.assertNotIn(fake_token, repr(result.to_mapping()))

    def test_binary_and_large_files_are_skipped(self):
        result = self.scan(
            {"blob.bin": b"\x00fake-secret", "large.txt": "A" * 32, "ok.txt": "safe\n"},
            max_file_bytes=16,
        )
        validate_pull_bundle_secret_scan(result)
        self.assertEqual(result.status, "clean")
        self.assertEqual(result.scanned_files, 1)
        self.assertEqual(result.skipped, {"blob.bin": "binary", "large.txt": "too_large"})

    def test_file_path_scope_cannot_escape_bundle_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "safe.txt").write_text("safe\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                scan_pull_bundle_secrets(root, file_paths=("../outside.txt",))

    def test_validation_rejects_github_push_lane_shape(self):
        result = self.scan({"safe.txt": "safe\n"}).to_mapping()
        result["lane"] = "github_push"
        with self.assertRaises(ValueError):
            validate_pull_bundle_secret_scan(result)


if __name__ == "__main__":
    unittest.main()
