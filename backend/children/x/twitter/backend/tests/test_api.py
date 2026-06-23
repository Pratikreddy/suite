from fastapi.testclient import TestClient

from twit.api import create_app
from twit.db import TwitDB
from twit.legacy import import_legacy

from pathlib import Path


FIXTURE = Path(__file__).parent / "fixtures" / "legacy"


def test_read_only_api_status_search_and_thread(tmp_path):
    db_path = tmp_path / "twit.db"
    db = TwitDB(db_path)
    import_legacy(db, FIXTURE)
    client = TestClient(create_app(db_path))

    assert client.get("/health").json()["ok"] is True
    assert client.get("/stats").json()["posts"] == 2
    search = client.get("/search", params={"q": "robotics"}).json()
    assert search
    thread = client.get(f"/posts/{search[0]['post_id']}/thread").json()
    assert "post" in thread

