from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from backend.children._shared import annotation as annotation_engine
from backend.aichats.importer import _codex_identity_record, _codex_session_identity
from backend.annotations import packets as annotation_packets
from backend.annotations.jobs import (
    _fragment_coverage_directive,
    _fragment_coverage_failure,
    _provider_packets,
    _planned_output_tokens,
    _projected_fragment_cost,
    _slot,
)
from backend.annotations.chunking import merge_fragment_annotations, split_text_packet
from backend.annotations.prompts import (
    DEFAULT_GENERAL_PROMPT,
    DEFAULT_SYSTEM_PROMPT,
    append_dense_v3_baselines,
    default_lane_prompt,
    ensure_v3_contracts,
)
from backend.annotations.receipt_correction import catalogue_cost
from backend.api_v2.models import (
    AnnotationCampaignRequest,
    AnnotationModelChoiceUpdateRequest,
    AnnotationPromptUpdateRequest,
    AnnotationRunRequest,
    AnnotationQuoteRequest,
)
from backend.annotations import campaigns as annotation_campaigns
from backend.x.jobs import _comment_media_scope_ids, _comment_media_url_hashes


def test_annotation_runs_accept_independent_v1_v2_v3_versions() -> None:
    request = AnnotationRunRequest(type="x")
    assert request.target_version == "v3"
    assert AnnotationRunRequest(type="x", target_version="v1").target_version == "v1"
    assert AnnotationRunRequest(type="x", target_version="v2").target_version == "v2"
    assert _slot("annotation-v3") == "v3"
    assert _slot("annotation-v1") == "v1"
    assert _slot("annotation-v2") == "v2"

    with pytest.raises(ValidationError):
        AnnotationRunRequest(type="x", target_version="v4")
    with pytest.raises(RuntimeError, match="must be V1, V2, or V3"):
        _slot("annotation-v4")


def test_x_campaign_requires_exact_explicit_confirmation() -> None:
    quote = "a" * 64
    quote_job_id = "11111111-1111-4111-8111-111111111111"
    prepared = AnnotationQuoteRequest(confirmation="prepare_all_pending_x_quote")
    assert prepared.target_version == "v3"
    assert prepared.max_rows == 100_000
    assert prepared.packet_options.include_comments is True
    assert prepared.packet_options.include_media is True
    request = AnnotationCampaignRequest(
        quote_job_id=quote_job_id,
        quote_id=quote,
        expected_pending=1742,
        expected_cost_usd=12.34,
        confirmation="queue_all_pending_x_one_by_one",
    )
    assert request.type == "x"
    with pytest.raises(ValidationError):
        AnnotationCampaignRequest(
            quote_job_id=quote_job_id,
            quote_id=quote,
            expected_pending=1742,
            expected_cost_usd=12.34,
            confirmation="yes",
        )


def test_x_comment_media_cleanup_preserves_main_thread_and_unknown_authors() -> None:
    unrelated, preserved = _comment_media_scope_ids([
        ("post", "100", "father-1", "pratik"),
        ("comment", "101", "father-1", "pratik"),
        ("comment", "102", "father-1", "other"),
        ("comment", "103", "father-1", ""),
        ("comment", "104", "father-without-main", "other"),
    ])
    assert unrelated == {"102"}
    assert preserved == {"100", "101", "103", "104"}
    rows = [
        ("post", "100", "father-1", "pratik", json.dumps({"images": [{"url": "https://media/main.jpg"}]})),
        ("comment", "101", "father-1", "pratik", json.dumps({"images": [{"url": "https://media/thread.jpg"}]})),
        ("comment", "102", "father-1", "other", json.dumps({"images": [{"url": "https://media/reply.jpg"}]})),
    ]
    unrelated_hashes, allowed_hashes = _comment_media_url_hashes(rows, {"100", "101"})
    import hashlib
    assert hashlib.sha256(b"https://media/reply.jpg").hexdigest()[:24] in unrelated_hashes
    assert hashlib.sha256(b"https://media/main.jpg").hexdigest()[:24] in allowed_hashes


