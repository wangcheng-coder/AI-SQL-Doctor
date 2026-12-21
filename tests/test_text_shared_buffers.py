import pytest

from sql_doctor.analyze import parse_explain


@pytest.mark.parametrize(("detail", "hit", "read"), [
    ("shared hit=12", 12, None),
    ("shared read=23", None, 23),
    ("shared hit=12, local read=500", 12, None),
    ("local hit=3 read=500", None, None),
    ("shared hit=12 read=23 dirtied=1, temp read=60 written=5", 12, 23),
])
def test_text_plan_tracks_shared_block_counters_in_their_own_group(detail, hit, read):
    plan = "Seq Scan on items  (cost=0.00..1.00 rows=2 width=4)\n  Buffers: " + detail
    node, = parse_explain(plan)
    assert (node.get("shared_hit"), node.get("shared_read")) == (hit, read)