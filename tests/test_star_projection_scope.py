import pytest

from sql_doctor.analyze import diagnose


@pytest.mark.parametrize("sql", [
    "SELECT COUNT(*) FROM orders",
    "SELECT COUNT(*) FROM orders o JOIN customers c ON o.customer_id=c.id",
    "SELECT id FROM orders WHERE id IN (SELECT COUNT(*) FROM customers)",
])
def test_aggregate_star_does_not_claim_all_columns_are_projected(sql):
    report = diagnose(sql)
    assert report["structure"]["select_star"] is False
    assert not any(item["evidence"] == "SELECT *" for item in report["findings"])


def test_nested_qualified_wildcard_still_appears_in_structure():
    report = diagnose("SELECT s.id FROM (SELECT o.* FROM orders o) s")
    assert report["structure"]["select_star"] is True
