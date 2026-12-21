from sql_doctor.analyze import diagnose, diagnose_for_dialect, parse_explain

SQL = """
SELECT * FROM orders
WHERE lower(status) = 'open' AND customer_id = 1 AND note LIKE '%rush%'
ORDER BY created_at
LIMIT 20 OFFSET 5000
"""

EXPLAIN = """
Limit  (cost=0.00..10.00 rows=20 width=4) (actual time=0.100..0.200 rows=20 loops=1)
  ->  Seq Scan on orders  (cost=0.00..1000.00 rows=50 width=4) (actual time=0.050..80.000 rows=5000 loops=1)
        Filter: (status = 'open')
"""


def test_sql_and_explain_findings_do_not_claim_speedup():
    report = diagnose(SQL, EXPLAIN)
    assert report["parsed"] is True
    assert report["performance_claim"] is None
    assert "orders" in report["structure"]["tables"]
    names = {item["name"] for item in report["findings"]}
    assert "查询返回全部列" in names
    assert "前导模糊匹配" in names
    assert "深分页" in names
    assert "条件里的列套了函数" in names
    assert "顺序扫描" in names
    assert "行数估算误差" in names
    assert report["index_candidates"][0]["columns"] == ["customer_id", "created_at"]
    seq = next(item for item in report["findings"] if item["name"] == "顺序扫描")
    assert seq["severity"] == "info"


def test_write_statement_is_not_executed():
    report = diagnose("DELETE FROM orders WHERE id = 1")
    assert report["findings"][0]["severity"] == "high"
    assert report["index_candidates"] == []


def test_broken_sql_has_no_fake_structure():
    report = diagnose("SELECT FROM")
    assert report["parsed"] is False
    assert report["structure"] is None


def test_select_list_function_is_not_a_filter():
    report = diagnose("SELECT lower(name) FROM users")
    names = {item["name"] for item in report["findings"]}
    assert "条件里的列套了函数" not in names


def test_zero_actual_rows_does_not_divide_by_zero():
    report = diagnose(
        "SELECT id FROM users",
        "Seq Scan on users  (cost=0.00..1.00 rows=10 width=4) (actual time=0.010..0.020 rows=0 loops=1)",
    )
    names = {item["name"] for item in report["findings"]}
    assert "行数估算误差" in names


def test_explain_tree_rows():
    nodes = parse_explain(EXPLAIN)
    assert [node["kind"] for node in nodes] == ["Limit", "Seq Scan"]
    assert nodes[1]["actual_rows"] == 5000
    assert nodes[1]["relation"] == "orders"


def test_mysql_structure_does_not_read_postgres_plan():
    report = diagnose_for_dialect(
        "SELECT * FROM orders WHERE note LIKE '%rush%'",
        "type: ALL\nrows: 1000",
        "mysql",
    )
    names = {item["name"] for item in report["findings"]}
    assert report["parsed"] is True
    assert "查询返回全部列" in names
    assert "前导模糊匹配" in names
    assert "执行计划未解读" in names
    assert "顺序扫描" not in names
    refused = diagnose_for_dialect("SELECT 1", None, "oracle")
    assert refused["parsed"] is False
    assert refused["findings"][0]["name"] == "暂不支持的数据库"


def test_select_star_with_join_is_separate_from_plain_star():
    joined = diagnose("SELECT * FROM orders o JOIN customers c ON o.customer_id = c.id")
    joined_names = {item["name"] for item in joined["findings"]}
    assert "连接时返回全部列" in joined_names
    assert "查询返回全部列" not in joined_names
    hit = next(item for item in joined["findings"] if item["name"] == "连接时返回全部列")
    assert hit["severity"] == "medium"
    assert joined["performance_claim"] is None
    plain = diagnose("SELECT * FROM orders")
    plain_names = {item["name"] for item in plain["findings"]}
    assert "查询返回全部列" in plain_names
    assert "连接时返回全部列" not in plain_names
    listed = diagnose("SELECT o.id FROM orders o JOIN customers c ON o.customer_id = c.id")
    assert "连接时返回全部列" not in {item["name"] for item in listed["findings"]}
    counted = diagnose("SELECT COUNT(*) FROM orders o JOIN customers c ON o.customer_id = c.id")
    assert "连接时返回全部列" not in {item["name"] for item in counted["findings"]}
    qualified = diagnose("SELECT o.* FROM orders o JOIN customers c ON o.customer_id = c.id")
    assert "连接时返回全部列" in {item["name"] for item in qualified["findings"]}