def test_x_quote_evidence_options_change_the_exact_packet() -> None:
    history = [
        {"source_kind": "post", "source_entity_stable_id": "100", "author_handle": "pratik", "text_content": "main", "raw_payload_text": "{}"},
        {"source_kind": "comment", "source_entity_stable_id": "101", "author_handle": "pratik", "text_content": "thread", "raw_payload_text": "{}"},
        {"source_kind": "comment", "source_entity_stable_id": "102", "author_handle": "other", "text_content": "reply", "raw_payload_text": "{}"},
    ]
    text, counts = annotation_packets._x_evidence_text(history, "", {
        "include_same_author_thread": True,
        "include_comments": False,
        "include_media": False,
        "include_repositories": False,
    })
    assert "same_author_thread" in text
    assert "@other" not in text
    assert counts["comments"] == 2
    assert counts["selected_same_author_thread_items"] == 1
    assert counts["selected_comments"] == 0


def test_annotation_prompt_and_model_controls_accept_independent_v1_v2_v3() -> None:
    prompt = "dense prompt text " * 4
    for version in ("v1", "v2", "v3"):
        assert AnnotationPromptUpdateRequest(
            lane="x", version_key=version, system_prompt=prompt,
            general_prompt=prompt, lane_prompt=prompt,
        ).version_key == version
        assert AnnotationModelChoiceUpdateRequest(
            lane_key="x", version_key=version, content_mode="text",
            primary_model_id="maker/model",
        ).version_key == version
    with pytest.raises(ValidationError):
        AnnotationPromptUpdateRequest(
            lane="x", version_key="v4", system_prompt=prompt,
            general_prompt=prompt, lane_prompt=prompt,
        )


def test_v3_uses_dense_lane_prompt_and_retired_prompts_are_unconfigured() -> None:
    dense = default_lane_prompt("aichats", "v3")
    assert "DENSE AI CHAT COMPRESSION" in dense
    assert "SUBAGENT ACCOUNTING" in dense
    assert "approval reviewer" in dense
    assert default_lane_prompt("aichats", "v2") == ""


def test_v3_registration_rejects_unapproved_lane_before_database_use() -> None:
    with pytest.raises(ValueError, match="unapproved Annotation prompt lane"):
        append_dense_v3_baselines(None, approval_agentops_id="approval", lanes=("finances",))
    with pytest.raises(ValueError, match="unapproved Annotation contract lane"):
        ensure_v3_contracts(None, approval_agentops_id="approval", lanes=("agentops",))


def test_codex_subagent_identity_preserves_supplied_role_and_parent() -> None:
    guardian = _codex_session_identity({
        "thread_source": "subagent",
        "parent_thread_id": "parent-1",
        "originator": "Codex Desktop",
        "source": {"subagent": {"other": "guardian"}},
    })
    assert guardian["subagent_kind"] == "guardian"
    assert guardian["subagent_role"] == "approval_reviewer"
    assert guardian["parent_thread_id"] == "parent-1"
    spawned = _codex_session_identity({
        "thread_source": "subagent",
        "source": {"subagent": {"thread_spawn": {
            "parent_thread_id": "parent-2", "depth": 2,
            "agent_nickname": "Franklin", "agent_role": "worker",
        }}},
    })
    assert spawned["subagent_kind"] == "thread_spawn"
    assert spawned["subagent_nickname"] == "Franklin"
    assert spawned["subagent_role"] == "worker"
    assert spawned["subagent_depth"] == 2
    assert spawned["parent_thread_id"] == "parent-2"


def test_codex_identity_record_reads_guardian_without_message_text(tmp_path: Path) -> None:
    source = tmp_path / "guardian.jsonl"
    source.write_text(
        '\n'.join((
            json.dumps({"type": "session_meta", "payload": {
                "id": "guardian-session", "thread_source": "subagent",
                "source": {"subagent": {"other": "guardian"}},
            }}),
            json.dumps({"type": "response_item", "payload": {
                "type": "message", "content": "private body must not be needed",
            }}),
        )),
        encoding="utf-8",
    )
    session, identity = _codex_identity_record(source) or ("", {})
    assert session == "guardian-session"
    assert identity["subagent_role"] == "approval_reviewer"
    assert "content" not in identity


def test_aichat_packet_identity_never_invents_a_missing_subagent_parent() -> None:
    identity = annotation_packets._conversation_identity({
        "metadata": {"thread_source": "subagent", "source_lane": "codex_local"}
    })
    assert identity["is_subagent"] is True
    assert identity["parent_thread_id"] == ""
    assert identity["parent_link_status"] == "unknown_in_source"


