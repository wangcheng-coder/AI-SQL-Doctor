from sql_doctor.analyze import diagnose


def test_postgres_ilike_with_leading_wildcard_reports_pattern():
    result = diagnose("SELECT id FROM people WHERE name ILIKE '%ann'")
    assert any("ILIKE '%ann'" in f["evidence"] for f in result["findings"])


def test_postgres_ilike_prefix_does_not_report_leading_wildcard():
    result = diagnose("SELECT id FROM people WHERE name ILIKE 'ann%'")
    assert not any("ILIKE" in f["evidence"] for f in result["findings"])
