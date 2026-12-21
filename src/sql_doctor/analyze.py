"""SQL 结构、执行计划文本和候选优化。建议都是候选，不表示已经变快。"""

from __future__ import annotations

import json
import re

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError

NODE_RE = re.compile(
    r"^(?P<kind>.+?)(?:\s+on\s+(?P<relation>\S+))?\s+"
    r"\(cost=(?P<cost_start>[\d.]+)\.\.(?P<cost_end>[\d.]+)\s+rows=(?P<rows>\d+)\s+width=(?P<width>\d+)\)"
    r"(?:\s+\(actual time=(?P<actual_start>[\d.]+)\.\.(?P<actual_end>[\d.]+)\s+"
    r"rows=(?P<actual_rows>\d+)\s+loops=(?P<loops>\d+)\))?"
)


def finding(name, severity, evidence, reason, impact, direction, risk, verification) -> dict:
    return {
        "name": name,
        "severity": severity,
        "evidence": evidence,
        "reason": reason,
        "impact": impact,
        "direction": direction,
        "risk": risk,
        "verification": verification,
    }


def format_sql(sql: str, dialect: str = "postgres") -> str:
    return sqlglot.parse_one(sql, read=dialect).sql(dialect=dialect, pretty=True)


def _structure(parsed) -> dict:
    likes = []
    for item in parsed.find_all(exp.Like, exp.ILike):
        value = item.expression.this if isinstance(item.expression, exp.Literal) else item.expression.sql()
        likes.append({"expression": item.sql(), "pattern": str(value)})
    offset = parsed.args.get("offset")
    limit = parsed.args.get("limit")
    offset_rows = None
    if offset and isinstance(offset.expression, exp.Literal):
        try:
            offset_rows = int(offset.expression.this)
        except ValueError:
            # Parsed SQL can contain a literal that is not an integer count.
            pass
    return {
        "statement": type(parsed).__name__,
        "tables": sorted({table.name for table in parsed.find_all(exp.Table)}),
        "joins": [join.sql() for join in parsed.find_all(exp.Join)],
        "ctes": [cte.alias for cte in parsed.find_all(exp.CTE)],
        "group_by": parsed.args.get("group").sql() if parsed.args.get("group") else None,
        "order_by": parsed.args.get("order").sql() if parsed.args.get("order") else None,
        "limit": limit.sql() if limit else None,
        "offset": offset_rows,
        "likes": likes,
        "select_star": any(_projection_has_star(query) for query in parsed.find_all(exp.Select)),
    }


def _projection_has_star(parsed) -> bool:
    """只看 SELECT 列表里的 *。COUNT(*) 里的星号不算。"""
    if not isinstance(parsed, exp.Select):
        return False
    for expression in parsed.expressions or []:
        if isinstance(expression, exp.Star):
            return True
        if isinstance(expression, exp.Column) and isinstance(expression.this, exp.Star):
            return True
    return False