def test_order_by_without_limit_is_reported():
    missing = diagnose("SELECT id FROM orders ORDER BY created_at DESC")
    hit = next(item for item in missing["findings"] if item["name"] == "排序没有 LIMIT")
    assert hit["severity"] == "info"
    assert "ORDER BY" in hit["evidence"]
    assert missing["performance_claim"] is None
    limited = diagnose("SELECT id FROM orders ORDER BY created_at LIMIT 10")
    assert "排序没有 LIMIT" not in {item["name"] for item in limited["findings"]}
    unordered = diagnose("SELECT id FROM orders")
    assert "排序没有 LIMIT" not in {item["name"] for item in unordered["findings"]}
    windowed = diagnose("SELECT id, row_number() OVER (ORDER BY created_at) AS n FROM orders")
    assert "排序没有 LIMIT" not in {item["name"] for item in windowed["findings"]}
    mysql = diagnose("SELECT id FROM orders ORDER BY created_at", dialect="mysql")
    assert "排序没有 LIMIT" in {item["name"] for item in mysql["findings"]}
    assert mysql["performance_claim"] is None


def test_delete_or_update_without_where_is_reported():
    deleted = diagnose("DELETE FROM orders")
    hit = next(item for item in deleted["findings"] if item["name"] == "DELETE 或 UPDATE 没有 WHERE")
    assert hit["severity"] == "high"
    assert "DELETE FROM orders" in hit["evidence"]
    assert deleted["findings"][0]["name"] == "非只读语句"
    assert deleted["index_candidates"] == []
    assert deleted["performance_claim"] is None
    updated = diagnose("UPDATE orders SET status = 'closed'", dialect="mysql")
    assert "DELETE 或 UPDATE 没有 WHERE" in {item["name"] for item in updated["findings"]}
    assert updated["performance_claim"] is None
    guarded = diagnose("DELETE FROM orders WHERE id = 1")
    assert "DELETE 或 UPDATE 没有 WHERE" not in {item["name"] for item in guarded["findings"]}
    inserted = diagnose("INSERT INTO orders (id) VALUES (1)")
    assert "DELETE 或 UPDATE 没有 WHERE" not in {item["name"] for item in inserted["findings"]}
    truncated = diagnose("TRUNCATE TABLE orders")
    assert "DELETE 或 UPDATE 没有 WHERE" not in {item["name"] for item in truncated["findings"]}
    selected = diagnose("SELECT id FROM orders")
    assert "DELETE 或 UPDATE 没有 WHERE" not in {item["name"] for item in selected["findings"]}


def test_not_in_subquery_null_trap_is_reported():
    trapped = diagnose("SELECT id FROM orders WHERE customer_id NOT IN (SELECT id FROM customers)")
    hit = next(item for item in trapped["findings"] if item["name"] == "NOT IN 子查询的 NULL 陷阱")
    assert hit["severity"] == "medium"
    assert "NOT" in hit["evidence"] and "IN" in hit["evidence"] and "SELECT" in hit["evidence"]
    assert trapped["performance_claim"] is None
    joined = diagnose(
        "SELECT o.id FROM orders o JOIN customers c ON o.customer_id = c.id "
        "AND o.status NOT IN (SELECT status FROM closed_status)"
    )
    assert "NOT IN 子查询的 NULL 陷阱" in {item["name"] for item in joined["findings"]}
    guarded = diagnose(
        "SELECT id FROM orders WHERE customer_id NOT IN (SELECT id FROM customers WHERE id IS NOT NULL)"
    )
    assert "NOT IN 子查询的 NULL 陷阱" in {item["name"] for item in guarded["findings"]}
    included = diagnose("SELECT id FROM orders WHERE customer_id IN (SELECT id FROM customers)")
    assert "NOT IN 子查询的 NULL 陷阱" not in {item["name"] for item in included["findings"]}
    constants = diagnose("SELECT id FROM orders WHERE customer_id NOT IN (1, 2)")
    assert "NOT IN 子查询的 NULL 陷阱" not in {item["name"] for item in constants["findings"]}
    null_list = diagnose("SELECT id FROM orders WHERE customer_id NOT IN (1, NULL)")
    assert "NOT IN 子查询的 NULL 陷阱" not in {item["name"] for item in null_list["findings"]}
    exists = diagnose("SELECT id FROM orders o WHERE NOT EXISTS (SELECT 1 FROM customers c WHERE c.id = o.customer_id)")
    assert "NOT IN 子查询的 NULL 陷阱" not in {item["name"] for item in exists["findings"]}
    all_cmp = diagnose("SELECT id FROM orders WHERE customer_id <> ALL (SELECT id FROM customers)")
    assert "NOT IN 子查询的 NULL 陷阱" not in {item["name"] for item in all_cmp["findings"]}
    deleted = diagnose("DELETE FROM orders")
    assert "NOT IN 子查询的 NULL 陷阱" not in {item["name"] for item in deleted["findings"]}
    updated = diagnose("UPDATE orders SET status = 'closed' WHERE customer_id NOT IN (SELECT id FROM customers)")
    names = [item["name"] for item in updated["findings"]]
    assert names[0] == "非只读语句"
    assert "NOT IN 子查询的 NULL 陷阱" in names
    assert "DELETE 或 UPDATE 没有 WHERE" not in names
    assert updated["performance_claim"] is None
    assert updated["index_candidates"] == []
    mysql = diagnose("SELECT id FROM orders WHERE customer_id NOT IN (SELECT id FROM customers)", dialect="mysql")
    assert "NOT IN 子查询的 NULL 陷阱" in {item["name"] for item in mysql["findings"]}
    assert mysql["performance_claim"] is None


