"""中英文切换。默认中文，已有调用不传语言时行为不变。"""

from __future__ import annotations

import os

import re
from contextvars import ContextVar

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

current_locale: ContextVar[str] = ContextVar("locale", default="zh")
LOCALES = ("zh", "en")
TEXT_FIELDS = {
    "name", "summary", "message", "detail", "reason", "impact", "direction",
    "risk", "verification", "answer", "error", "prompt",
}

def negotiate(header: str | None, query: str | None = None) -> str:
    if query in LOCALES:
        return query
    if header:
        for part in header.split(","):
            token = part.split(";", 1)[0].strip().lower().replace("_", "-")
            if token.startswith("en"):
                return "en"
            if token.startswith("zh"):
                return "zh"
    fallback = os.environ.get("APP_LOCALE", "zh").strip().lower()
    return fallback if fallback in LOCALES else "zh"


def localize_error(message: str, locale: str) -> str:
    if locale != "en":
        return message
    if message in EN:
        return EN[message]
    for pattern, template in PATTERNS:
        matched = pattern.fullmatch(message)
        if matched:
            return template.format(*matched.groups())
    return message


def text(key: str, locale: str) -> str:
    table = TEXT.get(locale) or TEXT["zh"]
    return table.get(key) or TEXT["zh"][key]


def translate_payload(value, locale: str):
    if locale != "en":
        return value
    if isinstance(value, dict):
        translated = {}
        for key, item in value.items():
            if key == "suggestions" and isinstance(item, list):
                translated[key] = [
                    localize_error(piece, "en") if isinstance(piece, str) else translate_payload(piece, "en")
                    for piece in item
                ]
            elif key in TEXT_FIELDS and isinstance(item, str):
                translated[key] = localize_error(item, "en")
            else:
                translated[key] = translate_payload(item, "en")
        return translated
    if isinstance(value, list):
        return [translate_payload(item, "en") for item in value]
    return value


def install(app: FastAPI) -> None:
    @app.middleware("http")
    async def bind_locale(request: Request, call_next):
        token = current_locale.set(negotiate(request.headers.get("accept-language"), request.query_params.get("lang")))
        try:
            return await call_next(request)
        finally:
            current_locale.reset(token)

    @app.exception_handler(HTTPException)
    async def translate_http(request: Request, exc: HTTPException):
        locale = negotiate(request.headers.get("accept-language"), request.query_params.get("lang"))
        detail = exc.detail
        if isinstance(detail, str):
            detail = localize_error(detail, locale)
        return JSONResponse(status_code=exc.status_code, content={"detail": detail})

    @app.get("/api/meta")
    def meta(request: Request):
        locale = negotiate(request.headers.get("accept-language"), request.query_params.get("lang"))
        return {
            "locale": locale,
            "locales": list(LOCALES),
            "mcp": "/mcp",
            "springAi": "streamable-http",
            "message": text("meta.ready", locale),
        }


