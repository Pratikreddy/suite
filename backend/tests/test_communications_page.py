from backend.api_v2.routes.communications import _safe_attachments


def test_whis_attachments_expose_id_only_media_urls():
    rows = _safe_attachments([
        {
            "path": "/Users/p/Desktop/suite/data/children/communications/runtime/media/voice.ogg",
            "media_type": "audio/ogg",
            "transcription_status": "complete",
        }
    ])

    assert rows == [{
        "media_type": "audio/ogg",
        "transcription_status": "complete",
        "content_url": "/v2/communications/media/voice.ogg",
    }]
    assert "/Users/" not in str(rows)
