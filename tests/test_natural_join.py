import pytest

from sql_doctor.analyze import diagnose


def missing_predicate(sql):
    return any(f["name"] == "\u8fde\u63a5\u6ca1\u6709\u6761\u4ef6" for f in diagnose(sql)["findings"])


@pytest.mark.parametrize("join", ["NATURAL JOIN", "NATURAL LEFT JOIN"])
def test_natural_join_has_implicit_key_matching(join):
    assert not missing_predicate(f"SELECT a.id FROM a {join} b")


def test_missing_predicate_is_still_reported_for_cartesian_join():
    assert missing_predicate("SELECT a.id FROM a CROSS JOIN b")
