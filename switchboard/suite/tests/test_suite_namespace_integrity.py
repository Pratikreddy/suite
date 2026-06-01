from __future__ import annotations

from pathlib import Path
import unittest

from suite.walls import git_gateway


class SuiteNamespaceIntegrityTests(unittest.TestCase):
    def test_suite_namespace_has_no_duplicate_module_paths(self):
        repo = Path(__file__).resolve().parents[3]
        seen: dict[str, str] = {}
        duplicates: dict[str, list[str]] = {}
        for root_name in ("agent-ops", "palimpsest", "switchboard"):
            root = repo / root_name
            for path in sorted((root / "suite").rglob("*.py")):
                if "__pycache__" in path.parts:
                    continue
                module_path = str(path.relative_to(root))
                owner = seen.setdefault(module_path, root_name)
                if owner != root_name:
                    duplicates.setdefault(module_path, [owner]).append(root_name)
        self.assertEqual(duplicates, {})

    def test_git_gateway_regular_package_is_public_facade(self):
        self.assertTrue(hasattr(git_gateway, "GitTransaction"))
        self.assertTrue(hasattr(git_gateway, "build_commit_lane_package"))


if __name__ == "__main__":
    unittest.main()
