from __future__ import annotations

import tempfile
import unittest
import importlib.util
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
SPEC = importlib.util.spec_from_file_location("suite_bootstrap", ROOT / "runtime" / "services" / "suite_bootstrap.py")
assert SPEC and SPEC.loader
suite_bootstrap = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(suite_bootstrap)


class SuiteBootstrapLayoutTests(unittest.TestCase):
    def test_install_layout_creates_root_folders_without_agent_ops_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            payload = suite_bootstrap.ensure_install_layout(root)
            self.assertEqual(payload["schema_version"], "suite-install-layout-v1")
            for relative in ("agent-ops", "documentation", "runtime", "runtime/logs"):
                self.assertTrue((root / relative).is_dir(), relative)
            for relative in suite_bootstrap.AGENT_OPS_FILES.values():
                self.assertFalse((root / relative).exists(), relative.as_posix())

    def test_agent_ops_files_are_created_on_first_canonical_write(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            result = suite_bootstrap.canonical_agent_ops_write(
                "agentops_md",
                "## First Record\n\nCreated through canonical editor.\n",
                root=root,
            )
            self.assertTrue(result["created"])
            self.assertTrue((root / "agent-ops/AGENT_OPS.md").exists())
            self.assertFalse((root / "agent-ops/research.md").exists())

    def test_agent_ops_append_uses_lazy_header(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            suite_bootstrap.canonical_agent_ops_write("research_md", "## Searcher\n\nBasic search refs.\n", root=root, append=True)
            text = (root / "agent-ops/research.md").read_text(encoding="utf-8")
            self.assertIn("# Agent Ops Research", text)
            self.assertIn("## Searcher", text)

    def test_unknown_agent_ops_file_key_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                suite_bootstrap.canonical_agent_ops_write("outside", "x", root=Path(tmp))

    def test_secret_like_content_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                suite_bootstrap.canonical_agent_ops_write("agentops_md", "sk-" + ("a" * 24), root=Path(tmp))


if __name__ == "__main__":
    unittest.main()
