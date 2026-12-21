import json

from sql_doctor.analyze import diagnose


def test_irregular_text_indentation_matches_json_direct_children():
    sql = "SELECT 1"
    text = """Append  (cost=0.00..100.00 rows=400 width=4)
      ->  Sort  (cost=0.00..65.00 rows=200 width=4)
            ->  Seq Scan on a  (cost=0.00..45.00 rows=200 width=4)
      ->  Seq Scan on b  (cost=0.00..30.00 rows=200 width=4)"""
    def node(kind, cost, children=()):
        return {"Node Type": kind, "Total Cost": cost, "Plan Rows": 200, "Plans": list(children)}
    plan = node("Append", 100, [node("Sort", 65, [node("Seq Scan", 45)]), node("Seq Scan", 30)])
    for raw in [text, json.dumps([{"Plan": plan}])]:
        report = diagnose(sql, raw)
        assert [n["exclusive_cost"] for n in report["cost_shares"]] == [5, 20, 45, 30]
        assert report["performance_claim"] is None
