"""AC4: GET returns the quota and always_rejected of every scene."""
from __future__ import annotations

import uuid


def test_get_returns_each_scene_quota_and_flag(client):
    member = str(uuid.uuid4())
    client.post(
        "/api/mini/subscriptions/grants",
        json={"trigger": "ticket_reminder", "results": [{"template_id": "tpl_ticket_remind", "result": "accept"}]},
        headers={"X-Member-Id": member},
    )
    client.post(
        "/api/mini/subscriptions/grants",
        json={"trigger": "butler_chat", "results": [{"template_id": "tpl_butler_reply", "result": "accept"}]},
        headers={"X-Member-Id": member},
    )
    client.post(
        "/api/mini/subscriptions/grants",
        json={"trigger": "post_publish", "results": [{"template_id": "tpl_post_audit", "result": "reject"}]},
        headers={"X-Member-Id": member},
    )
    resp = client.get("/api/mini/subscriptions/grants", headers={"X-Member-Id": member})
    assert resp.status_code == 200, resp.text
    items = {row["template_id"]: row for row in resp.json()["items"]}
    assert items["tpl_ticket_remind"]["quota"] == 1
    assert items["tpl_ticket_remind"]["scene"] == "ticket"
    assert items["tpl_butler_reply"]["quota"] == 1
    assert items["tpl_post_audit"]["quota"] == 0
    assert items["tpl_post_audit"]["reject_count"] == 1
    assert all(row["always_rejected"] is False for row in items.values())


def test_always_rejected_round_trips(client):
    member = str(uuid.uuid4())
    resp = client.post(
        "/api/mini/subscriptions/grants",
        json={
            "trigger": "signup_submit",
            "results": [{"template_id": "tpl_signup_ok", "result": "reject"}],
            "always_rejected": True,
        },
        headers={"X-Member-Id": member},
    )
    assert resp.status_code == 200, resp.text
    listing = client.get("/api/mini/subscriptions/grants", headers={"X-Member-Id": member}).json()
    row = [i for i in listing["items"] if i["template_id"] == "tpl_signup_ok"][0]
    assert row["always_rejected"] is True
    assert row["quota"] == 0


def test_filter_by_trigger_narrows_the_list(client):
    member = str(uuid.uuid4())
    for trigger, template in (
        ("ticket_reminder", "tpl_ticket_remind"),
        ("handoff_submit", "tpl_handoff_ok"),
    ):
        client.post(
            "/api/mini/subscriptions/grants",
            json={"trigger": trigger, "results": [{"template_id": template, "result": "accept"}]},
            headers={"X-Member-Id": member},
        )
    only = client.get(
        "/api/mini/subscriptions/grants",
        params={"trigger": "ticket_reminder"},
        headers={"X-Member-Id": member},
    ).json()["items"]
    assert [row["template_id"] for row in only] == ["tpl_ticket_remind"]


def test_empty_member_gets_empty_list(client):
    member = str(uuid.uuid4())
    resp = client.get("/api/mini/subscriptions/grants", headers={"X-Member-Id": member})
    assert resp.status_code == 200
    assert resp.json()["items"] == []


def test_unknown_trigger_filter_returns_422(client):
    resp = client.get(
        "/api/mini/subscriptions/grants",
        params={"trigger": "nope"},
        headers={"X-Member-Id": str(uuid.uuid4())},
    )
    assert resp.status_code == 422

