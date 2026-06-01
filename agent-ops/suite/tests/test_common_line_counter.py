from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from suite.walls.common_line_counter import count_suite_item_lines, iter_suite_code_file_stats, scan_suite_code_lines


class CommonLineCounterTests(unittest.TestCase):
    def test_scan_counts_by_suite_subsub_and_bric(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            self.write(root / "agent-ops/suite/walls/work_ledger/ledger.py", "a\nb\n")
            self.write(root / "palimpsest/suite/walls/timeline_query.py", "one\n")
            self.write(root / "switchboard/switchboard/bric_registry_adapter.py", "x\ny\nz\n")

            counts = scan_suite_code_lines(root)

        self.assertEqual(counts["line_count"], 6)
        self.assertEqual(counts["file_count"], 3)
        self.assertEqual([item["path"] for item in counts["files"]], sorted(item["path"] for item in counts["files"]))
        agent_ops = counts["suite_items"]["agent-ops"]["subs"]["work_ledger"]
        self.assertEqual(agent_ops["line_count"], 2)
        self.assertEqual(agent_ops["subsubs"]["none"]["brics"]["ledger"], {"line_count": 2, "file_count": 1})
        self.assertEqual(
            counts["suite_items"]["palimpsest"]["subs"]["timeline_query"]["subsubs"]["none"]["brics"]["timeline_query"]["line_count"],
            1,
        )
        self.assertEqual(
            counts["suite_items"]["switchboard"]["subs"]["switchboard"]["subsubs"]["none"]["brics"]["bric_registry_adapter"]["line_count"],
            3,
        )

    def test_excludes_caches_envs_archives_media_generated_and_binary(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            self.write(root / "agent-ops/suite/walls/keep.py", "keep\n")
            self.write(root / "agent-ops/.local-runtime/runtime.py", "skip\n")
            self.write(root / "agent-ops/archive/old.py", "skip\n")
            self.write(root / "agent-ops/generated/client.ts", "skip\n")
            self.write(root / "agent-ops/evidence/proof.json", "{}\n")
            self.write(root / "documentation/imports/generated.json", "{}\n")
            self.write(root / "agent-ops/node_modules/pkg/index.js", "skip\n")
            self.write(root / "agent-ops/venv/lib/site.py", "skip\n")
            self.write(root / "agent-ops/suite/walls/__pycache__/cached.py", "skip\n")
            self.write(root / "agent-ops/suite/walls/photo.png", "skip\n")
            self.write(root / "agent-ops/suite/walls/binary.py", b"ok\0not text")

            stats = iter_suite_code_file_stats(root)

        self.assertEqual([stat["path"] for stat in stats], ["agent-ops/suite/walls/keep.py"])
        self.assertEqual(stats[0]["line_count"], 1)

    def test_output_is_stable_after_unordered_file_creation(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            self.write(root / "switchboard/suite/walls/zeta.py", "z\n")
            self.write(root / "agent-ops/suite/walls/alpha.py", "a\n")

            first = scan_suite_code_lines(root)
            second = scan_suite_code_lines(root)

        self.assertEqual(first, second)
        self.assertEqual([stat["path"] for stat in first["files"]], ["agent-ops/suite/walls/alpha.py", "switchboard/suite/walls/zeta.py"])
        self.assertEqual(list(first["suite_items"]), ["agent-ops", "switchboard"])

    def test_counter_accepts_legacy_field_aliases_and_rejects_bad_counts(self) -> None:
        counts = count_suite_item_lines(
            [
                {"suite_item": "palimpsest", "sub": "timeline", "subsub": "query", "bric_id": "P-TQ", "lines": 2},
                {"suite_item": "switchboard", "subsuite": "registry", "bric": "S-REG", "loc": 3},
            ]
        )

        self.assertEqual(counts["line_count"], 5)
        self.assertEqual(counts["suite_items"]["palimpsest"]["subs"]["timeline"]["subsubs"]["query"]["brics"]["P-TQ"]["line_count"], 2)
        self.assertEqual(counts["suite_items"]["switchboard"]["subs"]["registry"]["subsubs"]["none"]["brics"]["S-REG"]["file_count"], 1)
        with self.assertRaises(ValueError):
            count_suite_item_lines([{"suite_item": "agent-ops"}])
        with self.assertRaises(ValueError):
            count_suite_item_lines([{"suite_item": "agent-ops", "line_count": -1}])

    def write(self, path: Path, payload: str | bytes) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(payload, bytes):
            path.write_bytes(payload)
        else:
            path.write_text(payload, encoding="utf-8")


if __name__ == "__main__":
    unittest.main()
