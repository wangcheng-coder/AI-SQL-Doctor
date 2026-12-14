import json
from pathlib import Path

from fastapi.testclient import TestClient

from sql_doctor.api import create_app

ROOT = Path(__file__).resolve().parents[1]


def test_english_star_join_finding_keeps_no_speedup_claim():
    client = TestClient(create_app(":memory:"))
    body = {"sql": "SELECT * FROM orders o JOIN customers c ON o.customer_id = c.id"}
    english = client.post("/api/diagnose", json=body, headers={"Accept-Language": "en"})
    findings = english.json()["report"]["findings"]
    hit = next(item for item in findings if item["name"] == "A join returns every column")
    assert hit["severity"] == "medium"
    assert "speedup" in hit["verification"]
    assert english.json()["report"]["performance_claim"] is None


def test_english_order_by_without_limit_keeps_sql_evidence():
    client = TestClient(create_app(":memory:"))
    body = {"sql": "SELECT id FROM orders ORDER BY created_at"}
    english = client.post("/api/diagnose", json=body, headers={"Accept-Language": "en"})
    hit = next(item for item in english.json()["report"]["findings"] if item["name"] == "ORDER BY has no LIMIT")
    assert hit["severity"] == "info"
    assert "ORDER BY created_at" in hit["evidence"]
    assert "speedup" in hit["verification"]
    assert english.json()["report"]["performance_claim"] is None


def test_english_unqualified_write_keeps_sql_evidence():
    client = TestClient(create_app(":memory:"))
    body = {"sql": "UPDATE orders SET status = 'closed'"}
    english = client.post("/api/diagnose", json=body, headers={"Accept-Language": "en"})
    hit = next(item for item in english.json()["report"]["findings"] if item["name"] == "DELETE or UPDATE has no WHERE")
    assert hit["severity"] == "high"
    assert "UPDATE orders SET status" in hit["evidence"]
    assert "speedup" in hit["verification"]
    assert english.json()["report"]["performance_claim"] is None
    assert english.json()["report"]["index_candidates"] == []


def test_english_not_in_subquery_keeps_sql_evidence():
    client = TestClient(create_app(":memory:"))
    body = {"sql": "SELECT id FROM orders WHERE customer_id NOT IN (SELECT id FROM customers)"}
    english = client.post("/api/diagnose", json=body, headers={"Accept-Language": "en"})
    hit = next(item for item in english.json()["report"]["findings"] if item["name"] == "NOT IN subquery has a NULL trap")
    assert hit["severity"] == "medium"
    assert "NOT" in hit["evidence"] and "SELECT" in hit["evidence"]
    assert "speedup" in hit["verification"]
    assert english.json()["report"]["performance_claim"] is None
    assert english.json()["report"]["index_candidates"] == []


def test_english_having_without_group_by_keeps_sql_evidence():
    client = TestClient(create_app(":memory:"))
    body = {"sql": "SELECT id FROM orders HAVING count(*) > 1"}
    english = client.post("/api/diagnose", json=body, headers={"Accept-Language": "en"})
    hit = next(item for item in english.json()["report"]["findings"] if item["name"] == "HAVING has no GROUP BY")
    assert hit["severity"] == "info"
    assert "HAVING" in hit["evidence"]
    assert "speedup" in hit["verification"]
    assert english.json()["report"]["performance_claim"] is None


def test_english_insert_without_column_list_keeps_sql_evidence():
    client = TestClient(create_app(":memory:"))
    body = {"sql": "INSERT INTO orders VALUES (1, 'open')"}
    english = client.post("/api/diagnose", json=body, headers={"Accept-Language": "en"})
    hit = next(item for item in english.json()["report"]["findings"] if item["name"] == "INSERT has no column list")
    assert hit["severity"] == "medium"
    assert "INSERT INTO orders" in hit["evidence"]
    assert "speedup" in hit["verification"]
    assert english.json()["report"]["performance_claim"] is None
    assert english.json()["report"]["index_candidates"] == []


