# 路线

## 远程仓库

- 仓库：https://github.com/wangcheng-coder/AI-SQL-Doctor
- `main` 已推送初始提交 `69237b5`。
- CI 工作流是 `.github/workflows/ci.yml`，只安装项目并运行 `pytest`。
- 首次推送的运行已成功：https://github.com/wangcheng-coder/AI-SQL-Doctor/actions/runs/44689653062
- Milestone「0.2 下一步」跟踪下面三个 Issue：
  - #1 只读连接测试库执行 EXPLAIN
  - #2 对照现有索引后再给候选
  - #3 保存诊断历史并比较两次计划
## 已完成：0.1.0

PostgreSQL SQL 解析、EXPLAIN 文本解析、基础诊断、候选索引和诊断报告。

## 下一步

0.1.1 已完成的部分写在变更记录里。仍未完成的是需要真实数据库或仍未替换存储的部分。

1. 只读连接测试库，执行 EXPLAIN，不允许 INSERT、UPDATE、DELETE、DDL。
2. 读取现有索引后再生成候选，避免建议重复索引。
3. 保存诊断历史，并排比较两次计划。没有实际耗时就不写提升比例。

## 暂不做

自动创建索引，自动改写生产 SQL，以及一套规则覆盖所有数据库。

## 0.1.2

借鉴 [pev2](https://github.com/dalibo/pev2) 的计划成本分布，以及 pgMustard 不把小表顺序扫描当成错误的做法。独占成本占比只作为估算提示，仍然不写提升比例。

## 0.1.3

JSON 计划和文本计划使用同一套节点。多条语句会被拒绝。

## 0.1.4

没有连接条件时给出提示，仍然不写提升比例。

## 0.1.5

缓存读入只作为计划文本中的提示。

## 0.1.6

Spring AI 通过 MCP 获取诊断。诊断不连接数据库，也不写提升比例。

## 0.1.7

配置从 Nacos 读取。镜像由 GitHub Actions 发布到 GHCR。

## 0.1.8

提供统一控制台 `/`。页面只调用本服务接口。

## 0.1.10

`SELECT *` 加上 `JOIN` 会单独提示列变宽和同名列分不清来源。仍然不写提升比例，也不改写生产 SQL。

## 0.1.11

顶层 `ORDER BY` 没有 `LIMIT` 时给出提示。窗口函数里的排序不算。仍然不写提升比例，也不改写生产 SQL。

## 0.1.12

`DELETE` 或 `UPDATE` 没有 `WHERE` 时单独提示。工具仍然不执行语句，也不写提升比例。