EN = {
    "未知工具": "Unknown tool",
    "SQL 不能为空": "SQL is required",
    "SQL 超过长度限制": "SQL exceeds the length limit",
    "诊断记录不存在": "Diagnosis record does not exist",
    "只允许对单条 SELECT 执行 EXPLAIN，不会把语句发给数据库": "EXPLAIN is allowed only for a single SELECT and the statement is not sent",
    "非只读语句": "Not a read-only statement",
    "查询返回全部列": "Query returns every column",
    "连接时返回全部列": "A join returns every column",
    "SELECT * 和 JOIN 一起出现时，结果会带上多张表的列，同名列也分不清来自哪张表。": "SELECT * together with JOIN returns columns from every joined table, and duplicate names no longer show which table they came from.",
    "列数和行宽会随连接变大，调用方更容易读到不需要的字段。": "The column count and row width grow with the join, so callers are more likely to read fields they do not need.",
    "列出这次查询真正使用的列，并写上表别名。": "List the columns this query actually uses, and qualify them with table aliases.",
    "漏列或写错表会改变结果，不能直接替换生产 SQL。": "Omitting a column or naming the wrong table changes the result, so this cannot replace production SQL directly.",
    "对照调用方字段后比较结果集，再用 EXPLAIN 看行宽。不写提升比例。": "Compare the result set against the columns the caller uses, then look at the row width in EXPLAIN. Do not state a speedup.",
    "前导模糊匹配": "Leading wildcard match",
    "排序没有 LIMIT": "ORDER BY has no LIMIT",
    "DELETE 或 UPDATE 没有 WHERE": "DELETE or UPDATE has no WHERE",
    "DELETE 或 UPDATE 没有 WHERE，一旦执行会改整张表的行。": "A DELETE or UPDATE without WHERE would change every row in the table if it ran.",
    "误执行会删掉或改掉全部行。": "Running it by mistake would delete or rewrite the whole table.",
    "补上限定行的 WHERE，或在独立环境由人确认后再执行。": "Add a WHERE that limits the rows, or have a person confirm it in an isolated environment.",
    "工具不会执行这条语句。漏掉条件会改动整表。": "The tool does not execute this statement. A missing condition changes the whole table.",
    "确认语句带有 WHERE，并且连接账号没有写入权限。不写提升比例。": "Confirm the statement has a WHERE and that the database account cannot write. Do not state a speedup.",
    "NOT IN 子查询的 NULL 陷阱": "NOT IN subquery has a NULL trap",
    "NOT IN（子查询）在子查询返回 NULL 时，条件会变成未知，外层匹配行会被丢掉。子查询如果不会返回 NULL，这可以是有意写的。": "When a NOT IN subquery returns NULL, the predicate becomes unknown and matching outer rows disappear. This can be intentional if the subquery cannot return NULL.",
    "结果可能少行，甚至变成空集。这和查询快慢无关。": "The result can lose rows or become empty. This is unrelated to query speed.",
    "改成 NOT EXISTS，或在子查询里去掉 NULL 后再比较结果。": "Rewrite it as NOT EXISTS, or remove NULL inside the subquery and compare the results.",
    "改写可能改变依赖空值的结果。工具不会执行这条语句。": "A rewrite can change results that depend on NULL. The tool does not execute this statement.",
    "用含 NULL 和不含 NULL 的同一批数据比较原语句和改写后的结果集。不写提升比例。": "Compare the original and rewritten results on the same data with and without NULL. Do not state a speedup.",
    "HAVING 没有 GROUP BY": "HAVING has no GROUP BY",
    "HAVING 没有 GROUP BY 时，条件作用在整份结果上，而不是每一组。如果本来就要过滤汇总后的一行，这可以是有意写的。": "HAVING without GROUP BY filters the whole result, not each group. That can be intentional when the caller wants one aggregated row.",
    "结果可能整份被丢掉，或和按组过滤的预期不一致。": "The whole result can disappear, or it can differ from filtering each group.",
    "如果要按组过滤，补上 GROUP BY；如果只要一行汇总，确认调用方接受这个结果。": "Add GROUP BY to filter each group, or confirm that the caller wants one aggregated row.",
    "补错分组会改变结果。工具不会执行这条语句。": "A wrong grouping changes the result. The tool does not execute this statement.",
    "用同一批数据比较补上 GROUP BY 前后的结果集。不写提升比例。": "Compare the result before and after adding GROUP BY on the same data. Do not state a speedup.",
    "INSERT 没有列清单": "INSERT has no column list",
    "INSERT 没有写出列名时，值的顺序必须和表的当前列顺序一致。之后加列或调换列，同一条语句会写错字段。": "An INSERT without column names writes values in the table's current column order. Adding or reordering columns later makes the same statement write the wrong fields.",
    "误执行会把值写进错误的列，或直接失败。": "Running it by mistake writes values into the wrong columns, or the statement fails.",
    "在 INSERT 里写上列名，再对照值的顺序。": "Name the columns in the INSERT, then check the value order.",
    "写错列名会改变写入结果。工具不会执行这条语句。": "A wrong column name changes what gets written. The tool does not execute this statement.",
    "对照表结构核对列名和值。不写提升比例。": "Check the column names and values against the table. Do not state a speedup.",
    "窗口函数没有 ORDER BY": "A window function has no ORDER BY",
    "ROW_NUMBER、RANK、DENSE_RANK、NTILE、LAG、LEAD、FIRST_VALUE、LAST_VALUE、NTH_VALUE 的窗口没有 ORDER BY。同一分区里的顺序不确定。SUM 这类聚合窗口，以及已经写了 ORDER BY 的窗口，不记成这个问题。": "ROW_NUMBER, RANK, DENSE_RANK, NTILE, LAG, LEAD, FIRST_VALUE, LAST_VALUE, or NTH_VALUE has a window with no ORDER BY. The order inside that partition is not fixed. Aggregate windows such as SUM, and windows that already have ORDER BY, are not reported as this finding.",
    "结果可能随执行计划变化，分页和去重也会跟着变。": "The result can change with the plan, and so can paging and distinctness.",
    "在 OVER 里补上调用方需要的 ORDER BY。": "Add the ORDER BY the caller needs inside OVER.",
    "补错排序会改变行的先后。工具不会执行这条语句。": "The wrong sort order changes which row comes first. The tool does not execute this statement.",
    "用同一批数据比较补上 ORDER BY 前后的结果集。不写提升比例。": "Compare the result on the same data before and after adding ORDER BY. Do not state a speedup.",
    "VACUUM 或 ANALYZE 会改统计信息": "VACUUM or ANALYZE changes statistics",
    "VACUUM 会清理死元组，ANALYZE 会重写规划器统计信息。EXPLAIN 和 EXPLAIN ANALYZE 不记成这个问题。这是维护语句，不是查询变慢的证据。": "VACUUM removes dead tuples, and ANALYZE rewrites planner statistics. EXPLAIN and EXPLAIN ANALYZE are not reported as this finding. This is maintenance, not evidence that a query is slow.",
    "在业务高峰执行会占用 I/O，并可能挡住写入。": "Running it at peak uses I/O and can block writes.",
    "放到低峰，并确认目标表。": "Run it off peak and confirm the target table.",
    "工具不会执行这条语句。VACUUM FULL 还会重写表。": "The tool does not execute this statement. VACUUM FULL also rewrites the table.",
    "确认目标表和维护窗口。不写提升比例。": "Confirm the target table and the maintenance window. Do not state a speedup.",
    "SELECT 使用了行锁": "SELECT takes a row lock",
    "SELECT 使用了 FOR UPDATE 或 FOR NO KEY UPDATE，读取时会锁住匹配行。FOR SHARE 和 FOR KEY SHARE 不记成这个问题。如果调用方就是要在事务里锁行，这可以是有意写的。": "SELECT uses FOR UPDATE or FOR NO KEY UPDATE, so matching rows are locked while they are read. FOR SHARE and FOR KEY SHARE are not reported as this finding. This can be intentional when the caller means to lock rows inside a transaction.",
    "锁会挡住其他写入，事务拖久了会让等待变多。": "The lock blocks other writes, and a long transaction makes more sessions wait.",
    "确认事务会尽快结束，并且锁的范围只覆盖要改的行。": "Confirm the transaction ends promptly and the lock covers only the rows that will change.",
    "去掉行锁会让并发写入插进来。工具不会执行这条语句。": "Dropping the row lock lets concurrent writes in. The tool does not execute this statement.",
    "在独立环境看锁等待。不写提升比例。": "Inspect lock waits in an isolated environment. Do not state a speedup.",
    "OFFSET 没有 LIMIT": "OFFSET has no LIMIT",
    "查询顶层写了 OFFSET 但没有 LIMIT。数据库仍会跳过前面的行，再返回后面的全部行。已经写了 LIMIT 的查询，以及只在子查询里 OFFSET 的查询，不记成这个问题。OFFSET 很大时，深分页是另一条提示。": "The top-level query has OFFSET and no LIMIT. The database still skips earlier rows and then returns every remaining row. Queries that already have LIMIT, and OFFSET only inside a subquery, are not reported as this finding. A large OFFSET is a separate deep-paging finding.",
    "跳过的行越多，读到的数据越多，结果集也可能比调用方需要的更大。": "The more rows are skipped, the more data is read, and the result can be larger than the caller needs.",
    "如果只要一页，补上 LIMIT；如果确实要剩余的全部行，确认调用方接受。": "Add LIMIT when the caller wants one page. If every remaining row is required, confirm that the caller accepts it.",
    "漏掉的行会改变结果。工具不会执行这条语句。": "Missing rows change the result. The tool does not execute this statement.",
    "对照调用方需要的行数，再用 EXPLAIN 看扫描。不写提升比例。": "Compare the row count the caller needs, then inspect the scan in EXPLAIN. Do not state a speedup.",
    "MERGE 会按匹配改表": "MERGE changes rows by match",
    "MERGE 会按匹配条件更新、插入或删除行。写错 ON 条件会改到别的行。UPDATE、DELETE 和 INSERT 不记成这个问题。": "MERGE updates, inserts, or deletes rows by the match condition. A wrong ON clause changes other rows. UPDATE, DELETE, and INSERT are not reported as this finding.",
    "误执行会改表里的行，匹配范围变大时影响行也会变多。": "Running it by mistake changes rows in the table, and a wider match changes more rows.",
    "核对 ON 条件和每个 WHEN 分支，并在独立环境由人确认。": "Check the ON condition and each WHEN branch, and have a person confirm it in an isolated environment.",
    "工具不会执行这条语句。写错匹配会改到别的行。": "The tool does not execute this statement. A wrong match changes other rows.",
    "用同一批数据核对匹配行和每个分支的影响。不写提升比例。": "Check the matched rows and each branch on the same data. Do not state a speedup.",
    "TRUNCATE 会清空表": "TRUNCATE empties the table",
    "TRUNCATE 会清空整张表，通常还要拿访问独占锁。这和 DELETE 没有 WHERE 不是同一条提示。": "TRUNCATE empties the whole table and usually takes a strong lock. This is not the same finding as DELETE without WHERE.",
    "误执行会丢掉表里的全部行，并可能影响标识列。": "Running it by mistake drops every row and can affect identity columns.",
    "如果只想删一部分行，改成带 WHERE 的 DELETE，并在独立环境由人确认。": "If only some rows should go, use DELETE with a WHERE and have a person confirm it in an isolated environment.",
    "工具不会执行这条语句。清空表不能按行撤回。": "The tool does not execute this statement. Emptying the table cannot be undone row by row.",
    "确认目标表和是否需要保留行。不写提升比例。": "Confirm the target table and whether any rows must be kept. Do not state a speedup.",
    "BETWEEN 套在表达式上": "BETWEEN wraps an expression",
    "BETWEEN 的左侧不是裸列，普通 B-Tree 索引通常用不上。lower 和 upper 包住列时已经另有提示，这里不再记。如果必须先计算再比较，这可以是有意写的。": "The left side of BETWEEN is not a bare column, so a plain B-tree index usually cannot serve it. lower and upper around a column are already reported separately and are not reported again here. This can be intentional when the value must be computed before the comparison.",
    "表变大后，这个条件可能变成更大范围的扫描。": "As the table grows, this predicate can scan a wider range.",
    "把计算挪到比较值一侧，或为这个表达式单独建索引后再看计划。": "Move the calculation to the compared values, or add an index on the expression and inspect the plan.",
    "改写可能改变边界结果。工具不会执行这条语句。": "A rewrite can change the boundary result. The tool does not execute this statement.",
    "用同一批数据比较原语句和改写后的结果集，再用 EXPLAIN 看访问方式。不写提升比例。": "Compare the original and rewritten results on the same data, then inspect the access path in EXPLAIN. Do not state a speedup.",
    "UPDATE 的 SET 使用了子查询": "UPDATE SET uses a subquery",
    "UPDATE 的赋值右侧是子查询。相关子查询会按行执行；子查询返回多行时，这条语句会失败。如果子查询最多一行，这可以是有意写的。": "The right-hand side of an UPDATE assignment is a subquery. A correlated subquery runs per row, and the statement fails if the subquery returns more than one row. That can be intentional when the subquery returns at most one row.",
    "行数变大后，按行执行的子查询会放大读取。返回多行时更新不会完成。": "As the row count grows, a per-row subquery reads more data. If it returns multiple rows, the update does not finish.",
    "改成 JOIN，或确认子查询最多返回一行。": "Rewrite it as a JOIN, or confirm that the subquery returns at most one row.",
    "改写可能改变写入结果。工具不会执行这条语句。": "A rewrite can change what gets written. The tool does not execute this statement.",
    "用同一批数据比较原语句和改写后的影响行。不写提升比例。": "Compare the affected rows of the original and rewritten statements on the same data. Do not state a speedup.",
    "子查询返回全部列": "A subquery returns every column",
    "FROM 子查询或 CTE 使用了 SELECT *。外层即使只取少数列，内层仍会先带上全部列。EXISTS 和 IN 里的 SELECT * 不记成这个问题。": "A FROM subquery or CTE uses SELECT *. The inner query still reads every column even when the outer query keeps only a few. SELECT * inside EXISTS or IN is not reported as this finding.",
    "列很多或含大字段时，内层会多读数据。": "When there are many columns or large fields, the inner query reads more data.",
    "在子查询里列出外层真正使用的列。": "List, in the subquery, the columns the outer query actually uses.",
    "对照外层用到的字段后比较结果集。不写提升比例。": "Compare the result set against the fields the outer query uses. Do not state a speedup.",
    "DISTINCT 和 GROUP BY 同时出现": "DISTINCT and GROUP BY appear together",
    "同一层查询既写了 SELECT DISTINCT，又写了 GROUP BY。分组本身就会按组去重，DISTINCT 常常是多写的。DISTINCT ON，以及没有 GROUP BY 的 DISTINCT，不记成这个问题。": "The same query uses both SELECT DISTINCT and GROUP BY. Grouping already returns one row per group, so DISTINCT is often extra. DISTINCT ON, and DISTINCT without GROUP BY, are not reported as this finding.",
    "结果集很大时，多一次去重会多占内存。": "A large result can use more memory for the extra distinct step.",
    "如果分组已经覆盖要去重的列，去掉 DISTINCT，再比较结果集。": "If the grouping already covers the columns that should be unique, drop DISTINCT and compare the result.",
    "去掉 DISTINCT 可能留下分组没有覆盖的重复值。工具不会执行这条语句。": "Dropping DISTINCT can keep duplicate values that the grouping does not cover. The tool does not execute this statement.",
    "用同一批数据比较去掉 DISTINCT 前后的结果集。不写提升比例。": "Compare the result on the same data before and after dropping DISTINCT. Do not state a speedup.",
    "DISTINCT 没有 JOIN": "DISTINCT has no JOIN",
    "SELECT DISTINCT 所在的查询没有 JOIN。去重会多做一次工作，如果调用方本来就要去掉重复值，这可以是有意写的。带 JOIN 的 DISTINCT、DISTINCT ON 和 COUNT(DISTINCT) 不记成这个问题。": "SELECT DISTINCT has no JOIN in that query. Distinctness is extra work, and it can be intentional when the caller wants unique values. DISTINCT with a JOIN, DISTINCT ON, and COUNT(DISTINCT) are not reported as this finding.",
    "结果集很大时，去重会多占内存和临时空间，重复值也会被丢掉。": "A large result can use more memory and temporary space for distinctness, and duplicate values disappear.",
    "如果调用方要保留重复值，去掉 DISTINCT；如果确实要去重，确认结果可以少行。": "Drop DISTINCT when the caller needs duplicate values. If unique values are required, confirm that a smaller result is acceptable.",
    "去掉 DISTINCT 会保留重复值。工具不会执行这条语句。": "Dropping DISTINCT keeps duplicate values. The tool does not execute this statement.",
    "用同一批含重复值的数据比较去掉 DISTINCT 前后的结果集。不写提升比例。": "Compare the result with and without DISTINCT on the same data that contains duplicate values. Do not state a speedup.",
    "UNION 没有 ALL": "UNION has no ALL",
    "UNION 没有 ALL 时会去掉重复行，还要额外做去重。如果调用方本来就要去重，这可以是有意写的。UNION ALL 不记成这个问题。": "UNION without ALL drops duplicate rows and spends extra work on distinctness. That can be intentional when the caller wants unique rows. UNION ALL is not reported as this finding.",
    "结果集很大时，去重会多占内存和临时空间，重复行也会被丢掉。": "A large result can use more memory and temporary space for distinctness, and duplicate rows disappear.",
    "如果调用方要保留重复行，改成 UNION ALL；如果确实要去重，确认结果可以少行。": "Use UNION ALL when the caller needs duplicate rows. If distinct rows are required, confirm that a smaller result is acceptable.",
    "改成 UNION ALL 会保留重复行。工具不会执行这条语句。": "Switching to UNION ALL keeps duplicate rows. The tool does not execute this statement.",
    "用同一批含重复行的数据比较 UNION 和 UNION ALL 的结果集。不写提升比例。": "Compare UNION and UNION ALL on the same data that contains duplicate rows. Do not state a speedup.",
    "CROSS JOIN 没有 WHERE": "CROSS JOIN has no WHERE",
    "显式 CROSS JOIN 所在的查询没有 WHERE。结果是两边行的乘积，有时是有意写的。没有 ON 的普通 JOIN 不记成这个问题。": "An explicit CROSS JOIN has no WHERE in that query. The result is the product of both sides, which is sometimes intentional. A plain JOIN without ON is not reported as this finding.",
    "如果本意是等值连接，改成带条件的 JOIN；如果确实要乘积，确认调用方接受全部组合。": "If an equijoin was intended, use a JOIN with a condition. If the product is intended, confirm that the caller wants every combination.",
    "补错条件会改变结果集。工具不会执行这条语句。": "A wrong condition changes the result. The tool does not execute this statement.",
    "核对是否需要过滤，并用同一批数据比较行数。不写提升比例。": "Check whether a filter is required, and compare row counts on the same data. Do not state a speedup.",
    "ORDER BY 没有 LIMIT 时，数据库会为全部结果排序。结果集很小或调用方需要完整顺序时，这可以是有意写的。": "An ORDER BY without LIMIT sorts the full result. That can be intentional when the result is small or the caller needs every row in order.",
    "行数变大后，排序可能占用更多内存和临时空间。": "As the row count grows, the sort can use more memory and temporary space.",
    "如果调用方只需要前几行，补上 LIMIT，或确认业务确实要完整结果。": "If the caller only needs the first rows, add a LIMIT, or confirm that the full ordered result is required.",
    "漏掉的行会改变结果，不能直接替换生产 SQL。": "Dropping rows changes the result, so this cannot replace production SQL directly.",
    "对照调用方需要的行数，再用 EXPLAIN 看排序节点。不写提升比例。": "Check how many rows the caller needs, then look at the sort node in EXPLAIN. Do not state a speedup.",
    "深分页": "Deep pagination",
    "连接没有条件": "Join has no condition",
    "条件里的列套了函数": "A column is wrapped in a function",
    "顺序扫描": "Sequential scan",
    "缓存读入偏多": "Shared reads are high",
    "过滤丢弃了大量行": "The filter discarded many rows",
    "行数估算误差": "Row estimate is far from actual rows",
    "计划成本集中": "Planner cost is concentrated",
    "包含多条语句": "Multiple statements",
    "SQL 无法解析": "SQL could not be parsed",
    "暂不支持的数据库": "Unsupported database",
    "无。": "None.",
    "MVP 只分析语句，不执行它。写入语句默认被拒绝。": "The statement is analyzed and not executed. Writes are rejected by default.",
    "如果误执行，会改动数据或结构。": "Executing it by mistake would change data or schema.",
    "先改成只读的 EXPLAIN，或在独立环境由人确认后再执行。": "Use a read-only EXPLAIN, or have a person confirm it in an isolated environment.",
    "工具不会自动执行这条语句。": "The tool does not execute this statement.",
    "确认连接账号没有写入权限。": "Confirm that the database account cannot write.",
    "顺序扫描本身不是错误。小表或需要读出大部分行时，它可能是合理计划。": "A sequential scan is not an error. It can be reasonable for a small table or when most rows are needed.",
    "表很大且过滤后只剩很少行时，才值得检查索引和条件。": "Check indexes and filters when the table is large and the filter leaves few rows.",
    "结合过滤条件和现有索引判断，不要只因为看到 Seq Scan 就加索引。": "Judge the filter and existing indexes; do not add an index only because the plan says Seq Scan.",
    "盲目加索引可能没有收益。": "Adding an index blindly may not help.",
    "看实际行数、过滤条件和现有索引后再决定。": "Decide after looking at actual rows, filters, and existing indexes.",
    "一次诊断只接受一条语句，避免后面的写入被前面的查询带过去。": "One diagnosis accepts one statement so a later write is not carried along by an earlier query.",
    "如果整段被执行，可能改动数据。": "Executing the whole text could change data.",
    "拆成单条语句后再诊断。": "Split it into one statement before diagnosing it.",
    "工具不会执行这段文本。": "The tool does not execute this text.",
    "确认文本里只剩一条 SELECT。": "Confirm that only one SELECT remains.",
    "这个连接没有 ON 或 USING。它会按交叉连接解释，有时是有意写的。": "This join has no ON or USING. It is interpreted as a cross join, which is sometimes intentional.",
    "两边行数都大时，结果集会迅速变大。": "When both sides have many rows, the result grows quickly.",
    "如果本意是等值连接，补上连接条件后再比较结果。": "If an equijoin was intended, add the condition and compare the results.",
    "补错条件会改变结果集。": "A wrong condition changes the result.",
    "核对连接键，并用同一批数据比较行数。不写提升比例。": "Check the join keys and compare row counts on the same data. Do not state a speedup.",
    "调用方如果只需要少数列，会多读数据。是否多余取决于业务。": "Selecting every column reads extra data when the caller needs only a few. Whether that matters depends on the caller.",
    "列很多或含大字段时，I/O 会升高。": "I/O increases when there are many columns or large values.",
    "候选改写是列出实际使用的列。": "A candidate rewrite lists only the columns that are used.",
    "漏列会改变结果，不能直接替换生产 SQL。": "Omitting a column changes the result, so this cannot replace production SQL directly.",
    "对照调用方使用的字段后，再用 EXPLAIN 比较。": "Compare EXPLAIN after checking the columns the caller uses.",
    "以 % 开头的 LIKE 通常用不上普通 B-Tree 索引。": "A LIKE pattern that starts with % usually cannot use an ordinary B-tree index.",
    "表变大后，这个条件可能变成大范围扫描。": "As the table grows, this predicate can scan a large range.",
    "候选方案是改写匹配方式，或评估专门的文本索引。": "A candidate is to change the match or evaluate a text search index.",
    "改写可能改变匹配结果。": "A rewrite can change which rows match.",
    "用同一批参数比较原 SQL 和候选 SQL 的结果集。": "Compare the original and candidate results with the same parameters.",
    "大 OFFSET 仍要扫描并丢弃前面的行。": "A large OFFSET still scans and discards earlier rows.",
    "页码越往后越慢。": "Later pages get slower.",
    "候选方案是用上一页的排序键做范围查询。": "A candidate is to page with the previous sort key.",
    "结果顺序和缺页行为可能变化。": "Order and missing-row behavior can change.",
    "在相近数据量上比较两版 EXPLAIN ANALYZE，并核对结果集。": "Compare EXPLAIN ANALYZE and the result sets on a similar amount of data.",
    "普通 B-Tree 索引通常不能直接服务被函数包住的列。": "An ordinary B-tree index usually cannot serve a column wrapped in a function.",
    "过滤选择性高时，可能退化为扫描更多行。": "A selective filter may still scan more rows.",
    "候选方案是表达式索引，或把数据改成可直接比较的形式。": "A candidate is an expression index, or storing the value in a directly comparable form.",
    "表达式索引会增加写入成本。": "An expression index adds write cost.",
    "先看现有索引，再用 EXPLAIN 确认是否出现 Index Scan。": "Check existing indexes, then use EXPLAIN to see whether an Index Scan appears.",
    "估算行数和实际行数相差超过 10 倍。": "Estimated rows and actual rows differ by more than ten times.",
    "优化器可能因此选错连接或扫描方式。": "The planner may choose the wrong join or scan because of that.",
    "先更新统计信息，再重新 EXPLAIN ANALYZE。": "Update statistics, then run EXPLAIN ANALYZE again.",
    "统计信息变化后计划可能改变，需要重新验证。": "The plan can change after statistics change and must be checked again.",
    "比较 ANALYZE 前后的同一条 SQL。": "Compare the same SQL before and after ANALYZE.",
    "计划文本里的 shared read 明显高于 shared hit。这是当时的缓存现象，不是稳定的耗时结论。": "shared read is much higher than shared hit in the plan text. That is a cache observation, not a stable timing conclusion.",
    "冷缓存或大范围读取都会出现这种情况。": "A cold cache or a large read can both look like this.",
    "在相近负载下再取一次 EXPLAIN ANALYZE，确认不是偶发的冷启动。": "Take another EXPLAIN ANALYZE under a similar load to see whether this was a cold start.",
    "不能据此直接加索引。": "Do not add an index from this observation alone.",
    "比较两次实际时间，不把 read 的差值写成提升比例。": "Compare the two actual times. Do not turn the difference in reads into a speedup.",
    "扫描之后丢掉的行数超过保留行数的 10 倍。这是计划文本里的证据，不是已经变慢的结论。": "Rows removed after the scan exceed the kept rows by more than ten times. This is evidence in the plan, not a conclusion that it is slow.",
    "条件选择性可能很差，或者统计信息过时。": "The predicate may not be selective, or the statistics may be stale.",
    "先核对过滤条件能否更早缩小范围，再用 EXPLAIN ANALYZE 比较。": "Check whether the filter can reduce rows earlier, then compare EXPLAIN ANALYZE.",
    "改写条件可能改变结果集。": "Changing the predicate can change the result.",
    "比较改写前后的结果集和实际时间，不写提升比例。": "Compare result sets and actual time. Do not state a speedup.",
    "这个节点的独占计划成本占整棵计划的一半以上。数字来自规划器估算，不是实测耗时。": "This node's exclusive planner cost is more than half of the plan. The number is an estimate, not measured time.",
    "读计划时可以先看这个节点，但估算成本高不等于查询已经变慢。": "Read this node first, but a high estimate does not mean the query is slow.",
    "用 EXPLAIN ANALYZE 的实际时间核对，再决定要不要改索引或 SQL。": "Check actual time with EXPLAIN ANALYZE before changing an index or the SQL.",
    "只按估算成本改索引可能没有收益。": "Changing an index from estimated cost alone may not help.",
    "比较两次 EXPLAIN ANALYZE 的实际时间，不把估算成本差写成提升比例。": "Compare actual time from two EXPLAIN ANALYZE runs. Do not turn the estimate gap into a speedup.",
    "解析器没有得到完整语句，后续诊断没有可靠结构。": "The parser did not get a complete statement, so later diagnosis has no reliable structure.",
    "不能在错误 SQL 上给出优化结论。": "Do not draw an optimization conclusion from invalid SQL.",
    "先修正语法。": "Fix the syntax first.",
    "用数据库的语法检查确认语句。": "Check the statement with the database parser.",
    "MVP 只实现 PostgreSQL 规则，避免把其他数据库的计划误判成同一套结论。": "Only PostgreSQL rules are implemented, so another database's plan is not judged with the same conclusions.",
    "不会给出跨数据库的优化承诺。": "No cross-database optimization promise is made.",
    "使用 postgres。": "Use postgres.",
    "确认 EXPLAIN 来自 PostgreSQL。": "Confirm that the EXPLAIN output comes from PostgreSQL.",
    "等值条件放在前面，排序列放在后面，只是候选顺序。": "Equality columns come before sort columns. This is only a candidate order.",
    "索引增加写入和存储成本，也不能保证变快。": "An index adds write and storage cost and does not guarantee a speedup.",
    "在测试库创建后比较 EXPLAIN ANALYZE，确认仍返回相同结果。不要在生产直接创建。": "Create it on a test database, compare EXPLAIN ANALYZE, and confirm the same result. Do not create it directly in production.",
    "诊断不会给出变快比例。": "The diagnosis does not state a speedup.",
}