def test_or_across_different_columns_is_reported():
    mixed = diagnose("SELECT id FROM orders WHERE status = 'open' OR customer_id = 1")
    assert "OR 连接不同列" in {item["name"] for item in mixed["findings"]}
    same = diagnose("SELECT id FROM orders WHERE status = 'open' OR status = 'hold'")
    assert "OR 连接不同列" not in {item["name"] for item in same["findings"]}


def test_having_without_group_by_is_reported():
    missing = diagnose("SELECT id FROM orders HAVING count(*) > 1")
    hit = next(item for item in missing["findings"] if item["name"] == "HAVING 没有 GROUP BY")
    assert hit["severity"] == "info"
    assert "HAVING" in hit["evidence"]
    assert missing["performance_claim"] is None
    grouped = diagnose("SELECT id FROM orders GROUP BY id HAVING count(*) > 1")
    assert "HAVING 没有 GROUP BY" not in {item["name"] for item in grouped["findings"]}
    no_having = diagnose("SELECT status, count(*) FROM orders GROUP BY status")
    assert "HAVING 没有 GROUP BY" not in {item["name"] for item in no_having["findings"]}
    nested = diagnose("SELECT id FROM orders WHERE id IN (SELECT id FROM t HAVING count(*) > 1)")
    assert "HAVING 没有 GROUP BY" in {item["name"] for item in nested["findings"]}
    nested_grouped = diagnose(
        "SELECT id FROM orders WHERE id IN (SELECT id FROM t GROUP BY id HAVING count(*) > 1)"
    )
    assert "HAVING 没有 GROUP BY" not in {item["name"] for item in nested_grouped["findings"]}
    updated = diagnose("UPDATE orders SET status = 'closed' WHERE id IN (SELECT id FROM t HAVING count(*) > 1)")
    names = [item["name"] for item in updated["findings"]]
    assert names[0] == "非只读语句"
    assert "HAVING 没有 GROUP BY" in names
    assert updated["performance_claim"] is None
    assert updated["index_candidates"] == []
    mysql = diagnose("SELECT id FROM orders HAVING count(*) > 1", dialect="mysql")
    assert "HAVING 没有 GROUP BY" in {item["name"] for item in mysql["findings"]}
    assert mysql["performance_claim"] is None


def test_insert_without_column_list_is_reported():
    missing = diagnose("INSERT INTO orders VALUES (1, 'open')")
    hit = next(item for item in missing["findings"] if item["name"] == "INSERT 没有列清单")
    assert hit["severity"] == "medium"
    assert "INSERT INTO orders" in hit["evidence"]
    assert missing["findings"][0]["name"] == "非只读语句"
    assert missing["index_candidates"] == []
    assert missing["performance_claim"] is None
    selected = diagnose("INSERT INTO orders SELECT id, status FROM staging")
    assert "INSERT 没有列清单" in {item["name"] for item in selected["findings"]}
    named = diagnose("INSERT INTO orders (id, status) VALUES (1, 'open')")
    assert "INSERT 没有列清单" not in {item["name"] for item in named["findings"]}
    named_select = diagnose("INSERT INTO orders (id, status) SELECT id, status FROM staging")
    assert "INSERT 没有列清单" not in {item["name"] for item in named_select["findings"]}
    by_name = diagnose("INSERT INTO orders BY NAME SELECT 1 AS id")
    assert "INSERT 没有列清单" not in {item["name"] for item in by_name["findings"]}
    defaults = diagnose("INSERT INTO orders DEFAULT VALUES")
    assert "INSERT 没有列清单" not in {item["name"] for item in defaults["findings"]}
    queried = diagnose("SELECT id FROM orders")
    assert "INSERT 没有列清单" not in {item["name"] for item in queried["findings"]}
    mysql = diagnose("INSERT INTO orders VALUES (1, 'open')", dialect="mysql")
    assert "INSERT 没有列清单" in {item["name"] for item in mysql["findings"]}
    assert mysql["performance_claim"] is None
    assert mysql["index_candidates"] == []