def _sql_findings(parsed, structure: dict, sql: str = "", dialect: str = "postgres") -> list[dict]:
    found = []
    if not isinstance(parsed, exp.Select):
        found.append(
            finding(
                "非只读语句",
                "high",
                type(parsed).__name__,
                "MVP 只分析语句，不执行它。写入语句默认被拒绝。",
                "如果误执行，会改动数据或结构。",
                "先改成只读的 EXPLAIN，或在独立环境由人确认后再执行。",
                "工具不会自动执行这条语句。",
                "确认连接账号没有写入权限。",
            )
        )
        if isinstance(parsed, (exp.Delete, exp.Update)) and parsed.args.get("where") is None:
            found.append(
                finding(
                    "DELETE 或 UPDATE 没有 WHERE",
                    "high",
                    parsed.sql(),
                    "DELETE 或 UPDATE 没有 WHERE，一旦执行会改整张表的行。",
                    "误执行会删掉或改掉全部行。",
                    "补上限定行的 WHERE，或在独立环境由人确认后再执行。",
                    "工具不会执行这条语句。漏掉条件会改动整表。",
                    "确认语句带有 WHERE，并且连接账号没有写入权限。不写提升比例。",
                )
            )
        found.extend(_not_in_subquery_findings(parsed))
        found.extend(_having_without_group_findings(parsed))
        found.extend(_insert_without_columns_findings(parsed))
        found.extend(_cross_join_without_where_findings(sql))
        found.extend(_union_without_all_findings(parsed))
        found.extend(_distinct_without_join_findings(parsed))
        found.extend(_distinct_with_group_findings(parsed))
        found.extend(_nested_star_findings(parsed))
        found.extend(_update_set_subquery_findings(parsed))
        found.extend(_between_nonsargable_findings(parsed))
        found.extend(_truncate_findings(parsed))
        found.extend(_window_missing_order_findings(parsed, dialect))
        found.extend(_merge_findings(parsed))
        found.extend(_offset_without_limit_findings(parsed))
        found.extend(_for_update_findings(parsed))
        found.extend(_vacuum_analyze_findings(parsed))
        return found
    if _projection_has_star(parsed) and structure["joins"]:
        found.append(
            finding(
                "连接时返回全部列",
                "medium",
                "SELECT * JOIN",
                "SELECT * 和 JOIN 一起出现时，结果会带上多张表的列，同名列也分不清来自哪张表。",
                "列数和行宽会随连接变大，调用方更容易读到不需要的字段。",
                "列出这次查询真正使用的列，并写上表别名。",
                "漏列或写错表会改变结果，不能直接替换生产 SQL。",
                "对照调用方字段后比较结果集，再用 EXPLAIN 看行宽。不写提升比例。",
            )
        )
    elif _projection_has_star(parsed):
        found.append(
            finding(
                "查询返回全部列",
                "info",
                "SELECT *",
                "调用方如果只需要少数列，会多读数据。是否多余取决于业务。",
                "列很多或含大字段时，I/O 会升高。",
                "候选改写是列出实际使用的列。",
                "漏列会改变结果，不能直接替换生产 SQL。",
                "对照调用方使用的字段后，再用 EXPLAIN 比较。",
            )
        )
    if structure["order_by"] and not structure["limit"]:
        found.append(
            finding(
                "排序没有 LIMIT",
                "info",
                structure["order_by"],
                "ORDER BY 没有 LIMIT 时，数据库会为全部结果排序。结果集很小或调用方需要完整顺序时，这可以是有意写的。",
                "行数变大后，排序可能占用更多内存和临时空间。",
                "如果调用方只需要前几行，补上 LIMIT，或确认业务确实要完整结果。",
                "漏掉的行会改变结果，不能直接替换生产 SQL。",
                "对照调用方需要的行数，再用 EXPLAIN 看排序节点。不写提升比例。",
            )
        )
    for item in structure["likes"]:
        if str(item["pattern"]).startswith("%"):
            found.append(
                finding(
                    "前导模糊匹配",
                    "medium",
                    item["expression"],
                    "以 % 开头的 LIKE 通常用不上普通 B-Tree 索引。",
                    "表变大后，这个条件可能变成大范围扫描。",
                    "候选方案是改写匹配方式，或评估专门的文本索引。",
                    "改写可能改变匹配结果。",
                    "用同一批参数比较原 SQL 和候选 SQL 的结果集。",
                )
            )
    if structure["offset"] and structure["offset"] > 1000:
        found.append(
            finding(
                "深分页",
                "medium",
                f"OFFSET {structure['offset']}",
                "大 OFFSET 仍要扫描并丢弃前面的行。",
                "页码越往后越慢。",
                "候选方案是用上一页的排序键做范围查询。",
                "结果顺序和缺页行为可能变化。",
                "在相近数据量上比较两版 EXPLAIN ANALYZE，并核对结果集。",
            )
        )
    for join in parsed.find_all(exp.Join):
        # NATURAL joins match identically named columns without an explicit ON/USING.
        if not join.args.get("on") and not join.args.get("using") and join.method != "NATURAL":
            found.append(
                finding(
                    "连接没有条件",
                    "info",
                    join.sql(),
                    "这个连接没有 ON 或 USING。它会按交叉连接解释，有时是有意写的。",
                    "两边行数都大时，结果集会迅速变大。",
                    "如果本意是等值连接，补上连接条件后再比较结果。",
                    "补错条件会改变结果集。",
                    "核对连接键，并用同一批数据比较行数。不写提升比例。",
                )
            )
    scopes = []
    where = parsed.args.get("where")
    if where is not None:
        for node in where.find_all(exp.Or):
            names = []
            for column in node.find_all(exp.Column):
                if column.name not in names:
                    names.append(column.name)
            if len(names) >= 2:
                found.append(
                    finding(
                        "OR 连接不同列",
                        "info",
                        " OR ".join(names[:4]),
                        "不同列用 OR 连接时，数据库常常不能把它们合成一次普通索引查找。",
                        "表变大后，这个条件可能放大扫描范围。",
                        "如果业务允许，拆成多次查询再合并，并核对是否必须同时成立。",
                        "拆开可能改变空值和重复行。",
                        "用同一批数据比较原语句和改写后的结果集，再用 EXPLAIN 看访问方式。不写提升比例。",
                    )
                )
                break
        scopes.append(where)
    for join in parsed.find_all(exp.Join):
        on_clause = join.args.get("on")
        if on_clause is not None:
            scopes.append(on_clause)
    for scope in scopes:
        for func in scope.find_all(exp.Lower, exp.Upper):
            if isinstance(func.this, exp.Column):
                found.append(
                    finding(
                        "条件里的列套了函数",
                        "medium",
                        func.sql(),
                        "普通 B-Tree 索引通常不能直接服务被函数包住的列。",
                        "过滤选择性高时，可能退化为扫描更多行。",
                        "候选方案是表达式索引，或把数据改成可直接比较的形式。",
                        "表达式索引会增加写入成本。",
                        "先看现有索引，再用 EXPLAIN 确认是否出现 Index Scan。",
                    )
                )
    found.extend(_not_in_subquery_findings(parsed))
    found.extend(_having_without_group_findings(parsed))
    found.extend(_cross_join_without_where_findings(sql))
    found.extend(_union_without_all_findings(parsed))
    found.extend(_distinct_without_join_findings(parsed))
    found.extend(_distinct_with_group_findings(parsed))
    found.extend(_nested_star_findings(parsed))
    found.extend(_update_set_subquery_findings(parsed))
    found.extend(_between_nonsargable_findings(parsed))
    found.extend(_truncate_findings(parsed))
    found.extend(_window_missing_order_findings(parsed, dialect))
    found.extend(_merge_findings(parsed))
    found.extend(_offset_without_limit_findings(parsed))
    found.extend(_for_update_findings(parsed))
    found.extend(_vacuum_analyze_findings(parsed))
    return found


