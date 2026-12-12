import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.db.session import get_engine
from app.integrations import registry
from app.integrations.base import HealthResult


def test_empty_workspace_dashboard_is_all_zero(client, owner):
    d = client.get("/api/dashboard").json()
    assert d["companies"]["total"] == 0 and d["campaigns"]["total"] == 0
    assert d["usage_this_month"] == []
    assert all(i["status"] == "not_configured" for i in d["integrations"])


def test_configure_integration_encrypts_and_never_returns_secret(client, owner):
    r = client.put("/api/integrations/hunter", json={"values": {"api_key": "hk_secret_value_1234"}})
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "configured"
    assert "hk_secret_value_1234" not in r.text
    assert body["secret_hints"]["api_key"].endswith("1234")
    with get_engine().connect() as conn:
        blob = conn.execute(text("select secrets_encrypted from integrations")).scalar()
    assert b"hk_secret_value_1234" not in bytes(blob)
    audit = client.get("/api/audit", params={"action": "integration."}).json()["items"][0]
    assert "hk_secret_value_1234" not in str(audit)


def test_missing_required_field(client, owner):
    assert client.put("/api/integrations/hunter", json={"values": {}}).status_code == 422


def test_unavailable_provider_is_refused(client, owner):
    r = client.put("/api/integrations/openenrich", json={"values": {"base_url": "http://localhost:9"}})
    assert r.status_code == 409


def test_failed_health_check_is_reported_as_error(client, owner, monkeypatch):
    d = registry.PROVIDERS["hunter"]
    monkeypatch.setitem(registry.PROVIDERS, "hunter", type(d)(**{**d.__dict__,
        "health_check": lambda cfg: HealthResult(False, "Hunter returned HTTP 401: credentials were rejected")}))
    client.put("/api/integrations/hunter", json={"values": {"api_key": "bad_key_000000"}})
    r = client.post("/api/integrations/hunter/test").json()
    assert r["ok"] is False and r["integration"]["status"] == "error"
    assert "401" in r["integration"]["last_error"]
    usage = client.get("/api/dashboard").json()["usage_this_month"]
    assert usage == [{"provider": "hunter", "calls": 1, "cost_usd": None}]


def test_test_before_configure(client, owner):
    assert client.post("/api/integrations/hunter/test").status_code == 409


def test_audit_log_is_append_only(client, owner):
    with pytest.raises(DBAPIError):
        with get_engine().begin() as conn:
            conn.execute(text("update audit_logs set action = 'tampered'"))
    with pytest.raises(DBAPIError):
        with get_engine().begin() as conn:
            conn.execute(text("delete from audit_logs"))


def test_suppressions(client, owner):
    assert client.post("/api/workspace/suppressions", json={"email": "Person@Example.com"}).status_code == 201
    assert client.post("/api/workspace/suppressions", json={"email": "person@example.com"}).status_code == 409
    assert client.post("/api/workspace/suppressions", json={}).status_code == 422
    sid = client.get("/api/workspace/suppressions").json()[0]["id"]
    assert client.delete(f"/api/workspace/suppressions/{sid}").status_code == 204


def test_last_owner_cannot_be_demoted(client, owner):
    uid = owner["user"]["id"]
    assert client.patch(f"/api/workspace/members/{uid}", json={"role": "admin"}).status_code == 409


def test_workspace_timezone_validation(client, owner):
    assert client.patch("/api/workspace", json={"timezone": "Mars/Base"}).status_code == 422
    assert client.patch("/api/workspace", json={"timezone": "Europe/London"}).json()["timezone"] == "Europe/London"
