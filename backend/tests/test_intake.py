import io

from openpyxl import Workbook

from tests.conftest import PASSWORD, register


def paste(client, websites, name="Monday batch"):
    return client.post("/api/campaigns/paste", json={"name": name, "websites": websites})


def test_paste_normalises_dedupes_and_reports_invalid(client, owner):
    r = paste(client, "https://www.alpha.io/pricing\nalpha.io\nbeta.com, not_valid, linkedin.com/company/x\n")
    assert r.status_code == 201, r.text
    rep = r.json()["report"]
    assert rep["counts"] == {"accepted": 2, "new_companies": 2, "already_in_workspace": 0, "duplicates": 1,
                             "invalid": 2, "suppressed": 0}
    assert {a["domain"] for a in rep["accepted"]} == {"alpha.io", "beta.com"}
    assert rep["duplicates"][0]["first_row"] == 1
    cid = r.json()["id"]
    detail = client.get(f"/api/campaigns/{cid}").json()
    assert len(detail["companies"]) == 2
    assert all(c["status"] == "pending" and c["display_name"] is None for c in detail["companies"])


def test_duplicate_company_across_campaigns_is_relinked_not_duplicated(client, owner):
    paste(client, "alpha.io")
    r = paste(client, "https://alpha.io/about\ngamma.dev", name="Week 2")
    counts = r.json()["report"]["counts"]
    assert counts["new_companies"] == 1 and counts["already_in_workspace"] == 1
    assert client.get("/api/companies").json()["total"] == 2
    company = client.get("/api/companies", params={"q": "alpha"}).json()["items"][0]
    assert len(client.get(f"/api/companies/{company['id']}").json()["campaigns"]) == 2


def test_all_invalid_creates_nothing(client, owner):
    r = paste(client, "nope\nlocalhost")
    assert r.status_code == 422
    assert r.json()["detail"]["report"]["counts"]["invalid"] == 2
    assert client.get("/api/campaigns").json() == []


def test_suppressed_domain_is_not_imported(client, owner):
    assert client.post("/api/workspace/suppressions", json={"domain": "https://www.alpha.io"}).status_code == 201
    r = paste(client, "alpha.io\nbeta.com")
    assert r.json()["report"]["counts"]["suppressed"] == 1
    assert client.get("/api/companies").json()["total"] == 1


def test_row_limit(client, owner):
    r = paste(client, "\n".join(f"site{i}.com" for i in range(501)))
    assert r.status_code == 422


def test_csv_upload(client, owner):
    r = client.post("/api/campaigns/upload", data={"name": "CSV"},
                    files={"file": ("list.csv", b"website\nalpha.io\nbeta.com\n", "text/csv")})
    assert r.status_code == 201, r.text
    camp = client.get(f"/api/campaigns/{r.json()['id']}").json()
    assert camp["source"] == "csv" and camp["source_filename"] == "list.csv"
    assert [c["source_row"] for c in camp["companies"]] == [2, 3]


def test_xlsx_upload(client, owner):
    wb = Workbook()
    wb.active.append(["domain"])
    wb.active.append(["delta.ai"])
    buf = io.BytesIO()
    wb.save(buf)
    r = client.post("/api/campaigns/upload", data={"name": "XLSX"},
                    files={"file": ("list.xlsx", buf.getvalue(), "application/octet-stream")})
    assert r.status_code == 201, r.text


def test_unsupported_file_type(client, owner):
    r = client.post("/api/campaigns/upload", data={"name": "x"}, files={"file": ("a.pdf", b"%PDF", "application/pdf")})
    assert r.status_code == 415


def test_intake_writes_audit_and_run_timeline(client, owner):
    cid = paste(client, "alpha.io").json()["id"]
    audit = client.get("/api/audit", params={"action": "campaign."}).json()["items"]
    assert audit[0]["entity_id"] == cid
    runs = client.get("/api/runs").json()
    run = client.get(f"/api/runs/{runs[0]['id']}").json()
    assert run["agent"] == "campaign_intake" and run["status"] == "succeeded"
    assert [e["type"] for e in run["events"]] == ["started", "decision", "completed"]


def _add_member(client, role, email):
    r = client.post("/api/workspace/members", json={
        "email": email, "full_name": "Member", "role": role, "temporary_password": PASSWORD})
    assert r.status_code == 201, r.text


def test_viewer_cannot_create_campaign(client, owner):
    _add_member(client, "viewer", "viewer@example.com")
    client.post("/api/auth/logout")
    client.post("/api/auth/login", json={"email": "viewer@example.com", "password": PASSWORD})
    assert paste(client, "alpha.io").status_code == 403
    assert client.get("/api/campaigns").status_code == 200


def test_workspace_isolation(client, owner, monkeypatch):
    cid = paste(client, "alpha.io").json()["id"]
    from app.core import config
    monkeypatch.setattr(config.get_settings(), "allow_open_registration", True)
    client.post("/api/auth/logout")
    register(client, email="other@example.com", workspace="Other")
    assert client.get(f"/api/campaigns/{cid}").status_code == 404
    assert client.get("/api/companies").json()["total"] == 0
    assert client.get("/api/audit").json()["items"][0]["action"].startswith("auth.")
