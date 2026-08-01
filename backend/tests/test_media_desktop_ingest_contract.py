from __future__ import annotations

from types import SimpleNamespace

import pytest

from backend.api_v2.errors import ApiError
from backend.api_v2.models import DesktopMediaIngestRequest
from backend.api_v2.routes.media import ingest_desktop


def test_desktop_media_ingest_keeps_source_by_default() -> None:
    request = DesktopMediaIngestRequest(confirmation="ingest_desktop_media")
    assert request.clear_source is False


def test_desktop_media_ingest_rejects_source_clear_without_separate_action() -> None:
    request = DesktopMediaIngestRequest(
        confirmation="ingest_desktop_media",
        clear_source=True,
    )
    with pytest.raises(ApiError) as raised:
        ingest_desktop(SimpleNamespace(body=request))
    assert raised.value.status_code == 409
    assert raised.value.code == "desktop_media_source_clear_not_approved"