PATTERNS = []

TEXT = {
    "zh": {
        "meta.ready": "当前语言是中文。MCP 端点是 /mcp，供 Spring AI Streamable HTTP 客户端连接。",
        "mcp.instructions": "工具只读或只记录，不执行日志命令，不连接生产数据库，也不把推测写成事实。",
        "mcp.invalid": "请求无效",
        "mcp.protocol": "不支持的 MCP 协议版本",
        "mcp.arguments": "工具参数必须是对象",
        "mcp.json": "请求不是 JSON",
        "mcp.method": "不支持的 MCP 方法",
        "tool.sql": "诊断一条 PostgreSQL 语句和可选的 EXPLAIN 文本。不连接数据库，也不写变快比例。",
        "tool.sql.result": "诊断不会给出变快比例。",
    },
    "en": {
        "meta.ready": "The current language is English. The MCP endpoint is /mcp for a Spring AI Streamable HTTP client.",
        "mcp.instructions": "Tools only read or record. They do not run log commands, connect to production databases, or treat inferences as facts.",
        "mcp.invalid": "Invalid request",
        "mcp.protocol": "Unsupported MCP protocol version",
        "mcp.arguments": "Tool arguments must be an object",
        "mcp.json": "Request is not JSON",
        "mcp.method": "Unsupported MCP method",
        "tool.sql": "Diagnose one PostgreSQL statement and optional EXPLAIN text. It does not connect to a database or state a speedup.",
        "tool.sql.result": "The diagnosis does not state a speedup.",
    },
}
