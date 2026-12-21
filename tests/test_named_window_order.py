import pytest

from sql_doctor.analyze import diagnose


def warnings(sql, dialect="postgres"):
    result = diagnose(sql, dialect=dialect)
    assert result["parsed"]
    return [row["evidence"] for row in result["findings"] if row["name"] == "窗口函数没有 ORDER BY"]


@pytest.mark.parametrize("dialect", ["postgres", "mysql"])
def test_named_window_order_is_inherited(dialect):
    assert not warnings("SELECT ROW_NUMBER() OVER w FROM t WINDOW w AS (ORDER BY k)", dialect)
    assert not warnings("SELECT RANK() OVER w2 FROM t WINDOW w1 AS (ORDER BY k), w2 AS (w1)", dialect)


def test_named_unordered_window_still_warns_in_its_own_scope():
    found = warnings("SELECT ROW_NUMBER() OVER w FROM (SELECT RANK() OVER w AS n FROM t "
                     "WINDOW w AS (ORDER BY k)) AS s WINDOW w AS (PARTITION BY n)")
    assert len(found) == 1 and "ROW_NUMBER" in found[0]


def test_postgres_window_identifier_case():
    assert not warnings('SELECT RANK() OVER Mixed FROM t WINDOW mixed AS (ORDER BY k)')
    assert warnings('SELECT RANK() OVER "Mixed" FROM t WINDOW "Mixed" AS (PARTITION BY k), mixed AS (ORDER BY k)')