def _having_without_group_findings(parsed) -> list[dict]:
    """HAVING 没有 GROUP BY 时，条件作用在整份结果上。已经分组的查询不算。"""
    found = []
    seen = set()
    for select in parsed.find_all(exp.Select):
        having = select.args.get("having")
        if having is None or select.args.get("group") is not None:
            continue
        evidence = having.sql()
        if evidence in seen:
            continue
        seen.add(evidence)
        found.append(
            finding(
                "HAVING 没有 GROUP BY",
                "info",
                evidence,
                "HAVING 没有 GROUP BY 时，条件作用在整份结果上，而不是每一组。如果本来就要过滤汇总后的一行，这可以是有意写的。",
                "结果可能整份被丢掉，或和按组过滤的预期不一致。",
                "如果要按组过滤，补上 GROUP BY；如果只要一行汇总，确认调用方接受这个结果。",
                "补错分组会改变结果。工具不会执行这条语句。",
                "用同一批数据比较补上 GROUP BY 前后的结果集。不写提升比例。",
            )
        )
    return found


def _insert_without_columns_findings(parsed) -> list[dict]:
    """INSERT 没写列名时，值会按表的当前列顺序写入。写了列名、BY NAME 和 DEFAULT VALUES 不算。"""
    if not isinstance(parsed, exp.Insert):
        return []
    if parsed.args.get("by_name") or parsed.args.get("default"):
        return []
    target = parsed.this
    if isinstance(target, exp.Schema) and target.expressions:
        return []
    return [
        finding(
            "INSERT 没有列清单",
            "medium",
            parsed.sql(),
            "INSERT 没有写出列名时，值的顺序必须和表的当前列顺序一致。之后加列或调换列，同一条语句会写错字段。",
            "误执行会把值写进错误的列，或直接失败。",
            "在 INSERT 里写上列名，再对照值的顺序。",
            "写错列名会改变写入结果。工具不会执行这条语句。",
            "对照表结构核对列名和值。不写提升比例。",
        )
    ]


def _cross_join_without_where_findings(sql: str) -> list[dict]:
    """显式 CROSS JOIN 所在的 SELECT 没有 WHERE。普通 JOIN 和逗号连接不算。"""
    if not sql or not re.search(r"(?i)\bcross\b", sql):
        return []
    from sqlglot.tokens import Tokenizer

    scopes: list[dict] = []
    depth = 0
    flagged = False
    tokens = [tok for tok in Tokenizer().tokenize(sql) if tok.text]
    index = 0
    while index < len(tokens):
        kind = tokens[index].token_type.name
        if kind == "L_PAREN":
            depth += 1
        elif kind == "R_PAREN":
            depth = max(0, depth - 1)
            while scopes and scopes[-1]["depth"] > depth:
                scope = scopes.pop()
                if scope["crosses"] and not scope["where"]:
                    flagged = True
        elif kind == "SELECT":
            scopes.append({"depth": depth, "where": False, "crosses": False})
        elif kind == "WHERE" and scopes:
            for scope in reversed(scopes):
                if scope["depth"] <= depth:
                    scope["where"] = True
                    break
        elif kind == "CROSS" and index + 1 < len(tokens) and tokens[index + 1].token_type.name == "JOIN":
            if scopes:
                scopes[-1]["crosses"] = True
            index += 1
        index += 1
    while scopes:
        scope = scopes.pop()
        if scope["crosses"] and not scope["where"]:
            flagged = True
    if not flagged:
        return []
    return [
        finding(
            "CROSS JOIN 没有 WHERE",
            "info",
            "CROSS JOIN",
            "显式 CROSS JOIN 所在的查询没有 WHERE。结果是两边行的乘积，有时是有意写的。没有 ON 的普通 JOIN 不记成这个问题。",
            "两边行数都大时，结果集会迅速变大。",
            "如果本意是等值连接，改成带条件的 JOIN；如果确实要乘积，确认调用方接受全部组合。",
            "补错条件会改变结果集。工具不会执行这条语句。",
            "核对是否需要过滤，并用同一批数据比较行数。不写提升比例。",
        )
    ]


def _union_without_all_findings(parsed) -> list[dict]:
    """UNION 会去重。UNION ALL、EXCEPT 和 INTERSECT 不算。"""
    if not any(node.args.get("distinct") for node in parsed.find_all(exp.Union)):
        return []
    return [
        finding(
            "UNION 没有 ALL",
            "info",
            "UNION",
            "UNION 没有 ALL 时会去掉重复行，还要额外做去重。如果调用方本来就要去重，这可以是有意写的。UNION ALL 不记成这个问题。",
            "结果集很大时，去重会多占内存和临时空间，重复行也会被丢掉。",
            "如果调用方要保留重复行，改成 UNION ALL；如果确实要去重，确认结果可以少行。",
            "改成 UNION ALL 会保留重复行。工具不会执行这条语句。",
            "用同一批含重复行的数据比较 UNION 和 UNION ALL 的结果集。不写提升比例。",
        )
    ]


def _distinct_with_group_findings(parsed) -> list[dict]:
    """同一层 SELECT DISTINCT 又写了 GROUP BY。DISTINCT ON 不算。没有 GROUP BY 的 DISTINCT 仍由另一条提示负责。"""
    for select in parsed.find_all(exp.Select):
        distinct = select.args.get("distinct")
        if distinct is None or distinct.args.get("on") or not select.args.get("group"):
            continue
        return [
            finding(
                "DISTINCT 和 GROUP BY 同时出现",
                "info",
                "DISTINCT",
                "同一层查询既写了 SELECT DISTINCT，又写了 GROUP BY。分组本身就会按组去重，DISTINCT 常常是多写的。DISTINCT ON，以及没有 GROUP BY 的 DISTINCT，不记成这个问题。",
                "结果集很大时，多一次去重会多占内存。",
                "如果分组已经覆盖要去重的列，去掉 DISTINCT，再比较结果集。",
                "去掉 DISTINCT 可能留下分组没有覆盖的重复值。工具不会执行这条语句。",
                "用同一批数据比较去掉 DISTINCT 前后的结果集。不写提升比例。",
            )
        ]
    return []