def test_english_union_without_all_keeps_evidence():
    client = TestClient(create_app(":memory:"))
    body = {"sql": "SELECT id FROM orders UNION SELECT id FROM customers"}
    english = client.post("/api/diagnose", json=body, headers={"Accept-Language": "en"})
    hit = next(item for item in english.json()["report"]["findings"] if item["name"] == "UNION has no ALL")
    assert hit["severity"] == "info"
    assert hit["evidence"] == "UNION"
    assert "speedup" in hit["verification"]
    assert english.json()["report"]["performance_claim"] is None


def test_english_distinct_without_join_keeps_evidence():
    client = TestClient(create_app(":memory:"))
    body = {"sql": "SELECT DISTINCT id FROM orders"}
    english = client.post("/api/diagnose", json=body, headers={"Accept-Language": "en"})
    hit = next(item for item in english.json()["report"]["findings"] if item["name"] == "DISTINCT has no JOIN")
    assert hit["severity"] == "info"
    assert hit["evidence"] == "DISTINCT"
    assert "speedup" in hit["verification"]
    assert english.json()["report"]["performance_claim"] is None


def test_english_nested_select_star_keeps_evidence():
    client = TestClient(create_app(":memory:"))
    body = {"sql": "SELECT id FROM (SELECT * FROM orders) s"}
    english = client.post("/api/diagnose", json=body, headers={"Accept-Language": "en"})
    hit = next(item for item in english.json()["report"]["findings"] if item["name"] == "A subquery returns every column")
    assert hit["severity"] == "info"
    assert hit["evidence"] == "SELECT *"
    assert "speedup" in hit["verification"]
    assert english.json()["report"]["performance_claim"] is None


def test_english_update_set_subquery_keeps_evidence():
    client = TestClient(create_app(":memory:"))
    body = {"sql": "UPDATE orders SET status = (SELECT name FROM customers WHERE id = orders.customer_id)"}
    english = client.post("/api/diagnose", json=body, headers={"Accept-Language": "en"})
    hit = next(item for item in english.json()["report"]["findings"] if item["name"] == "UPDATE SET uses a subquery")
    assert hit["severity"] == "medium"
    assert "SELECT" in hit["evidence"]
    assert "speedup" in hit["verification"]
    assert english.json()["report"]["performance_claim"] is None
    assert english.json()["report"]["index_candidates"] == []


def test_english_between_on_expression_keeps_evidence():
    client = TestClient(create_app(":memory:"))
    body = {"sql": "SELECT id FROM orders WHERE id + 1 BETWEEN 1 AND 10"}
    english = client.post("/api/diagnose", json=body, headers={"Accept-Language": "en"})
    hit = next(item for item in english.json()["report"]["findings"] if item["name"] == "BETWEEN wraps an expression")
    assert hit["severity"] == "medium"
    assert "BETWEEN" in hit["evidence"]
    assert "speedup" in hit["verification"]
    assert english.json()["report"]["performance_claim"] is None


def test_english_distinct_with_group_by_keeps_evidence():
    client = TestClient(create_app(":memory:"))
    body = {"sql": "SELECT DISTINCT dept FROM orders GROUP BY dept"}
    english = client.post("/api/diagnose", json=body, headers={"Accept-Language": "en"})
    hit = next(item for item in english.json()["report"]["findings"] if item["name"] == "DISTINCT and GROUP BY appear together")
    assert hit["severity"] == "info"
    assert hit["evidence"] == "DISTINCT"
    assert "speedup" in hit["verification"]
    assert english.json()["report"]["performance_claim"] is None


def test_english_vacuum_keeps_evidence():
    client = TestClient(create_app(":memory:"))
    body = {"sql": "VACUUM orders"}
    english = client.post("/api/diagnose", json=body, headers={"Accept-Language": "en"})
    hit = next(item for item in english.json()["report"]["findings"] if item["name"] == "VACUUM or ANALYZE changes statistics")
    assert hit["severity"] == "info"
    assert hit["evidence"] == "VACUUM"
    assert "speedup" in hit["verification"]
    assert english.json()["report"]["performance_claim"] is None
    assert english.json()["report"]["index_candidates"] == []


def test_english_for_update_keeps_evidence():
    client = TestClient(create_app(":memory:"))
    body = {"sql": "SELECT id FROM orders FOR UPDATE"}
    english = client.post("/api/diagnose", json=body, headers={"Accept-Language": "en"})
    hit = next(item for item in english.json()["report"]["findings"] if item["name"] == "SELECT takes a row lock")
    assert hit["severity"] == "info"
    assert hit["evidence"] == "FOR UPDATE"
    assert "speedup" in hit["verification"]
    assert english.json()["report"]["performance_claim"] is None


