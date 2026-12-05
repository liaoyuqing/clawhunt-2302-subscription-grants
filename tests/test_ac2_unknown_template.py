"""AC2: a template id outside the registry is rejected with 422."""
from __future__ import annotations

import uuid


def test_unknown_template_returns_422(client):
    member = str(uuid.uuid4())
    resp = client.post(
        "/api/mini/subscriptions/grants",
        json={"trigger": "ticket_reminder", "results": [{"template_id": "tpl_does_not_exist", "result": "accept"}]},
        headers={"X-Member-Id": member},
    )
    assert resp.status_code == 422, resp.text
    body = resp.json()
    assert any("template_id" in str(detail.get("loc", [])) for detail in body["detail"])


def test_known_template_is_accepted(client):
    member = str(uuid.uuid4())
    resp = client.post(
        "/api/mini/subscriptions/grants",
        json={"trigger": "ticket_reminder", "results": [{"template_id": "tpl_ticket_remind", "result": "accept"}]},
        headers={"X-Member-Id": member},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["applied"][0]["quota_after"] == 1


def test_unknown_trigger_returns_422(client):
    member = str(uuid.uuid4())
    resp = client.post(
        "/api/mini/subscriptions/grants",
        json={"trigger": "unheard_of", "results": [{"template_id": "tpl_ticket_remind", "result": "accept"}]},
        headers={"X-Member-Id": member},
    )
    assert resp.status_code == 422, resp.text


def test_unknown_result_token_returns_422(client):
    member = str(uuid.uuid4())
    resp = client.post(
        "/api/mini/subscriptions/grants",
        json={"trigger": "ticket_reminder", "results": [{"template_id": "tpl_ticket_remind", "result": "accepted"}]},
        headers={"X-Member-Id": member},
    )
    assert resp.status_code == 422, resp.text


def test_422_leaves_no_row_behind(client, session):
    from app import service

    member = str(uuid.uuid4())
    resp = client.post(
        "/api/mini/subscriptions/grants",
        json={"trigger": "ticket_reminder", "results": [{"template_id": "tpl_unknown", "result": "accept"}]},
        headers={"X-Member-Id": member},
    )
    assert resp.status_code == 422
    assert service.list_grants(session, uuid.UUID(member)) == []

