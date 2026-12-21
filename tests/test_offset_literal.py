import pytest

from sql_doctor.analyze import diagnose


@pytest.mark.parametrize(("literal", "count"), [("1.5", None), ("'some'", None), ("2000", 2000)])
def test_offset_literal_does_not_abort_structural_diagnosis(literal, count):
    result = diagnose(f"SELECT id FROM orders OFFSET {literal}")
    assert result["parsed"] is True
    assert result["structure"]["offset"] == count
