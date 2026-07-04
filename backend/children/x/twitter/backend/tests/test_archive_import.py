import json
import zipfile
from pathlib import Path

from twit.archive_import import _suite_short_hash, import_archive
from twit.db import TwitDB


def _js_payload(name: str, payload: list[dict]) -> str:
    return f"window.YTD.{name}.part0 = {json.dumps(payload)};"


def test_archive_import_places_media_at_suite_resolvable_name(tmp_path):
    archive = tmp_path / "twitter-archive.zip"
    media_url = "https://pbs.twimg.com/media/archive_img.jpg"
    tweet_id = "12345"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr(
            "data/account.js",
            _js_payload("account", [{"account": {"username": "example"}}]),
        )
        zf.writestr(
            "data/tweets.js",
            _js_payload(
                "tweets",
                [
                    {
                        "tweet": {
                            "id_str": tweet_id,
                            "created_at": "Fri Jul 03 12:00:00 +0000 2026",
                            "full_text": "archive post with original media",
                            "favorite_count": "7",
                            "retweet_count": "2",
                            "entities": {"urls": []},
                            "extended_entities": {
                                "media": [
                                    {
                                        "type": "photo",
                                        "media_url_https": media_url,
                                        "ext_alt_text": "architecture diagram",
                                    }
                                ]
                            },
                        }
                    }
                ],
            ),
        )
        zf.writestr(f"data/tweets_media/{tweet_id}-archive_img.jpg", b"original-image-bytes")

    db = TwitDB(tmp_path / "twit.db")
    media_root = tmp_path / "media"
    result = import_archive(db, archive, media_root=media_root)
    expected = media_root / f"{tweet_id}-{_suite_short_hash(media_url)}.jpg"

    assert result["status"] == "completed"
    assert result["tweets_seen"] == 1
    assert result["images_copied"] == 1
    assert expected.read_bytes() == b"original-image-bytes"
    assert db.get_post_by_url(f"https://x.com/example/status/{tweet_id}") is not None