def _distinct_without_join_findings(parsed) -> list[dict]:
    """SELECT DISTINCT 且同一层没有 JOIN。DISTINCT ON、COUNT(DISTINCT) 和带 JOIN 的 DISTINCT 不算。"""
    for select in parsed.find_all(exp.Select):
        distinct = select.args.get("distinct")
        if distinct is None or distinct.args.get("on") or select.args.get("joins"):
            continue
        return [
            finding(
                "DISTINCT 没有 JOIN",
                "info",
                "DISTINCT",
                "SELECT DISTINCT 所在的查询没有 JOIN。去重会多做一次工作，如果调用方本来就要去掉重复值，这可以是有意写的。带 JOIN 的 DISTINCT、DISTINCT ON 和 COUNT(DISTINCT) 不记成这个问题。",
                "结果集很大时，去重会多占内存和临时空间，重复值也会被丢掉。",
                "如果调用方要保留重复值，去掉 DISTINCT；如果确实要去重，确认结果可以少行。",
                "去掉 DISTINCT 会保留重复值。工具不会执行这条语句。",
                "用同一批含重复值的数据比较去掉 DISTINCT 前后的结果集。不写提升比例。",
            )
        ]
    return []


def _nested_star_findings(parsed) -> list[dict]:
    """FROM 子查询或 CTE 的投影是 SELECT *。EXISTS 和 IN 里的星号、外层自己的 SELECT * 不算。"""
    hit = False
    for subquery in parsed.find_all(exp.Subquery):
        if not isinstance(subquery.parent, exp.From):
            continue
        if _query_projection_has_star(subquery.this):
            hit = True
            break
    if not hit:
        for cte in parsed.find_all(exp.CTE):
            if _query_projection_has_star(cte.this):
                hit = True
                break
    if not hit:
        return []
    return [
        finding(
            "子查询返回全部列",
            "info",
            "SELECT *",
            "FROM 子查询或 CTE 使用了 SELECT *。外层即使只取少数列，内层仍会先带上全部列。EXISTS 和 IN 里的 SELECT * 不记成这个问题。",
            "列很多或含大字段时，内层会多读数据。",
            "在子查询里列出外层真正使用的列。",
            "漏列会改变结果，不能直接替换生产 SQL。",
            "对照外层用到的字段后比较结果集。不写提升比例。",
        )
    ]


def _query_projection_has_star(node) -> bool:
    if isinstance(node, exp.Select):
        return _projection_has_star(node)
    return any(_projection_has_star(select) for select in node.find_all(exp.Select))


def _update_set_subquery_findings(parsed) -> list[dict]:
    """UPDATE 的 SET 右侧出现子查询。字面量赋值不算。"""
    evidence = None
    for update in parsed.find_all(exp.Update):
        for expression in update.args.get("expressions") or []:
            if any(True for _ in expression.find_all(exp.Subquery)):
                evidence = expression.sql()
                break
        if evidence:
            break
    if not evidence:
        return []
    return [
        finding(
            "UPDATE 的 SET 使用了子查询",
            "medium",
            evidence,
            "UPDATE 的赋值右侧是子查询。相关子查询会按行执行；子查询返回多行时，这条语句会失败。如果子查询最多一行，这可以是有意写的。",
            "行数变大后，按行执行的子查询会放大读取。返回多行时更新不会完成。",
            "改成 JOIN，或确认子查询最多返回一行。",
            "改写可能改变写入结果。工具不会执行这条语句。",
            "用同一批数据比较原语句和改写后的影响行。不写提升比例。",
        )
    ]


def _between_nonsargable_findings(parsed) -> list[dict]:
    """BETWEEN 左侧不是裸列。lower / upper 包住列时已经另有提示，这里不再记。"""
    evidence = None
    for node in parsed.find_all(exp.Between):
        if not _between_in_filter(node):
            continue
        expr = node.this
        while isinstance(expr, exp.Paren):
            expr = expr.this
        if isinstance(expr, exp.Column):
            continue
        if isinstance(expr, (exp.Lower, exp.Upper)) and _is_column(expr.this):
            continue
        evidence = node.sql()
        break
    if not evidence:
        return []
    return [
        finding(
            "BETWEEN 套在表达式上",
            "medium",
            evidence,
            "BETWEEN 的左侧不是裸列，普通 B-Tree 索引通常用不上。lower 和 upper 包住列时已经另有提示，这里不再记。如果必须先计算再比较，这可以是有意写的。",
            "表变大后，这个条件可能变成更大范围的扫描。",
            "把计算挪到比较值一侧，或为这个表达式单独建索引后再看计划。",
            "改写可能改变边界结果。工具不会执行这条语句。",
            "用同一批数据比较原语句和改写后的结果集，再用 EXPLAIN 看访问方式。不写提升比例。",
        )
    ]


def _is_column(expr) -> bool:
    while isinstance(expr, exp.Paren):
        expr = expr.this
    return isinstance(expr, exp.Column)


def _between_in_filter(node) -> bool:
    parent = node.parent
    while parent is not None:
        if isinstance(parent, (exp.Where, exp.Having, exp.Join)):
            return True
        if isinstance(parent, (exp.Select, exp.Update, exp.Delete)):
            return False
        parent = parent.parent
    return False


