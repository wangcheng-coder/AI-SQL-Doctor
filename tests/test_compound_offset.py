import pytest

from sql_doctor.analyze import diagnose


@pytest.mark.parametrize("operator", ["UNION ALL", "INTERSECT", "EXCEPT"])
def test_unbounded_offset_on_top_level_set_result(operator):
    report = diagnose(f"SELECT id FROM a {operator} SELECT id FROM b ORDER BY id OFFSET 8")
    assert any(f["evidence"] == "OFFSET 8" for f in report["findings"])


def test_bounded_offset_on_set_result_does_not_warn():
    report = diagnose("SELECT id FROM a UNION ALL SELECT id FROM b ORDER BY id LIMIT 5 OFFSET 8")
    assert not any(f["evidence"] == "OFFSET 8" for f in report["findings"])