def test_union_without_all_is_reported():
    plain = diagnose("SELECT id FROM orders UNION SELECT id FROM customers")
    hit = next(item for item in plain["findings"] if item["name"] == "UNION 没有 ALL")
    assert hit["severity"] == "info"
    assert hit["evidence"] == "UNION"
    assert plain["performance_claim"] is None
    distinct = diagnose("SELECT id FROM orders UNION DISTINCT SELECT id FROM customers")
    assert "UNION 没有 ALL" in {item["name"] for item in distinct["findings"]}
    combined = diagnose("SELECT id FROM orders UNION ALL SELECT id FROM archive UNION SELECT id FROM customers")
    assert "UNION 没有 ALL" in {item["name"] for item in combined["findings"]}
    kept = diagnose("SELECT id FROM orders UNION ALL SELECT id FROM customers")
    assert "UNION 没有 ALL" not in {item["name"] for item in kept["findings"]}
    nested = diagnose("SELECT id FROM (SELECT id FROM orders UNION SELECT id FROM customers) s")
    assert "UNION 没有 ALL" in {item["name"] for item in nested["findings"]}
    inner_all = diagnose("SELECT id FROM (SELECT id FROM orders UNION ALL SELECT id FROM customers) s")
    assert "UNION 没有 ALL" not in {item["name"] for item in inner_all["findings"]}
    literal = diagnose("SELECT 'UNION' AS label FROM orders")
    assert "UNION 没有 ALL" not in {item["name"] for item in literal["findings"]}
    commented = diagnose("SELECT id FROM orders -- UNION SELECT id FROM customers\n")
    assert "UNION 没有 ALL" not in {item["name"] for item in commented["findings"]}
    excepted = diagnose("SELECT id FROM orders EXCEPT SELECT id FROM customers")
    assert "UNION 没有 ALL" not in {item["name"] for item in excepted["findings"]}
    intersected = diagnose("SELECT id FROM orders INTERSECT ALL SELECT id FROM customers")
    assert "UNION 没有 ALL" not in {item["name"] for item in intersected["findings"]}
    inserted = diagnose("INSERT INTO orders SELECT id FROM staging UNION SELECT id FROM archive")
    assert "UNION 没有 ALL" in {item["name"] for item in inserted["findings"]}
    assert inserted["performance_claim"] is None
    assert inserted["index_candidates"] == []
    mysql = diagnose("SELECT id FROM orders UNION SELECT id FROM customers", dialect="mysql")
    assert "UNION 没有 ALL" in {item["name"] for item in mysql["findings"]}
    assert mysql["performance_claim"] is None


def test_distinct_without_join_is_reported():
    plain = diagnose("SELECT DISTINCT id FROM orders")
    hit = next(item for item in plain["findings"] if item["name"] == "DISTINCT 没有 JOIN")
    assert hit["severity"] == "info"
    assert hit["evidence"] == "DISTINCT"
    assert plain["performance_claim"] is None
    grouped = diagnose("SELECT DISTINCT status FROM orders GROUP BY status")
    assert "DISTINCT 没有 JOIN" in {item["name"] for item in grouped["findings"]}
    joined = diagnose("SELECT DISTINCT o.id FROM orders o JOIN customers c ON o.customer_id = c.id")
    assert "DISTINCT 没有 JOIN" not in {item["name"] for item in joined["findings"]}
    comma = diagnose("SELECT DISTINCT id FROM orders, customers")
    assert "DISTINCT 没有 JOIN" not in {item["name"] for item in comma["findings"]}
    on_expr = diagnose("SELECT DISTINCT ON (id) id, status FROM orders")
    assert "DISTINCT 没有 JOIN" not in {item["name"] for item in on_expr["findings"]}
    counted = diagnose("SELECT count(DISTINCT customer_id) FROM orders")
    assert "DISTINCT 没有 JOIN" not in {item["name"] for item in counted["findings"]}
    nested = diagnose("SELECT id FROM (SELECT DISTINCT status FROM orders) s")
    assert "DISTINCT 没有 JOIN" in {item["name"] for item in nested["findings"]}
    literal = diagnose("SELECT 'DISTINCT' AS label FROM orders")
    assert "DISTINCT 没有 JOIN" not in {item["name"] for item in literal["findings"]}
    commented = diagnose("SELECT id FROM orders -- DISTINCT\n")
    assert "DISTINCT 没有 JOIN" not in {item["name"] for item in commented["findings"]}
    inserted = diagnose("INSERT INTO orders SELECT DISTINCT id FROM staging")
    assert "INSERT 没有列清单" in {item["name"] for item in inserted["findings"]}
    assert "DISTINCT 没有 JOIN" in {item["name"] for item in inserted["findings"]}
    assert inserted["performance_claim"] is None
    assert inserted["index_candidates"] == []
    mysql = diagnose("SELECT DISTINCT id FROM orders", dialect="mysql")
    assert "DISTINCT 没有 JOIN" in {item["name"] for item in mysql["findings"]}
    assert mysql["performance_claim"] is None


