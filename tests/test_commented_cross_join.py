import pytest

from sql_doctor.analyze import diagnose


@pytest.mark.parametrize("separator", [" /* intended cartesian product */ ", " -- cartesian\n "])
def test_comment_between_cross_join_keywords(separator):
    sql = "SELECT a.id FROM a CROSS" + separator + "JOIN b"
    assert any(f["evidence"] == "CROSS JOIN" for f in diagnose(sql)["findings"])
    assert not any(f["evidence"] == "CROSS JOIN" for f in diagnose(sql + " WHERE a.id = b.id")["findings"])


def test_cross_join_in_comment_is_not_a_join():
    assert not any(f["evidence"] == "CROSS JOIN" for f in diagnose("SELECT 1 /* CROSS JOIN t */")["findings"])