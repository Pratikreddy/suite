from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from backend.agentops.generator import DEFAULT_OUTPUTS, build_outputs
from backend.agentops.models import (
    AgentOpsEntry,
    AgentOpsValidationError,
    OutputSpec,
)
from backend.agentops.path_safety import UnsafeBuildPathError


UUIDS = {
    "entry_a": "11111111-1111-4111-8111-111111111111",
    "entry_b": "22222222-2222-4222-8222-222222222222",
    "registry": "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
    "source_registry": "dddddddd-dddd-4ddd-8ddd-dddddddddddd",
    "father_a": "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb",
    "father_b": "cccccccc-cccc-4ccc-8ccc-cccccccccccc",
}


def entry(
    *,
    entry_id: str = UUIDS["entry_a"],
    father_id: str = UUIDS["father_a"],
    logical_key: str = "suite.agentops.table-first",
    version: int = 1,
    entry_type: str = "instruction",
    title: str = "Agent Ops is table-first",
    content: str = "The PostgreSQL row is durable truth.",
    instructions: str = "Generate disposable context from this row.",
    decision: str = "",
    rationale: str = "",
) -> AgentOpsEntry:
    draft = AgentOpsEntry(
        agentops_id=entry_id,
        logical_key=logical_key,
        idempotency_key=f"test:{logical_key}:v{version}",
        request_hash="0" * 64,
        version=version,
        registry_id=UUIDS["registry"],
        source_lane_registry_id=UUIDS["source_registry"],
        palimpsest_id=father_id,
        entry_type=entry_type,
        title=title,
        content_markdown=content,
        instructions_markdown=instructions,
        decision_markdown=decision,
        decision_rationale_markdown=rationale,
        status="active",
        owner_id="suite-manager",
        privacy_level="internal",
        source_lane_id="agentops_direct",
        content_hash="0" * 64,
        effective_at="2026-07-10T00:00:00+00:00",
        proofs=(
            {
                "proof_id": "proof-diagram",
                "proof_type": "media",
                "label": "Architecture diagram",
                "reference": "media:architecture-diagram",
                "sha256": "",
                "captured_at": "2026-07-05T00:00:00+00:00",
                "metadata": {},
            },
        ),
        relationships=(
            {
                "relation_type": "governs",
                "target_type": "component",
                "target_id": "consumption-layer",
                "label": "generates requested files",
                "metadata": {},
            },
        ),
        tags=("architecture", "agentops"),
        metadata={"source": "operator-approved-architecture"},
        created_at="2026-07-10T00:00:00+00:00",
        updated_at="2026-07-10T00:00:00+00:00",
    )
    draft = replace(draft, request_hash=draft.compute_request_hash())
    return replace(draft, content_hash=draft.compute_content_hash())


def release_contents(root: Path, release_id: str) -> dict[str, bytes]:
    release = root / "releases" / release_id
    return {
        path.relative_to(release).as_posix(): path.read_bytes()
        for path in sorted(release.rglob("*"))
        if path.is_file()
    }