def test_nested_select_star_is_reported():
    nested = diagnose("SELECT id FROM (SELECT * FROM orders) s")
    hit = next(item for item in nested["findings"] if item["name"] == "子查询返回全部列")
    assert hit["severity"] == "info"
    assert hit["evidence"] == "SELECT *"
    assert "查询返回全部列" not in {item["name"] for item in nested["findings"]}
    assert nested["performance_claim"] is None
    both = diagnose("SELECT * FROM (SELECT * FROM orders) s")
    names = {item["name"] for item in both["findings"]}
    assert "子查询返回全部列" in names
    assert "查询返回全部列" in names
    plain = diagnose("SELECT * FROM orders")
    assert "子查询返回全部列" not in {item["name"] for item in plain["findings"]}
    assert "查询返回全部列" in {item["name"] for item in plain["findings"]}
    exists = diagnose("SELECT id FROM orders WHERE EXISTS (SELECT * FROM customers c WHERE c.id = orders.customer_id)")
    assert "子查询返回全部列" not in {item["name"] for item in exists["findings"]}
    included = diagnose("SELECT id FROM orders WHERE customer_id IN (SELECT * FROM customers)")
    assert "子查询返回全部列" not in {item["name"] for item in included["findings"]}
    cte = diagnose("WITH s AS (SELECT * FROM orders) SELECT id FROM s")
    assert "子查询返回全部列" in {item["name"] for item in cte["findings"]}
    assert "查询返回全部列" not in {item["name"] for item in cte["findings"]}
    joined = diagnose("SELECT id FROM (SELECT * FROM orders) o JOIN customers c ON o.customer_id = c.id")
    joined_names = {item["name"] for item in joined["findings"]}
    assert "子查询返回全部列" in joined_names
    assert "连接时返回全部列" not in joined_names
    counted = diagnose("SELECT COUNT(*) FROM orders")
    assert "子查询返回全部列" not in {item["name"] for item in counted["findings"]}
    assert "查询返回全部列" not in {item["name"] for item in counted["findings"]}
    literal = diagnose("SELECT 'SELECT *' AS label FROM orders")
    assert "子查询返回全部列" not in {item["name"] for item in literal["findings"]}
    inserted = diagnose("INSERT INTO kept SELECT id FROM (SELECT * FROM orders) s")
    assert "子查询返回全部列" in {item["name"] for item in inserted["findings"]}
    assert inserted["performance_claim"] is None
    assert inserted["index_candidates"] == []
    mysql = diagnose("SELECT id FROM (SELECT * FROM orders) s", dialect="mysql")
    assert "子查询返回全部列" in {item["name"] for item in mysql["findings"]}
    assert mysql["performance_claim"] is None


def test_update_set_subquery_is_reported():
    updated = diagnose(
        "UPDATE orders SET status = (SELECT name FROM customers WHERE customers.id = orders.customer_id)"
    )
    hit = next(item for item in updated["findings"] if item["name"] == "UPDATE 的 SET 使用了子查询")
    assert hit["severity"] == "medium"
    assert "SELECT" in hit["evidence"]
    assert "DELETE 或 UPDATE 没有 WHERE" in {item["name"] for item in updated["findings"]}
    assert updated["performance_claim"] is None
    assert updated["index_candidates"] == []
    guarded = diagnose(
        "UPDATE orders SET status = (SELECT name FROM customers WHERE id = 1) WHERE orders.id = 2"
    )
    assert "UPDATE 的 SET 使用了子查询" in {item["name"] for item in guarded["findings"]}
    assert "DELETE 或 UPDATE 没有 WHERE" not in {item["name"] for item in guarded["findings"]}
    literal = diagnose("UPDATE orders SET status = 'closed' WHERE id = 1")
    assert "UPDATE 的 SET 使用了子查询" not in {item["name"] for item in literal["findings"]}
    selected = diagnose("SELECT id FROM orders WHERE customer_id = (SELECT id FROM customers WHERE name = 'a')")
    assert "UPDATE 的 SET 使用了子查询" not in {item["name"] for item in selected["findings"]}
    deleted = diagnose("DELETE FROM orders WHERE id IN (SELECT id FROM archive)")
    assert "UPDATE 的 SET 使用了子查询" not in {item["name"] for item in deleted["findings"]}
    mysql = diagnose(
        "UPDATE orders SET status = (SELECT name FROM customers WHERE id = 1)",
        dialect="mysql",
    )
    assert "UPDATE 的 SET 使用了子查询" in {item["name"] for item in mysql["findings"]}
    assert mysql["performance_claim"] is None
    assert mysql["index_candidates"] == []


def test_between_on_expression_is_reported():
    casted = diagnose("SELECT id FROM orders WHERE created_at::date BETWEEN '2020-01-01' AND '2020-02-01'")
    hit = next(item for item in casted["findings"] if item["name"] == "BETWEEN 套在表达式上")
    assert hit["severity"] == "medium"
    assert "BETWEEN" in hit["evidence"]
    assert "created_at" in hit["evidence"]
    assert casted["performance_claim"] is None
    shifted = diagnose("SELECT id FROM orders WHERE id + 1 BETWEEN 1 AND 10")
    assert "BETWEEN 套在表达式上" in {item["name"] for item in shifted["findings"]}
    truncated = diagnose("SELECT id FROM orders WHERE date_trunc('day', created_at) BETWEEN '2020-01-01' AND '2020-01-02'")
    assert "BETWEEN 套在表达式上" in {item["name"] for item in truncated["findings"]}
    plain = diagnose("SELECT id FROM orders WHERE created_at BETWEEN '2020-01-01' AND '2020-02-01'")
    assert "BETWEEN 套在表达式上" not in {item["name"] for item in plain["findings"]}
    wrapped = diagnose("SELECT id FROM orders WHERE lower(status) BETWEEN 'a' AND 'z'")
    wrapped_names = {item["name"] for item in wrapped["findings"]}
    assert "BETWEEN 套在表达式上" not in wrapped_names
    assert "条件里的列套了函数" in wrapped_names
    projected = diagnose("SELECT (id + 1) BETWEEN 1 AND 10 FROM orders")
    assert "BETWEEN 套在表达式上" not in {item["name"] for item in projected["findings"]}
    joined = diagnose("SELECT id FROM orders JOIN customers ON orders.id + 0 BETWEEN customers.lo AND customers.hi")
    assert "BETWEEN 套在表达式上" in {item["name"] for item in joined["findings"]}
    mysql = diagnose("SELECT id FROM orders WHERE id + 1 BETWEEN 1 AND 10", dialect="mysql")
    assert "BETWEEN 套在表达式上" in {item["name"] for item in mysql["findings"]}
    assert mysql["performance_claim"] is None


