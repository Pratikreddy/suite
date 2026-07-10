from backend.quality.identity_time_audit import SPECS


def test_cleanliness_gate_covers_all_direct_child_tables():
    tables = {spec.table for spec in SPECS}
    assert tables == {
        "agentops", "aichats", "x", "meetings", "media", "finances", "gmail",
        "communications", "switchboard", "notes", "articles", "maps", "charts",
        "youtube", "website_events",
    }
    chats = next(spec for spec in SPECS if spec.table == "aichats")
    assert chats.many_to_one is True
    assert all(not spec.many_to_one for spec in SPECS if spec.table != "aichats")