class AgentOpsGeneratorTests(unittest.TestCase):
    def test_delete_and_regenerate_is_byte_identical(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "agentops-build"
            rows = (
                entry(
                    entry_id=UUIDS["entry_b"],
                    father_id=UUIDS["father_b"],
                    logical_key="z-last",
                ),
                entry(logical_key="a-first"),
            )
            first = build_outputs(rows, output_root=root)
            first_release = release_contents(root, first.release_id)
            first_pointer = (root / "current.json").read_bytes()

            shutil.rmtree(root)
            second = build_outputs(tuple(reversed(rows)), output_root=root)
            second_release = release_contents(root, second.release_id)
            second_pointer = (root / "current.json").read_bytes()

            self.assertEqual(first.release_id, second.release_id)
            self.assertEqual(first.snapshot_hash, second.snapshot_hash)
            self.assertEqual(first_release, second_release)
            self.assertEqual(first_pointer, second_pointer)
            self.assertNotIn(str(root).encode(), b"".join(second_release.values()))

    def test_existing_valid_release_is_reused(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "build"
            first = build_outputs((entry(),), output_root=root)
            second = build_outputs((entry(),), output_root=root)
            self.assertFalse(first.reused)
            self.assertTrue(second.reused)
            self.assertEqual(first.release_id, second.release_id)

    def test_dry_run_does_not_touch_filesystem(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "not-created"
            result = build_outputs((entry(),), output_root=root, dry_run=True)
            self.assertTrue(result.dry_run)
            self.assertFalse(root.exists())

    def test_requested_outputs_are_path_confined(self) -> None:
        with self.assertRaises(AgentOpsValidationError):
            OutputSpec("json", "../outside.json")
        with self.assertRaises(AgentOpsValidationError):
            OutputSpec("markdown", "/tmp/out.md")
        with self.assertRaises(AgentOpsValidationError):
            build_outputs(
                (entry(),),
                output_root="/tmp/agentops-output",
                specs=(OutputSpec("json", "manifest.json"),),
                dry_run=True,
            )

    def test_symlink_output_root_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            real = base / "real"
            real.mkdir()
            link = base / "linked"
            link.symlink_to(real, target_is_directory=True)
            with self.assertRaises(UnsafeBuildPathError):
                build_outputs((entry(),), output_root=link)

    def test_corrupt_existing_release_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "build"
            first = build_outputs((entry(),), output_root=root)
            manifest = root / "releases" / first.release_id / "manifest.json"
            manifest.chmod(0o644)
            manifest.write_text("{}\n", encoding="utf-8")
            with self.assertRaises(AgentOpsValidationError):
                build_outputs((entry(),), output_root=root)

    def test_manifest_and_context_are_database_derived(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "build"
            result = build_outputs((entry(),), output_root=root, specs=DEFAULT_OUTPUTS)
            release = root / "releases" / result.release_id
            manifest = json.loads((release / "manifest.json").read_text(encoding="utf-8"))
            context = (release / "context" / "agent-context.md").read_text(encoding="utf-8")
            payload = json.loads((release / "agent-ops.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["durable_source"], "postgresql.agentops")
            self.assertFalse(manifest["generated_files_are_source"])
            self.assertEqual(payload["entries"][0]["content_markdown"], "The PostgreSQL row is durable truth.")
            self.assertIn("Generate disposable context from this row.", context)


class AgentOpsRowValidationTests(unittest.TestCase):
    def mapping(self, row: AgentOpsEntry) -> dict[str, object]:
        payload = row.export_payload()
        return {
            **payload,
            "proofs_json": payload.pop("proofs"),
            "relationships_json": payload.pop("relationships"),
            "metadata_json": payload.pop("metadata"),
        }

    def test_instruction_requires_instructions(self) -> None:
        row = entry(instructions="")
        mapping = self.mapping(row)
        with self.assertRaisesRegex(AgentOpsValidationError, "instructions_markdown"):
            AgentOpsEntry.from_mapping(mapping)

    def test_decision_requires_decision_body(self) -> None:
        row = entry(entry_type="decision", instructions="", decision="", rationale="")
        mapping = self.mapping(row)
        with self.assertRaisesRegex(AgentOpsValidationError, "decision_markdown"):
            AgentOpsEntry.from_mapping(mapping)

    def test_absolute_proof_path_is_rejected(self) -> None:
        row = entry()
        mapping = self.mapping(row)
        mapping["proofs_json"] = [
            {
                "proof_id": "bad",
                "proof_type": "file",
                "reference": "/Users/p/Desktop/private.png",
            }
        ]
        with self.assertRaisesRegex(AgentOpsValidationError, "filesystem path"):
            AgentOpsEntry.from_mapping(mapping)


if __name__ == "__main__":
    unittest.main()
