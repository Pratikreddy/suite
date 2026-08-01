from backend.annotations.benchmark import _parse_sample, _score, _tokens
from backend.children._shared.annotation import _annotation_response_format


def _default(schema):
    if "anyOf" in schema:
        return ""
    kind = schema.get("type")
    if isinstance(kind, list):
        kind = kind[0]
    if kind == "array":
        return []
    if kind == "object":
        return {key: _default(value) for key, value in schema.get("properties", {}).items()}
    if kind == "number":
        return 0.5
    if kind == "boolean":
        return False
    return (schema.get("enum") or [""])[0]


def _envelope():
    schema = _annotation_response_format("x")["json_schema"]["schema"]
    value = _default(schema)
    value["gist"] = "A chart explains an audited software benchmark."
    value["type"] = schema["properties"]["type"]["enum"][0]
    value["fields"]["atomic_facts"] = ["The benchmark reports 42 exact cases."]
    value["fields"]["exact_values"] = ["42 cases"]
    value["fields"]["media_descriptions"] = ["A chart displays 42 cases."]
    value["fields"]["repos"] = ["example/project contains benchmark.py"]
    value["fields"]["relationship_hints"] = ["The chart visualizes the repository benchmark."]
    return value


def test_score_compares_same_structured_evidence():
    envelope = _envelope()
    score = _score(
        {
            "text_body": "The benchmark reports 42 exact cases.",
            "media_refs": ["chart.png"],
            "repository_evidence": [{"repo": "example/project", "files": ["benchmark.py"]}],
        },
        envelope,
        envelope,
    )
    assert score["required_schema_pct"] == 100.0
    assert score["reference_atomic_fact_recall_pct"] == 100.0
    assert score["reference_exact_value_recall_pct"] == 100.0
    assert score["visual_reference_token_recall_pct"] == 100.0
    assert score["repo_reference_token_recall_pct"] == 100.0
    assert score["source_anchor_gate"] == "pass"


def test_parse_sample_keeps_human_label_and_father_id():
    assert _parse_sample("visual=abc") == ("visual", "abc")


def test_tokens_ignore_edge_punctuation():
    assert _tokens("resolution: 1920x1080") == _tokens("resolution 1920x1080.")
