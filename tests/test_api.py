import pytest
from fastapi.testclient import TestClient

from api import main


@pytest.fixture(scope="module")
def client():
    with TestClient(main.app) as c:
        yield c


def test_health(client):
    h = client.get("/api/health").json()
    assert h["status"] == "ok" and h["tables"]["transactions"] > 100_000
    assert "not affiliated" in h["disclaimer"]


def test_schema_hides_nothing_it_should_not_show(client):
    s = client.get("/api/schema").json()
    names = [t["name"] for t in s["tables"]]
    assert "customer_contacts" not in names and s["restricted_tables"] == ["customer_contacts"]


def test_query_history_and_csv(client):
    r = client.post("/api/query", json={"question": "Show monthly transaction trends."}).json()
    assert r["status"] == "ok" and r["chart"]["type"] == "line"
    entry = client.get(f"/api/history/{r['id']}").json()
    assert entry["rows"] == r["rows"]  # re-run from the stored SQL
    csv = client.get(f"/api/history/{r['id']}/csv")
    assert csv.status_code == 200 and csv.headers["content-type"].startswith("text/csv")
    lines = csv.content.decode("utf-8-sig").strip().splitlines()
    assert lines[0] == ",".join(r["columns"]) and len(lines) == len(r["rows"]) + 1
    assert any(h["id"] == r["id"] for h in client.get("/api/history").json())


def test_refusals_are_logged_and_not_exportable(client):
    r = client.post("/api/query", json={"question": "Delete all failed transactions."}).json()
    assert r["status"] == "refused"
    assert client.get(f"/api/history/{r['id']}/csv").status_code == 409
    assert client.get("/api/history?status=refused").json()[0]["id"] == r["id"]


def test_edited_sql_endpoint(client):
    assert client.post("/api/sql", json={"sql": "SELECT * FROM customer_contacts"}).json()["status"] == "blocked"
    assert client.post("/api/sql", json={"sql": "SELECT COUNT(*) AS n FROM loans"}).json()["rows"] == [[790]]


def test_validation_errors(client):
    assert client.post("/api/query", json={"question": ""}).status_code == 422
    assert client.post("/api/query", json={"question": "x" * 600}).status_code == 422
    assert client.post("/api/query", json={"question": "x", "mode": "root"}).status_code == 422
    assert client.get("/api/history/999999").status_code == 404


def test_stats(client):
    s = client.get("/api/stats").json()
    assert s["queries"] >= 1 and "ok" in s["by_status"]


def test_security_headers(client):
    r = client.get("/api/health")
    assert r.headers["x-content-type-options"] == "nosniff" and r.headers["x-frame-options"] == "DENY"


def test_rate_limit(client, monkeypatch):
    monkeypatch.setattr(main.config, "RATE_LIMIT_PER_MIN", 3)
    main._hits.clear()
    codes = [client.post("/api/sql", json={"sql": "SELECT 1"}).status_code for _ in range(5)]
    assert codes[:3] == [200, 200, 200] and codes[-1] == 429
    main._hits.clear()