_WINDOW_NEEDS_ORDER = frozenset({
    "ROW_NUMBER",
    "RANK",
    "DENSE_RANK",
    "NTILE",
    "LAG",
    "LEAD",
    "FIRST_VALUE",
    "LAST_VALUE",
    "NTH_VALUE",
})


def _window_key(identifier, dialect: str) -> str:
    if dialect == "postgres" and identifier.args.get("quoted"):
        return identifier.name
    return identifier.name.lower()


def _window_missing_order_findings(parsed, dialect: str = "postgres") -> list[dict]:
    """排序窗口没有 ORDER BY。聚合窗口和已经写了 ORDER BY 的窗口不算。"""
    found = []
    seen = set()
    scopes = {}
    for window in parsed.find_all(exp.Window):
        if window.args.get("order"):
            continue
        func = window.this
        sql_name = getattr(func, "sql_name", None)
        name = sql_name().upper() if callable(sql_name) else ""
        if name not in _WINDOW_NEEDS_ORDER:
            continue
        ref = window.args.get("alias")
        owner = window.find_ancestor(exp.Select) if ref is not None else None
        if owner is not None:
            if id(owner) not in scopes:
                scopes[id(owner)] = {
                    _window_key(w.this, dialect): w for w in owner.args.get("windows") or []
                }
            definitions = scopes[id(owner)]
            visited = set()
            ordered = False
            while ref is not None:
                key = _window_key(ref, dialect)
                target = definitions.get(key)
                if key in visited or target is None:
                    break
                visited.add(key)
                if target.args.get("order"):
                    ordered = True
                    break
                ref = target.args.get("alias")
            if ordered:
                continue
        evidence = window.sql()
        if evidence in seen:
            continue
        seen.add(evidence)
        found.append(
            finding(
                "窗口函数没有 ORDER BY",
                "info",
                evidence,
                "ROW_NUMBER、RANK、DENSE_RANK、NTILE、LAG、LEAD、FIRST_VALUE、LAST_VALUE、NTH_VALUE 的窗口没有 ORDER BY。同一分区里的顺序不确定。SUM 这类聚合窗口，以及已经写了 ORDER BY 的窗口，不记成这个问题。",
                "结果可能随执行计划变化，分页和去重也会跟着变。",
                "在 OVER 里补上调用方需要的 ORDER BY。",
                "补错排序会改变行的先后。工具不会执行这条语句。",
                "用同一批数据比较补上 ORDER BY 前后的结果集。不写提升比例。",
            )
        )
    return found


def _vacuum_analyze_findings(parsed) -> list[dict]:
    """VACUUM 或 ANALYZE。EXPLAIN 和 EXPLAIN ANALYZE 不算。"""
    if isinstance(parsed, exp.Analyze):
        evidence = "ANALYZE"
    elif isinstance(parsed, exp.Command) and str(parsed.this or "").upper() == "VACUUM":
        evidence = "VACUUM"
    else:
        return []
    return [
        finding(
            "VACUUM 或 ANALYZE 会改统计信息",
            "info",
            evidence,
            "VACUUM 会清理死元组，ANALYZE 会重写规划器统计信息。EXPLAIN 和 EXPLAIN ANALYZE 不记成这个问题。这是维护语句，不是查询变慢的证据。",
            "在业务高峰执行会占用 I/O，并可能挡住写入。",
            "放到低峰，并确认目标表。",
            "工具不会执行这条语句。VACUUM FULL 还会重写表。",
            "确认目标表和维护窗口。不写提升比例。",
        )
    ]


def _for_update_findings(parsed) -> list[dict]:
    """SELECT 使用 FOR UPDATE 或 FOR NO KEY UPDATE。FOR SHARE 不算。"""
    evidence = None
    for lock in parsed.find_all(exp.Lock):
        if not lock.args.get("update"):
            continue
        evidence = "FOR NO KEY UPDATE" if lock.args.get("key") else "FOR UPDATE"
        break
    if not evidence:
        return []
    return [
        finding(
            "SELECT 使用了行锁",
            "info",
            evidence,
            "SELECT 使用了 FOR UPDATE 或 FOR NO KEY UPDATE，读取时会锁住匹配行。FOR SHARE 和 FOR KEY SHARE 不记成这个问题。如果调用方就是要在事务里锁行，这可以是有意写的。",
            "锁会挡住其他写入，事务拖久了会让等待变多。",
            "确认事务会尽快结束，并且锁的范围只覆盖要改的行。",
            "去掉行锁会让并发写入插进来。工具不会执行这条语句。",
            "在独立环境看锁等待。不写提升比例。",
        )
    ]


def _offset_without_limit_findings(parsed) -> list[dict]:
    """顶层 OFFSET 没有 LIMIT。已经写了 LIMIT，或只在子查询里 OFFSET，不算。"""
    if not isinstance(parsed, (exp.Select, exp.SetOperation)):
        return []
    if parsed.args.get("limit") is not None or parsed.args.get("offset") is None:
        return []
    return [
        finding(
            "OFFSET 没有 LIMIT",
            "info",
            parsed.args["offset"].sql() or "OFFSET",
            "查询顶层写了 OFFSET 但没有 LIMIT。数据库仍会跳过前面的行，再返回后面的全部行。已经写了 LIMIT 的查询，以及只在子查询里 OFFSET 的查询，不记成这个问题。OFFSET 很大时，深分页是另一条提示。",
            "跳过的行越多，读到的数据越多，结果集也可能比调用方需要的更大。",
            "如果只要一页，补上 LIMIT；如果确实要剩余的全部行，确认调用方接受。",
            "漏掉的行会改变结果。工具不会执行这条语句。",
            "对照调用方需要的行数，再用 EXPLAIN 看扫描。不写提升比例。",
        )
    ]