def test_english_offset_without_limit_keeps_evidence():
    client = TestClient(create_app(":memory:"))
    body = {"sql": "SELECT id FROM orders OFFSET 10"}
    english = client.post("/api/diagnose", json=body, headers={"Accept-Language": "en"})
    hit = next(item for item in english.json()["report"]["findings"] if item["name"] == "OFFSET has no LIMIT")
    assert hit["severity"] == "info"
    assert hit["evidence"] == "OFFSET 10"
    assert "speedup" in hit["verification"]
    assert english.json()["report"]["performance_claim"] is None


def test_english_merge_keeps_evidence():
    client = TestClient(create_app(":memory:"))
    body = {
        "sql": "MERGE INTO orders USING customers ON orders.id = customers.id "
        "WHEN MATCHED THEN UPDATE SET name = customers.name"
    }
    english = client.post("/api/diagnose", json=body, headers={"Accept-Language": "en"})
    hit = next(item for item in english.json()["report"]["findings"] if item["name"] == "MERGE changes rows by match")
    assert hit["severity"] == "medium"
    assert hit["evidence"] == "MERGE"
    assert "speedup" in hit["verification"]
    assert english.json()["report"]["performance_claim"] is None
    assert english.json()["report"]["index_candidates"] == []


def test_english_truncate_keeps_evidence():
    client = TestClient(create_app(":memory:"))
    body = {"sql": "TRUNCATE orders"}
    english = client.post("/api/diagnose", json=body, headers={"Accept-Language": "en"})
    hit = next(item for item in english.json()["report"]["findings"] if item["name"] == "TRUNCATE empties the table")
    assert hit["severity"] == "high"
    assert "TRUNCATE" in hit["evidence"]
    assert "speedup" in hit["verification"]
    assert english.json()["report"]["performance_claim"] is None
    assert english.json()["report"]["index_candidates"] == []


def test_english_cross_join_without_where_keeps_evidence():
    client = TestClient(create_app(":memory:"))
    body = {"sql": "SELECT id FROM orders CROSS JOIN customers"}
    english = client.post("/api/diagnose", json=body, headers={"Accept-Language": "en"})
    hit = next(item for item in english.json()["report"]["findings"] if item["name"] == "CROSS JOIN has no WHERE")
    assert hit["severity"] == "info"
    assert hit["evidence"] == "CROSS JOIN"
    assert "speedup" in hit["verification"]
    assert english.json()["report"]["performance_claim"] is None


def test_english_findings_keep_no_speedup_claim():
    client = TestClient(create_app(":memory:"))
    body = {"sql": "SELECT id FROM orders", "explain": "Seq Scan on orders  (cost=0.00..1.00 rows=1 width=4)"}
    chinese = client.post("/api/diagnose", json=body)
    assert chinese.json()["report"]["findings"][0]["name"] == "顺序扫描"
    assert chinese.json()["report"]["performance_claim"] is None
    english = client.post("/api/diagnose", json=body, headers={"Accept-Language": "en"})
    assert english.json()["report"]["findings"][0]["name"] == "Sequential scan"
    assert english.json()["report"]["performance_claim"] is None
    called = client.post("/mcp", json={
        "jsonrpc": "2.0", "id": 3, "method": "tools/call",
        "params": {"name": "sql_diagnose", "arguments": {"sql": "SELECT id FROM orders; DELETE FROM orders", "locale": "en"}},
    })
    payload = json.loads(called.json()["result"]["content"][0]["text"])
    assert payload["findings"][0]["name"] == "Multiple statements"
    assert payload["performance_claim"] is None
    assert "speedup" in payload["message"]
    spring = (ROOT / "spring-ai" / "application-mcp.yml").read_text(encoding="utf-8")
    sample = (ROOT / "nacos" / "spring-mcp.yaml").read_text(encoding="utf-8")
    assert "nacos:" in spring
    assert "127.0.0.1" not in spring
    assert "${MCP_SERVICE_URL}" in sample