def test_ranking_window_without_order_by_is_a_hint():
    missing = diagnose("SELECT row_number() OVER () FROM orders")
    hit = next(item for item in missing["findings"] if item["name"] == "窗口函数没有 ORDER BY")
    assert hit["severity"] == "info"
    assert "ROW_NUMBER" in hit["evidence"]
    assert missing["performance_claim"] is None

    ordered = diagnose("SELECT row_number() OVER (ORDER BY id) FROM orders")
    assert "窗口函数没有 ORDER BY" not in {item["name"] for item in ordered["findings"]}

    partitioned = diagnose("SELECT rank() OVER (PARTITION BY dept) FROM orders")
    assert "窗口函数没有 ORDER BY" in {item["name"] for item in partitioned["findings"]}

    aggregate = diagnose("SELECT sum(amount) OVER (PARTITION BY dept) FROM orders")
    assert "窗口函数没有 ORDER BY" not in {item["name"] for item in aggregate["findings"]}

    lagged = diagnose("SELECT lag(amount) OVER (PARTITION BY dept ORDER BY id) FROM orders")
    assert "窗口函数没有 ORDER BY" not in {item["name"] for item in lagged["findings"]}

    mysql = diagnose("SELECT dense_rank() OVER () FROM orders", dialect="mysql")
    assert "窗口函数没有 ORDER BY" in {item["name"] for item in mysql["findings"]}


def test_truncate_is_reported_separately_from_unqualified_delete():
    truncated = diagnose("TRUNCATE orders")
    hit = next(item for item in truncated["findings"] if item["name"] == "TRUNCATE 会清空表")
    assert hit["severity"] == "high"
    assert "TRUNCATE" in hit["evidence"]
    names = {item["name"] for item in truncated["findings"]}
    assert "非只读语句" in names
    assert "DELETE 或 UPDATE 没有 WHERE" not in names
    assert truncated["performance_claim"] is None
    assert truncated["index_candidates"] == []
    restart = diagnose("TRUNCATE TABLE orders RESTART IDENTITY")
    assert "TRUNCATE 会清空表" in {item["name"] for item in restart["findings"]}
    deleted = diagnose("DELETE FROM orders")
    assert "TRUNCATE 会清空表" not in {item["name"] for item in deleted["findings"]}
    assert "DELETE 或 UPDATE 没有 WHERE" in {item["name"] for item in deleted["findings"]}
    guarded = diagnose("DELETE FROM orders WHERE id = 1")
    assert "TRUNCATE 会清空表" not in {item["name"] for item in guarded["findings"]}
    selected = diagnose("SELECT id FROM orders")
    assert "TRUNCATE 会清空表" not in {item["name"] for item in selected["findings"]}
    mysql = diagnose("TRUNCATE orders", dialect="mysql")
    assert "TRUNCATE 会清空表" in {item["name"] for item in mysql["findings"]}
    assert mysql["performance_claim"] is None
    assert mysql["index_candidates"] == []


def test_distinct_with_group_by_is_a_hint():
    both = diagnose("SELECT DISTINCT dept FROM orders GROUP BY dept")
    hit = next(item for item in both["findings"] if item["name"] == "DISTINCT 和 GROUP BY 同时出现")
    assert hit["severity"] == "info"
    assert hit["evidence"] == "DISTINCT"
    assert "DISTINCT 没有 JOIN" in {item["name"] for item in both["findings"]}
    assert both["performance_claim"] is None
    joined = diagnose("SELECT DISTINCT orders.dept FROM orders JOIN customers ON orders.id = customers.id GROUP BY orders.dept")
    joined_names = {item["name"] for item in joined["findings"]}
    assert "DISTINCT 和 GROUP BY 同时出现" in joined_names
    assert "DISTINCT 没有 JOIN" not in joined_names
    distinct_on = diagnose("SELECT DISTINCT ON (dept) dept FROM orders GROUP BY dept")
    assert "DISTINCT 和 GROUP BY 同时出现" not in {item["name"] for item in distinct_on["findings"]}
    only_distinct = diagnose("SELECT DISTINCT dept FROM orders")
    only_names = {item["name"] for item in only_distinct["findings"]}
    assert "DISTINCT 和 GROUP BY 同时出现" not in only_names
    assert "DISTINCT 没有 JOIN" in only_names
    grouped = diagnose("SELECT dept FROM orders GROUP BY dept")
    assert "DISTINCT 和 GROUP BY 同时出现" not in {item["name"] for item in grouped["findings"]}
    mysql = diagnose("SELECT DISTINCT dept FROM orders GROUP BY dept", dialect="mysql")
    assert "DISTINCT 和 GROUP BY 同时出现" in {item["name"] for item in mysql["findings"]}
    assert mysql["performance_claim"] is None


