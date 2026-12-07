"""The privacy and data-deletion pages are public and name the distributor."""

from __future__ import annotations

from tests.app.support import WebClient
from thokdesk.app.runtime import Runtime


def test_privacy_page_is_public(client: WebClient, runtime: Runtime) -> None:
    response = client.get("/privacy", auth=None)
    assert response.status_code == 200
    assert "Privacy policy" in response.text
    assert runtime.world.distributor_name.split(",")[0] in response.text
    assert "/data-deletion" in response.text


def test_data_deletion_page_is_public(client: WebClient) -> None:
    response = client.get("/data-deletion", auth=None)
    assert response.status_code == 200
    assert "Delete your data" in response.text
