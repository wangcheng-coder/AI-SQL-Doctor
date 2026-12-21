import json

from sql_doctor.analyze import diagnose, parse_explain


def test_json_and_text_report_the_same_read_heavy_buffer_finding():
    text = "Index Scan  (cost=0.01..1.00 rows=2 width=4)\n  Buffers: shared hit=0 read=150"
    plan = {"Node Type": "Index Scan", "Startup Cost": 0.01, "Total Cost": 1,
            "Plan Rows": 2, "Shared Hit Blocks": 0, "Shared Read Blocks": 150}
    raw = json.dumps([{"Plan": plan}])
    node = parse_explain(raw)[0]
    assert (node["shared_hit"], node["shared_read"]) == (0, 150)
    names = lambda payload: [item["name"] for item in diagnose("SELECT 1", payload)["findings"]]
    assert names(text) == names(raw) and names(raw)


def test_missing_buffer_stats_are_not_assumed_to_be_zero():
    node = parse_explain('{"Plan":{"Node Type":"Result","Shared Read Blocks":150}}')[0]
    assert node.get("shared_hit") is None and node.get("shared_read") == 150