def test_vacuum_or_analyze_is_a_hint():
    vacuumed = diagnose("VACUUM orders")
    hit = next(item for item in vacuumed["findings"] if item["name"] == "VACUUM 或 ANALYZE 会改统计信息")
    assert hit["severity"] == "info"
    assert hit["evidence"] == "VACUUM"
    assert "非只读语句" in {item["name"] for item in vacuumed["findings"]}
    assert vacuumed["performance_claim"] is None
    assert vacuumed["index_candidates"] == []
    full = diagnose("VACUUM FULL orders")
    assert next(item for item in full["findings"] if item["name"] == "VACUUM 或 ANALYZE 会改统计信息")["evidence"] == "VACUUM"
    analyzed = diagnose("ANALYZE orders")
    assert next(item for item in analyzed["findings"] if item["name"] == "VACUUM 或 ANALYZE 会改统计信息")["evidence"] == "ANALYZE"
    verbose = diagnose("ANALYZE VERBOSE orders")
    assert "VACUUM 或 ANALYZE 会改统计信息" in {item["name"] for item in verbose["findings"]}
    explained = diagnose("EXPLAIN ANALYZE SELECT id FROM orders")
    assert "VACUUM 或 ANALYZE 会改统计信息" not in {item["name"] for item in explained["findings"]}
    selected = diagnose("SELECT id FROM orders")
    assert "VACUUM 或 ANALYZE 会改统计信息" not in {item["name"] for item in selected["findings"]}
    deleted = diagnose("DELETE FROM orders WHERE id = 1")
    assert "VACUUM 或 ANALYZE 会改统计信息" not in {item["name"] for item in deleted["findings"]}
    mysql = diagnose("ANALYZE orders", dialect="mysql")
    assert "VACUUM 或 ANALYZE 会改统计信息" in {item["name"] for item in mysql["findings"]}
    assert mysql["performance_claim"] is None


def test_for_update_is_a_hint():
    locked = diagnose("SELECT id FROM orders WHERE id = 1 FOR UPDATE")
    hit = next(item for item in locked["findings"] if item["name"] == "SELECT 使用了行锁")
    assert hit["severity"] == "info"
    assert hit["evidence"] == "FOR UPDATE"
    assert "非只读语句" not in {item["name"] for item in locked["findings"]}
    assert locked["performance_claim"] is None
    nokey = diagnose("SELECT id FROM orders FOR NO KEY UPDATE")
    nokey_hit = next(item for item in nokey["findings"] if item["name"] == "SELECT 使用了行锁")
    assert nokey_hit["evidence"] == "FOR NO KEY UPDATE"
    shared = diagnose("SELECT id FROM orders FOR SHARE")
    assert "SELECT 使用了行锁" not in {item["name"] for item in shared["findings"]}
    key_share = diagnose("SELECT id FROM orders FOR KEY SHARE")
    assert "SELECT 使用了行锁" not in {item["name"] for item in key_share["findings"]}
    plain = diagnose("SELECT id FROM orders")
    assert "SELECT 使用了行锁" not in {item["name"] for item in plain["findings"]}
    updated = diagnose("UPDATE orders SET name = 'a' WHERE id = 1")
    assert "SELECT 使用了行锁" not in {item["name"] for item in updated["findings"]}
    nested = diagnose("WITH s AS (SELECT id FROM orders FOR UPDATE) SELECT id FROM s")
    assert "SELECT 使用了行锁" in {item["name"] for item in nested["findings"]}
    mysql = diagnose("SELECT id FROM orders FOR UPDATE", dialect="mysql")
    assert "SELECT 使用了行锁" in {item["name"] for item in mysql["findings"]}
    assert mysql["performance_claim"] is None