def _merge_findings(parsed) -> list[dict]:
    """MERGE 会按匹配改表。UPDATE、DELETE 和 INSERT 不算。"""
    node = parsed if isinstance(parsed, exp.Merge) else next(iter(parsed.find_all(exp.Merge)), None)
    if node is None:
        return []
    return [
        finding(
            "MERGE 会按匹配改表",
            "medium",
            "MERGE",
            "MERGE 会按匹配条件更新、插入或删除行。写错 ON 条件会改到别的行。UPDATE、DELETE 和 INSERT 不记成这个问题。",
            "误执行会改表里的行，匹配范围变大时影响行也会变多。",
            "核对 ON 条件和每个 WHEN 分支，并在独立环境由人确认。",
            "工具不会执行这条语句。写错匹配会改到别的行。",
            "用同一批数据核对匹配行和每个分支的影响。不写提升比例。",
        )
    ]


def _truncate_findings(parsed) -> list[dict]:
    """TRUNCATE 会清空整张表。DELETE 没有 WHERE 已经另有提示，这里不再把它记成同一条。"""
    node = parsed if isinstance(parsed, exp.TruncateTable) else next(iter(parsed.find_all(exp.TruncateTable)), None)
    if node is None:
        return []
    return [
        finding(
            "TRUNCATE 会清空表",
            "high",
            node.sql(),
            "TRUNCATE 会清空整张表，通常还要拿访问独占锁。这和 DELETE 没有 WHERE 不是同一条提示。",
            "误执行会丢掉表里的全部行，并可能影响标识列。",
            "如果只想删一部分行，改成带 WHERE 的 DELETE，并在独立环境由人确认。",
            "工具不会执行这条语句。清空表不能按行撤回。",
            "确认目标表和是否需要保留行。不写提升比例。",
        )
    ]


def _not_in_subquery_findings(parsed) -> list[dict]:
    """NOT IN (子查询) 在子查询返回 NULL 时会把外层行滤掉。常量列表和 NOT EXISTS 不算。"""
    found = []
    seen = set()
    for node in parsed.find_all(exp.In):
        if not isinstance(node.parent, exp.Not):
            continue
        if not isinstance(node.args.get("query"), exp.Subquery):
            continue
        evidence = node.parent.sql()
        if evidence in seen:
            continue
        seen.add(evidence)
        found.append(
            finding(
                "NOT IN 子查询的 NULL 陷阱",
                "medium",
                evidence,
                "NOT IN（子查询）在子查询返回 NULL 时，条件会变成未知，外层匹配行会被丢掉。子查询如果不会返回 NULL，这可以是有意写的。",
                "结果可能少行，甚至变成空集。这和查询快慢无关。",
                "改成 NOT EXISTS，或在子查询里去掉 NULL 后再比较结果。",
                "改写可能改变依赖空值的结果。工具不会执行这条语句。",
                "用含 NULL 和不含 NULL 的同一批数据比较原语句和改写后的结果集。不写提升比例。",
            )
        )
    return found


def _index_candidates(parsed, existing: list[list[str]] | None = None) -> list[dict]:
    if not isinstance(parsed, exp.Select):
        return []
    where = parsed.args.get("where")
    columns = []
    if where:
        for eq in where.find_all(exp.EQ):
            if isinstance(eq.this, exp.Column):
                columns.append(eq.this.name)
    order = parsed.args.get("order")
    order_columns = []
    if order:
        for ordered in order.find_all(exp.Ordered):
            if isinstance(ordered.this, exp.Column):
                order_columns.append(ordered.this.name)
    if not columns and not order_columns:
        return []
    ordered_unique = []
    for name in columns + order_columns:
        if name not in ordered_unique:
            ordered_unique.append(name)
    candidate = {
        "columns": ordered_unique,
        "statement": "CREATE INDEX 候选 (" + ", ".join(ordered_unique) + ")",
        "reason": "等值条件放在前面，排序列放在后面，只是候选顺序。",
        "risk": "索引增加写入和存储成本，也不能保证变快。",
        "verification": "在测试库创建后比较 EXPLAIN ANALYZE，确认仍返回相同结果。不要在生产直接创建。",
        "checked_existing": existing is not None,
    }
    if existing is not None:
        known = [tuple(name.lower() for name in columns) for columns in existing]
        if tuple(name.lower() for name in ordered_unique) in known:
            return []
    return [candidate]


def parse_explain(text: str) -> list[dict]:
    stripped = text.strip()
    if stripped.startswith("{") or stripped.startswith("["):
        return _parse_explain_json(stripped)
    return _parse_explain_text(text)


def _parse_explain_text(text: str) -> list[dict]:
    nodes = []
    current = None
    for raw in text.splitlines():
        if "(cost=" in raw:
            body = raw.strip()
            if body.startswith("->"):
                body = body[2:].strip()
            matched = NODE_RE.match(body)
            if not matched:
                current = None
                continue
            data = matched.groupdict()
            indent = len(raw) - len(raw.lstrip(" "))
            current = {
                "kind": data["kind"].strip(),
                "relation": data["relation"],
                "estimated_rows": int(data["rows"]),
                "cost_start": float(data["cost_start"]),
                "cost_end": float(data["cost_end"]),
                "actual_rows": int(data["actual_rows"]) if data["actual_rows"] is not None else None,
                "depth": indent // 2,
                "evidence": raw.strip(),
                "filter": None,
                "rows_removed": None,
            }
            nodes.append(current)
            continue
        if current is None:
            continue
        detail = raw.strip()
        removed = re.search(r"Rows Removed by Filter:\s*(\d+)", detail)
        if removed:
            current["rows_removed"] = int(removed.group(1))
        elif detail.startswith("Buffers:"):
            for group in detail.removeprefix("Buffers:").split(","):
                fields = group.split()
                if fields[:1] != ["shared"]:
                    continue
                for field in fields[1:]:
                    match = re.fullmatch(r"(hit|read)=(\d+)", field)
                    if match:
                        current["shared_" + match[1]] = int(match[2])
        elif detail.startswith("Filter:"):
            current["filter"] = detail
    return nodes