def test_repository_evidence_prefers_verified_archive(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(annotation_packets, "_archived_repository", lambda owner, repo: {
        "repository": f"{owner}/{repo}", "source": "verified compressed repository archive",
        "available": True, "archive_streamed": True, "code_executed": False,
    })
    rows = annotation_packets._repository_evidence("See https://github.com/pydantic/monty for details")
    assert rows[0]["archive_streamed"] is True
    assert rows[0]["code_executed"] is False


def test_repository_evidence_fetches_missing_public_repo_without_executing_it(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(annotation_packets, "_archived_repository", lambda _owner, _repo: None)
    monkeypatch.setattr(annotation_packets, "_temporary_github_repository", lambda owner, repo: {
        "repository": f"{owner}/{repo}",
        "source": "temporary read-only GitHub snapshot",
        "available": True,
        "live_fetched": True,
        "temporary_extraction_created": True,
        "temporary_extraction_removed": True,
        "code_executed": False,
    })
    rows = annotation_packets._repository_evidence("See https://github.com/example/missing for details")
    assert rows[0]["available"] is True
    assert rows[0]["live_fetched"] is True
    assert rows[0]["temporary_extraction_removed"] is True
    assert rows[0]["code_executed"] is False


def test_repository_archive_root_is_required(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SUITE_REPOSITORY_ARCHIVE_ROOT", raising=False)
    with pytest.raises(RuntimeError, match="SUITE_REPOSITORY_ARCHIVE_ROOT is required"):
        annotation_packets._repository_archive_root()


def test_v3_prompt_is_complete_and_keeps_history_independent() -> None:
    prompt = "\n".join(
        (DEFAULT_SYSTEM_PROMPT, DEFAULT_GENERAL_PROMPT, default_lane_prompt("x", "v3"))
    ).lower()
    assert "v4" not in prompt
    assert "v3 dense extraction" in prompt
    assert "v1 and v2 are independent read-only history" in prompt
    assert "evidence_inventory" in prompt
    assert "omission_check" in prompt
    assert "each fact in its most specific field once" in prompt
    assert "not duplicated wording" in prompt


def test_x_output_plan_expands_old_ceiling_without_wasting_simple_packets() -> None:
    model = {"capabilities": {"max_completion_tokens": 65_536}}
    simple = {
        "text_body": "one short post",
        "media_refs": ["image.jpg"],
        "repository_evidence": [],
        "evidence_counts": {"comments": 0, "media": 1, "repositories": 0},
    }
    rich = {
        **simple,
        "evidence_counts": {"comments": 13, "media": 1, "repositories": 0},
    }
    assert _planned_output_tokens("x", simple, model) == 24_000
    assert _planned_output_tokens("x", rich, model) == 32_000


def test_x_output_plan_respects_selected_model_completion_limit() -> None:
    packet = {"text_body": "source", "media_refs": [], "evidence_counts": {}}
    model = {"capabilities": {"max_completion_tokens": 20_000}}
    assert _planned_output_tokens("x", packet, model) == 20_000


def test_v3_cost_uses_registered_servant_rates() -> None:
    assert catalogue_cost(30_860, 7_695, 0.435, 0.87) == pytest.approx(0.02011875)


def test_openrouter_usage_keeps_provider_finish_reason(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(annotation_engine, "_post_openrouter_chat", lambda _key, _payload: {
        "id": "gen-test",
        "choices": [{"finish_reason": "length", "message": {"content": "{}"}}],
        "usage": {"prompt_tokens": 12, "completion_tokens": 34, "total_tokens": 46, "cost": 0.01},
    })
    _, usage, _ = annotation_engine._call_openrouter_annotation(
        api_key="test", model="maker/model", type_key="x",
        packet={"text_body": "source", "media_refs": []},
        prompt="extract all evidence", max_tokens=12000,
    )
    assert usage["provider_request_id"] == "gen-test"
    assert usage["finish_reason"] == "length"
    assert usage["provider_reported_cost"] == 0.01


def test_openrouter_accepts_parsed_structured_response(monkeypatch: pytest.MonkeyPatch) -> None:
    parsed = {"confidence": 1.0, "gist": "visual evidence", "fields": {}}
    monkeypatch.setattr(annotation_engine, "_post_openrouter_chat", lambda _key, _payload: {
        "id": "gen-parsed",
        "choices": [{"finish_reason": "stop", "message": {"content": "", "parsed": parsed}}],
        "usage": {"prompt_tokens": 9, "completion_tokens": 3, "total_tokens": 12, "cost": 0.002},
    })
    envelope, usage, _ = annotation_engine._call_openrouter_annotation(
        api_key="test", model="maker/visual", type_key="x",
        packet={"text_body": "source", "media_refs": []}, prompt="extract",
    )
    assert envelope == parsed
    assert usage["provider_request_id"] == "gen-parsed"


def test_openrouter_invalid_body_preserves_paid_usage(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(annotation_engine, "_post_openrouter_chat", lambda _key, _payload: {
        "id": "gen-invalid",
        "choices": [{"finish_reason": "stop", "message": {"content": ""}}],
        "usage": {"prompt_tokens": 90, "completion_tokens": 4, "total_tokens": 94, "cost": 0.003},
    })
    with pytest.raises(annotation_engine.OpenRouterAnnotationResponseError) as caught:
        annotation_engine._call_openrouter_annotation(
            api_key="test", model="maker/visual", type_key="x",
            packet={"text_body": "source", "media_refs": []}, prompt="extract",
        )
    assert caught.value.usage["provider_request_id"] == "gen-invalid"
    assert caught.value.usage["provider_reported_cost"] == 0.003


def test_qwen_visual_annotation_disables_optional_reasoning(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, object] = {}

    def fake_post(_key: str, payload: dict[str, object]) -> dict[str, object]:
        captured.update(payload)
        return {
            "id": "gen-qwen-json",
            "choices": [{"finish_reason": "stop", "message": {"content": "{}"}}],
            "usage": {
                "prompt_tokens": 90,
                "completion_tokens": 4,
                "total_tokens": 94,
                "cost": 0.003,
                "completion_tokens_details": {"reasoning_tokens": 0},
            },
        }

    monkeypatch.setattr(annotation_engine, "_post_openrouter_chat", fake_post)
    _, usage, _ = annotation_engine._call_openrouter_annotation(
        api_key="test", model="qwen/qwen3.5-flash-02-23", type_key="x",
        packet={"text_body": "source", "media_refs": []}, prompt="extract",
    )
    assert captured["reasoning"] == {"effort": "none", "exclude": True}
    assert usage["reasoning_tokens"] == 0


def test_x_packet_uses_one_multimodal_call_when_full_packet_fits_model_context() -> None:
    comments = "".join(f"[{index}] Person {index} @p{index}\nExact comment {index}.\n" for index in range(1, 24))
    text = "X THREAD ARCHIVE\nPOST TEXT:\nExact post.\n\nVISIBLE COMMENTS / REPLIES (23):\n\n" + comments
    packet = {
        "row_id": "father-1",
        "text_body": text,
        "media_refs": [],
        "repository_evidence": [],
        "child_detail": [{"post_text": text, "original_payload": {"post_text": text}}],
    }
    calls = _provider_packets(
        "x", packet,
        model={"context_size": 1_000_000},
        system_prompt="system", combined_prompt="dense extraction",
        output_tokens=24_000,
    )
    assert len(calls) == 1
    combined = str(calls[0]["text_body"])
    for index in range(1, 24):
        assert combined.count(f"[{index}] Person {index} ") == 1
    assert "fragment_manifest" not in calls[0]


def test_x_packet_sends_every_media_and_repository_in_one_fitting_call() -> None:
    packet = {
        "row_id": "father-1",
        "text_body": "Exact post text.",
        "media_refs": [f"/tmp/image-{index}.png" for index in range(19)],
        "repository_evidence": [{"repository": f"owner/repo-{index}"} for index in range(11)],
        "child_detail": [{"post_text": "Exact post text.", "original_payload": {}}],
    }
    calls = _provider_packets(
        "x", packet,
        model={"context_size": 1_000_000},
        system_prompt="system", combined_prompt="dense extraction",
        output_tokens=24_000,
    )
    assert len(calls) == 1
    assert calls[0]["media_refs"] == packet["media_refs"]
    assert calls[0]["repository_evidence"] == packet["repository_evidence"]


def test_x_packet_only_splits_after_real_context_overflow() -> None:
    comments = "".join(
        f"[{index}] Person {index} @p{index}\n{'evidence ' * 80}\n"
        for index in range(1, 24)
    )
    packet = {
        "row_id": "father-overflow",
        "text_body": "X THREAD ARCHIVE\nVISIBLE COMMENTS / REPLIES (23):\n\n" + comments,
        "media_refs": [f"/tmp/image-{index}.png" for index in range(19)],
        "repository_evidence": [{"repository": f"owner/repo-{index}"} for index in range(11)],
        "child_detail": [],
    }
    calls = _provider_packets(
        "x", packet,
        model={"context_size": 2_000},
        system_prompt="system", combined_prompt="dense extraction",
        output_tokens=1_000,
    )
    assert len(calls) > 1
    combined = "\n".join(str(call.get("text_body") or "") for call in calls)
    for index in range(1, 24):
        assert combined.count(f"[{index}] Person {index} ") == 1


def test_x_history_text_preserves_quote_thread_and_comment_raw_json() -> None:
    text, counts = annotation_packets._x_evidence_text([
        {
            "source_kind": "post", "source_entity_stable_id": "100", "author_handle": "pratik",
            "raw_payload_text": json.dumps({"text": "main", "quoted_post": {"text": "quote"}}),
        },
        {
            "source_kind": "comment", "source_entity_stable_id": "101", "author_handle": "pratik",
            "raw_payload_text": json.dumps({"text": "thread", "images": [{"url": "image"}]}),
        },
        {
            "source_kind": "comment", "source_entity_stable_id": "102", "author_handle": "other",
            "raw_payload_text": json.dumps({"text": "reply", "videos": [{"url": "video"}]}),
        },
    ], "fallback")
    assert '"quoted_post": {"text": "quote"}' in text
    assert "[1] same_author_thread" in text
    assert "[2] comment" in text
    assert counts["post_versions_selected"] == 1
    assert counts["comments"] == 2
    assert counts["same_author_thread_items"] == 1
    assert counts["comment_records_with_media_urls"] == 2
    assert counts["approved_image_urls"] == 1
    assert counts["approved_video_urls"] == 0
    assert counts["source_video_urls"] == 1


def test_x_campaign_dispatches_one_non_retrying_paid_job_per_father(monkeypatch: pytest.MonkeyPatch) -> None:
    submitted: list[dict] = []
    monkeypatch.setattr(annotation_campaigns, "submit_job", lambda _connection, body: (submitted.append(body) or {"job_id": "job"}, True))

    class Context:
        def __init__(self) -> None:
            self.events = []

        def raise_if_cancelled(self) -> None:
            return None

        def progress(self, event_type: str, payload: dict) -> None:
            self.events.append((event_type, payload))

    result = annotation_campaigns.run(None, {
        "type": "x", "target_version": "v3", "campaign_key": "b" * 64,
        "x_packet_options": {"include_comments": False, "include_media": True},
        "items": [
            {"palimpsest_id": "11111111-1111-5111-8111-111111111111", "projected_cost_usd": 0.101, "maximum_cost_usd": 0.401},
            {"palimpsest_id": "22222222-2222-5222-8222-222222222222", "projected_cost_usd": 0.202, "maximum_cost_usd": 0.502},
        ],
    }, Context())
    assert result["created_jobs"] == 2
    assert result["provider_calls_made"] == 0
    assert [body["payload"]["row_ids"] for body in submitted] == [
        ["11111111-1111-5111-8111-111111111111"],
        ["22222222-2222-5222-8222-222222222222"],
    ]
    assert all(body["max_attempts"] == 1 for body in submitted)
    assert all(body["lock_scope"] == "lane:annotation:x" for body in submitted)
    assert all(body["payload"]["x_packet_options"] == {"include_comments": False, "include_media": True} for body in submitted)
    assert [body["payload"]["budget_usd"] for body in submitted] == [0.41, 0.51]


def test_x_campaign_keeps_a_free_primary_model_item(monkeypatch: pytest.MonkeyPatch) -> None:
    submitted: list[dict] = []
    monkeypatch.setattr(annotation_campaigns, "submit_job", lambda _connection, body: (submitted.append(body) or {"job_id": "job"}, True))

    class Context:
        def raise_if_cancelled(self) -> None:
            return None

        def progress(self, _event_type: str, _payload: dict) -> None:
            return None

    result = annotation_campaigns.run(None, {
        "type": "x", "target_version": "v3", "campaign_key": "f" * 64,
        "items": [{"palimpsest_id": "33333333-3333-5333-8333-333333333333", "projected_cost_usd": 0.0, "maximum_cost_usd": 0.0}],
    }, Context())
    assert result["created_jobs"] == 1
    assert submitted[0]["payload"]["budget_usd"] == 0.0


def test_aichat_packet_keeps_every_message_in_order() -> None:
    messages = [
        {"message_id": f"m-{index}", "role": "user" if index % 2 else "assistant", "content_text": f"Message {index}"}
        for index in range(1, 20)
    ]
    fragments = split_text_packet("aichats", {
        "row_id": "father-chat",
        "text_body": "duplicate projection must not be sent",
        "media_refs": [],
        "child_detail": messages,
        "conversation_stats": {"messages": len(messages)},
    })
    assert len(fragments) == 5
    assert [row["message_id"] for fragment in fragments for row in fragment["child_detail"]] == [
        row["message_id"] for row in messages
    ]
    assert all(fragment["text_body"] == "" for fragment in fragments)
    assert [row["evidence_anchor"] for fragment in fragments for row in fragment["child_detail"]] == [
        row["message_id"] for row in messages
    ]


def test_aichat_packet_uses_one_call_when_conversation_fits_context() -> None:
    messages = [
        {"message_id": f"m-{index}", "role": "user", "content_text": f"Message {index}"}
        for index in range(1, 20)
    ]
    packet = {
        "row_id": "father-chat", "text_body": "conversation projection",
        "media_refs": [], "child_detail": messages,
    }
    calls = _provider_packets(
        "aichats", packet,
        model={"context_size": 1_000_000},
        system_prompt="system", combined_prompt="dense extraction",
        output_tokens=24_000,
    )
    assert calls == [packet]


def test_aichat_packet_splits_losslessly_only_after_context_overflow() -> None:
    messages = [
        {"message_id": f"m-{index}", "role": "user", "content_text": "evidence " * 500}
        for index in range(1, 20)
    ]
    packet = {
        "row_id": "father-chat", "text_body": "conversation projection",
        "media_refs": [], "child_detail": messages,
    }
    calls = _provider_packets(
        "aichats", packet,
        model={"context_size": 2_000},
        system_prompt="system", combined_prompt="dense extraction",
        output_tokens=1_000,
    )
    assert len(calls) > 1
    assert [row["message_id"] for fragment in calls for row in fragment["child_detail"]] == [
        row["message_id"] for row in messages
    ]


def test_long_aichat_message_has_lossless_segment_anchors() -> None:
    content = "A" * 40_000
    fragments = split_text_packet("aichats", {
        "row_id": "father-chat", "media_refs": [],
        "child_detail": [{"message_id": "m-long", "role": "user", "content_text": content}],
    })
    rows = [row for fragment in fragments for row in fragment["child_detail"]]
    assert "".join(row["content_text"] for row in rows) == content
    assert [row["evidence_anchor"] for row in rows] == [
        "m-long#segment-1-of-3", "m-long#segment-2-of-3", "m-long#segment-3-of-3",
    ]


def test_fragment_coverage_gate_requires_every_x_comment_and_aichat_anchor() -> None:
    x_fragment = {"fragment_manifest": {
        "evidence_kind": "x_post_and_comments", "evidence_start": 6, "evidence_end": 10,
    }}
    assert _fragment_coverage_failure("x", x_fragment, {
        "fields": {"comment_evidence": [f"[{value}] evidence" for value in range(6, 11)]},
    }) == ""
    assert _fragment_coverage_failure("x", x_fragment, {
        "fields": {"comment_evidence": ["[6] evidence", "[8] evidence"]},
    }) == "missing_comment_anchors:7,9,10"
    ai_fragment = {"child_detail": [
        {"message_id": "m-1", "evidence_anchor": "m-1"},
        {"message_id": "m-2", "evidence_anchor": "m-2#segment-1-of-2"},
    ]}
    assert _fragment_coverage_failure("aichats", ai_fragment, {
        "fields": {"message_evidence": ["[m-1] fact", "[m-2#segment-1-of-2] fact"]},
    }) == ""
    assert _fragment_coverage_failure("aichats", ai_fragment, {
        "fields": {"message_evidence": ["[m-1] fact"]},
    }) == "missing_message_anchors:m-2#segment-1-of-2"
    x_directive = _fragment_coverage_directive("x", x_fragment)
    assert "[6], [7], [8], [9], [10]" in x_directive
    assert "Do not merge, renumber, skip" in x_directive

    full_x_packet = {
        "text_body": "VISIBLE COMMENTS / REPLIES (2):\n\n[1] one\nExact one.\n[2] two\nExact two.\n",
    }
    assert _fragment_coverage_failure("x", full_x_packet, {
        "fields": {"comment_evidence": ["[1] evidence", "[2] evidence"]},
    }) == ""
    assert _fragment_coverage_failure("x", full_x_packet, {
        "fields": {"comment_evidence": ["[1] evidence"]},
    }) == "missing_comment_anchors:2"
    assert "[1], [2]" in _fragment_coverage_directive("x", full_x_packet)
    ai_directive = _fragment_coverage_directive("aichats", ai_fragment)
    assert "[m-1]" in ai_directive
    assert "[m-2#segment-1-of-2]" in ai_directive


def test_meeting_timeline_gate_accepts_current_append_only() -> None:
    fragment = {
        "current_meeting_id": "meeting-current",
        "existing_timeline": [{
            "palimpsest_id": "meeting-old", "read_only": True,
            "timeline_entries": ["[new:meeting-old] Existing decision must stay locked."],
        }],
    }
    assert _fragment_coverage_failure("meetings", fragment, {
        "fields": {"timeline_entries": ["[new:meeting-current] Decision: ship the new review flow."]},
    }) == ""
    assert _fragment_coverage_failure("meetings", fragment, {
        "fields": {"timeline_entries": ["[new:meeting-old] Changed an earlier entry."]},
    }) == "meeting_timeline_entry_not_current_append"
    assert _fragment_coverage_failure("meetings", fragment, {
        "fields": {
            "timeline_entries": ["[new:meeting-current] Continues the plan."],
            "evidence": ["meeting-old"],
        },
    }) == ""
    assert _fragment_coverage_failure("meetings", fragment, {
        "fields": {
            "timeline_entries": ["[new:meeting-current] Existing decision must stay locked."],
        },
    }) == "meeting_response_repeated_read_only_timeline_id"


def test_projected_cost_includes_prompt_schema_and_safety_multiplier() -> None:
    projected = _projected_fragment_cost(
        {"input_price_per_million": 1, "output_price_per_million": 2},
        lane="x", fragment={"text_body": "source"}, system_prompt="system",
        combined_prompt="prompt", output_tokens=1000, multiplier=4,
    )
    assert projected > 0.008


def test_x_openrouter_request_keeps_all_resolved_images_in_one_call(tmp_path: Path) -> None:
    images = []
    for index in range(12):
        path = tmp_path / f"image-{index}.png"
        path.write_bytes(b"not-a-real-image-but-valid-packet-evidence")
        images.append(path)
    default_parts, default_count = annotation_engine._openrouter_image_parts(images)
    x_parts, x_count = annotation_engine._openrouter_image_parts(images, max_images=None)
    assert default_count == 8
    assert len(default_parts) == 8
    assert x_count == 12
    assert len(x_parts) == 12


def test_fragment_merge_never_discards_atomic_evidence() -> None:
    base = {
        "confidence": 0.9,
        "gist": "part",
        "type": "thread",
        "tags": ["x"],
        "entities": [],
        "safety": {"privacy": "private", "nsfw": False, "flags": []},
    }
    merged = merge_fragment_annotations("x", [
        {**base, "fields": {"atomic_facts": ["Fact 1"], "exact_values": ["1"], "omission_check": [], "needs_retry": False}},
        {**base, "fields": {"atomic_facts": ["Fact 2"], "exact_values": ["2"], "omission_check": [], "needs_retry": False}},
    ], source_packet_sha256="abc")
    assert merged["fields"]["atomic_facts"] == ["Fact 1", "Fact 2"]
    assert merged["fields"]["exact_values"] == ["1", "2"]
    assert "2/2 ordered source fragments" in merged["fields"]["omission_check"][-1]