def test_offset_without_limit_is_a_hint():
    missing = diagnose("SELECT id FROM orders OFFSET 10")
    hit = next(item for item in missing["findings"] if item["name"] == "OFFSET 没有 LIMIT")
    assert hit["severity"] == "info"
    assert hit["evidence"] == "OFFSET 10"
    assert "深分页" not in {item["name"] for item in missing["findings"]}
    assert missing["performance_claim"] is None
    limited = diagnose("SELECT id FROM orders OFFSET 10 LIMIT 5")
    assert "OFFSET 没有 LIMIT" not in {item["name"] for item in limited["findings"]}
    deep = diagnose("SELECT id FROM orders OFFSET 2000 LIMIT 5")
    deep_names = {item["name"] for item in deep["findings"]}
    assert "OFFSET 没有 LIMIT" not in deep_names
    assert "深分页" in deep_names
    nested = diagnose("SELECT id FROM (SELECT id FROM orders OFFSET 5) s")
    assert "OFFSET 没有 LIMIT" not in {item["name"] for item in nested["findings"]}
    plain = diagnose("SELECT id FROM orders")
    assert "OFFSET 没有 LIMIT" not in {item["name"] for item in plain["findings"]}
    ordered = diagnose("SELECT id FROM orders ORDER BY id OFFSET 10")
    ordered_names = {item["name"] for item in ordered["findings"]}
    assert "OFFSET 没有 LIMIT" in ordered_names
    assert "排序没有 LIMIT" in ordered_names
    mysql = diagnose("SELECT id FROM orders OFFSET 10", dialect="mysql")
    assert "OFFSET 没有 LIMIT" in {item["name"] for item in mysql["findings"]}
    assert mysql["performance_claim"] is None


def test_merge_is_reported_separately_from_update():
    merged = diagnose(
        "MERGE INTO orders USING customers ON orders.id = customers.id "
        "WHEN MATCHED THEN UPDATE SET name = customers.name"
    )
    hit = next(item for item in merged["findings"] if item["name"] == "MERGE 会按匹配改表")
    assert hit["severity"] == "medium"
    assert hit["evidence"] == "MERGE"
    names = {item["name"] for item in merged["findings"]}
    assert "非只读语句" in names
    assert "DELETE 或 UPDATE 没有 WHERE" not in names
    assert merged["performance_claim"] is None
    assert merged["index_candidates"] == []
    updated = diagnose("UPDATE orders SET name = 'a' WHERE id = 1")
    assert "MERGE 会按匹配改表" not in {item["name"] for item in updated["findings"]}
    deleted = diagnose("DELETE FROM orders WHERE id = 1")
    assert "MERGE 会按匹配改表" not in {item["name"] for item in deleted["findings"]}
    inserted = diagnose("INSERT INTO orders (id) VALUES (1)")
    assert "MERGE 会按匹配改表" not in {item["name"] for item in inserted["findings"]}
    selected = diagnose("SELECT id FROM orders")
    assert "MERGE 会按匹配改表" not in {item["name"] for item in selected["findings"]}
    mysql = diagnose(
        "MERGE INTO orders USING customers ON orders.id = customers.id "
        "WHEN MATCHED THEN UPDATE SET name = customers.name",
        dialect="mysql",
    )
    assert "MERGE 会按匹配改表" in {item["name"] for item in mysql["findings"]}
    assert mysql["performance_claim"] is None
    assert mysql["index_candidates"] == []


def test_explicit_cross_join_without_where_is_reported():
    missing = diagnose("SELECT id FROM orders CROSS JOIN customers")
    hit = next(item for item in missing["findings"] if item["name"] == "CROSS JOIN 没有 WHERE")
    assert hit["severity"] == "info"
    assert hit["evidence"] == "CROSS JOIN"
    assert "连接没有条件" in {item["name"] for item in missing["findings"]}
    assert missing["performance_claim"] is None
    filtered = diagnose("SELECT id FROM orders CROSS JOIN customers WHERE orders.id = customers.id")
    assert "CROSS JOIN 没有 WHERE" not in {item["name"] for item in filtered["findings"]}
    plain = diagnose("SELECT id FROM orders JOIN customers")
    assert "CROSS JOIN 没有 WHERE" not in {item["name"] for item in plain["findings"]}
    assert "连接没有条件" in {item["name"] for item in plain["findings"]}
    comma = diagnose("SELECT id FROM orders, customers")
    assert "CROSS JOIN 没有 WHERE" not in {item["name"] for item in comma["findings"]}
    nested = diagnose("SELECT id FROM (SELECT id FROM orders CROSS JOIN customers) s WHERE s.id = 1")
    assert "CROSS JOIN 没有 WHERE" in {item["name"] for item in nested["findings"]}
    inner_filtered = diagnose("SELECT id FROM (SELECT id FROM orders CROSS JOIN customers WHERE orders.id = 1) s")
    assert "CROSS JOIN 没有 WHERE" not in {item["name"] for item in inner_filtered["findings"]}
    literal = diagnose("SELECT 'CROSS JOIN' AS label FROM orders")
    assert "CROSS JOIN 没有 WHERE" not in {item["name"] for item in literal["findings"]}
    commented = diagnose("SELECT id FROM orders -- CROSS JOIN customers\n")
    assert "CROSS JOIN 没有 WHERE" not in {item["name"] for item in commented["findings"]}
    mysql = diagnose("SELECT id FROM orders CROSS JOIN customers", dialect="mysql")
    assert "CROSS JOIN 没有 WHERE" in {item["name"] for item in mysql["findings"]}
    assert mysql["performance_claim"] is None