def _parse_explain_json(text: str) -> list[dict]:
    if len(text) > 1_000_000:
        return []
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return []
    plans = []
    if isinstance(data, list):
        plans.extend(item.get("Plan") for item in data if isinstance(item, dict) and isinstance(item.get("Plan"), dict))
    elif isinstance(data, dict) and isinstance(data.get("Plan"), dict):
        plans.append(data["Plan"])
    nodes = []

    def walk(plan: dict, depth: int) -> None:
        if depth > 30:
            return
        removed = plan.get("Rows Removed by Filter")
        nodes.append(
            {
                "kind": str(plan.get("Node Type") or ""),
                "relation": plan.get("Relation Name"),
                "estimated_rows": int(plan.get("Plan Rows") or 0),
                "cost_start": float(plan.get("Startup Cost") or 0),
                "cost_end": float(plan.get("Total Cost") or 0),
                "actual_rows": int(plan["Actual Rows"]) if "Actual Rows" in plan else None,
                "depth": depth,
                "evidence": str(plan.get("Node Type") or ""),
                "filter": plan.get("Filter"),
                "rows_removed": int(removed) if isinstance(removed, int) else None,
            }
        )
        for source, target in (("Shared Hit Blocks", "shared_hit"), ("Shared Read Blocks", "shared_read")):
            value = plan.get(source)
            if type(value) is int and value >= 0:
                nodes[-1][target] = value
        for child in plan.get("Plans") or []:
            if isinstance(child, dict):
                walk(child, depth + 1)

    for plan in plans:
        walk(plan, 0)
    return nodes


def _explain_findings(nodes: list[dict]) -> list[dict]:
    found = []
    for node in nodes:
        if node["kind"].startswith("Seq Scan"):
            found.append(
                finding(
                    "顺序扫描",
                    "info",
                    node["evidence"],
                    "顺序扫描本身不是错误。小表或需要读出大部分行时，它可能是合理计划。",
                    "表很大且过滤后只剩很少行时，才值得检查索引和条件。",
                    "结合过滤条件和现有索引判断，不要只因为看到 Seq Scan 就加索引。",
                    "盲目加索引可能没有收益。",
                    "看实际行数、过滤条件和现有索引后再决定。",
                )
            )
        estimate = node["estimated_rows"]
        actual = node["actual_rows"]
        hit = node.get("shared_hit")
        read = node.get("shared_read")
        if hit is not None and read is not None and read >= 100 and read > hit * 10:
            found.append(
                finding(
                    "缓存读入偏多",
                    "info",
                    node["evidence"],
                    "计划文本里的 shared read 明显高于 shared hit。这是当时的缓存现象，不是稳定的耗时结论。",
                    "冷缓存或大范围读取都会出现这种情况。",
                    "在相近负载下再取一次 EXPLAIN ANALYZE，确认不是偶发的冷启动。",
                    "不能据此直接加索引。",
                    "比较两次实际时间，不把 read 的差值写成提升比例。",
                )
            )
        removed = node.get("rows_removed")
        if removed is not None and node["actual_rows"] is not None and removed > node["actual_rows"] * 10:
            found.append(
                finding(
                    "过滤丢弃了大量行",
                    "info",
                    node.get("filter") or node["evidence"],
                    "扫描之后丢掉的行数超过保留行数的 10 倍。这是计划文本里的证据，不是已经变慢的结论。",
                    "条件选择性可能很差，或者统计信息过时。",
                    "先核对过滤条件能否更早缩小范围，再用 EXPLAIN ANALYZE 比较。",
                    "改写条件可能改变结果集。",
                    "比较改写前后的结果集和实际时间，不写提升比例。",
                )
            )
        ratio_off = False
        if actual is not None and estimate > 0:
            if actual == 0:
                ratio_off = True
            elif actual / estimate > 10 or estimate / actual > 10:
                ratio_off = True
        if ratio_off:
            found.append(
                finding(
                    "行数估算误差",
                    "medium",
                    node["evidence"],
                    "估算行数和实际行数相差超过 10 倍。",
                    "优化器可能因此选错连接或扫描方式。",
                    "先更新统计信息，再重新 EXPLAIN ANALYZE。",
                    "统计信息变化后计划可能改变，需要重新验证。",
                    "比较 ANALYZE 前后的同一条 SQL。",
                )
            )
    return found


def cost_shares(nodes: list[dict]) -> list[dict]:
    """独占成本占比来自规划器估算，不是实测耗时，也不能换成提升比例。"""
    if not nodes:
        return []
    total = max(node["cost_end"] for node in nodes)
    # Text plans may indent children by more than one unit. In preorder the
    # nearest preceding shallower node is their parent, just as in JSON.
    child_costs = [0.0] * len(nodes)
    ancestors: list[int] = []
    for index, node in enumerate(nodes):
        while ancestors and nodes[ancestors[-1]]["depth"] >= node["depth"]:
            ancestors.pop()
        if ancestors:
            child_costs[ancestors[-1]] += node["cost_end"]
        ancestors.append(index)

    rows = []
    for node, child_cost in zip(nodes, child_costs):
        exclusive = max(0.0, node["cost_end"] - child_cost)
        rows.append({**node, "exclusive_cost": exclusive, "cost_share": (exclusive / total) if total else None})
    return rows


def _cost_findings(shares: list[dict]) -> list[dict]:
    found = []
    for node in shares:
        share = node["cost_share"]
        observed = max(node["estimated_rows"], node["actual_rows"] or 0)
        if share is None or share < 0.5 or observed < 1000:
            continue
        found.append(
            finding(
                "计划成本集中",
                "info",
                node["evidence"],
                "这个节点的独占计划成本占整棵计划的一半以上。数字来自规划器估算，不是实测耗时。",
                "读计划时可以先看这个节点，但估算成本高不等于查询已经变慢。",
                "用 EXPLAIN ANALYZE 的实际时间核对，再决定要不要改索引或 SQL。",
                "只按估算成本改索引可能没有收益。",
                "比较两次 EXPLAIN ANALYZE 的实际时间，不把估算成本差写成提升比例。",
            )
        )
    return found


def _statements(sql: str, dialect: str) -> list:
    return [item for item in sqlglot.parse(sql, read=dialect) if item is not None]


STRUCTURE_DIALECTS = {"postgres", "mysql"}


def diagnose_for_dialect(sql: str, explain: str | None, dialect: str, existing_indexes: list[list[str]] | None = None) -> dict:
    """MySQL 只做结构诊断。执行计划文本仍只按 PostgreSQL 解读。"""
    if dialect not in STRUCTURE_DIALECTS:
        return {
            "parsed": False,
            "findings": [
                finding(
                    "暂不支持的数据库",
                    "info",
                    dialect,
                    "结构规则目前覆盖 PostgreSQL 和 MySQL。其他数据库的计划不会套进同一套结论。",
                    "不会给出跨数据库的优化承诺。",
                    "使用 postgres 或 mysql。",
                    "无。",
                    "确认语句方言后再诊断。",
                )
            ],
            "index_candidates": [],
            "performance_claim": None,
        }
    plan = explain if dialect == "postgres" else None
    report = diagnose(sql, plan, dialect, existing_indexes)
    if dialect != "postgres" and explain:
        report["findings"].append(
            finding(
                "执行计划未解读",
                "info",
                dialect,
                "语句结构已按该方言解析。附带的执行计划不是 PostgreSQL 文本，因此没有套用 Seq Scan、cost 这些规则。",
                "不能把 MySQL 计划里的算子名写成 PostgreSQL 结论。",
                "需要计划结论时，改用 PostgreSQL 的 EXPLAIN 文本。",
                "无。",
                "结构类发现仍然可以对照语句本身。",
            )
        )
    return report


def diagnose(sql: str, explain: str | None = None, dialect: str = "postgres", existing_indexes: list[list[str]] | None = None) -> dict:
    try:
        statements = _statements(sql, dialect)
    except ParseError as exc:
        statements = None
    if statements is not None and len(statements) > 1:
        return {
            "parsed": False,
            "formatted": None,
            "structure": None,
            "explain_nodes": [],
            "cost_shares": [],
            "findings": [
                finding(
                    "包含多条语句",
                    "high",
                    f"{len(statements)} 条语句",
                    "一次诊断只接受一条语句，避免后面的写入被前面的查询带过去。",
                    "如果整段被执行，可能改动数据。",
                    "拆成单条语句后再诊断。",
                    "工具不会执行这段文本。",
                    "确认文本里只剩一条 SELECT。",
                )
            ],
            "index_candidates": [],
            "performance_claim": None,
        }
    try:
        parsed = sqlglot.parse_one(sql, read=dialect)
    except ParseError as exc:
        return {
            "parsed": False,
            "formatted": None,
            "structure": None,
            "explain_nodes": [],
            "findings": [
                finding(
                    "SQL 无法解析",
                    "high",
                    str(exc).splitlines()[0],
                    "解析器没有得到完整语句，后续诊断没有可靠结构。",
                    "不能在错误 SQL 上给出优化结论。",
                    "先修正语法。",
                    "无。",
                    "用数据库的语法检查确认语句。",
                )
            ],
            "index_candidates": [],
            "performance_claim": None,
        }
    structure = _structure(parsed)
    nodes = parse_explain(explain) if explain else []
    shares = cost_shares(nodes)
    return {
        "parsed": True,
        "formatted": parsed.sql(dialect=dialect, pretty=True),
        "structure": structure,
        "explain_nodes": nodes,
        "cost_shares": shares,
        "findings": _sql_findings(parsed, structure, sql, dialect) + _explain_findings(nodes) + _cost_findings(shares),
        "index_candidates": _index_candidates(parsed, existing_indexes),
        "performance_claim": None,
    }


def compare_plans(before: list[dict], after: list[dict]) -> dict:
    """并排比较两次计划。没有实测耗时时不给出提升比例。"""
    return {
        "before_nodes": before,
        "after_nodes": after,
        "before_count": len(before),
        "after_count": len(after),
        "performance_claim": None,
    }


def explain_readonly(sql: str, connection, dialect: str = "postgres") -> str:
    """只把单条 SELECT 的 EXPLAIN 交给连接。写入语句和后续语句都不会被发送。"""
    statements = _statements(sql, dialect)
    if len(statements) != 1 or not isinstance(statements[0], exp.Select):
        raise PermissionError("只允许对单条 SELECT 执行 EXPLAIN，不会把语句发给数据库")
    statement = "EXPLAIN " + statements[0].sql(dialect=dialect)
    return connection.execute(statement)
