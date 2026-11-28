# 从接口保存用例

接口详情页的“保存为用例”创建一条引用该接口的 API 测试用例。名称必填；用例保存在原接口的目录子级，修改用例不修改原接口。请求中与源接口不同的字段保存为覆盖值，其他字段在读取和执行时继承接口的最新配置；`headers`、`params`、`body` 按整个字段替换，不做对象深度合并。断言继承源接口。

勾选“保存响应”时保存当前响应快照；没有响应时留空。响应快照是示例，不会自动生成 `expected_response` 或其他断言。请求参数覆盖、响应示例和真实执行结果分别存储。删除仍有关联用例的源接口会被阻止，应先处理其用例。

## 已有数据库升级

先备份目标数据库，并在应用升级前执行显式迁移。将 `API_CASE_DATABASE_URI` 设置为经确认的目标数据库连接地址后运行：

```bash
python -m app.migrations.api_case_migration
```

脚本不读取 `.env`，没有默认数据库地址；未设置 `API_CASE_DATABASE_URI` 会退出。迁移只向 `test_cases` 增加可空的 `api_id`、`request_overrides`、`response_snapshot` 列，以及 `api_id` 索引和指向 `apis.id` 的 `ON DELETE RESTRICT` 外键，可以重复运行。旧独立接口用例保持 `api_id = NULL`，原有请求、预期值、时间和执行历史不变。

支持 MySQL、MariaDB 和 SQLite。SQLite 初次新增 `api_id` 时直接附带外键；若自定义或不完整迁移已经建有 `api_id` 却没有外键，脚本会明确拒绝，需先审查并重建该表的约束。SQLite 服务连接仍需启用 `PRAGMA foreign_keys=ON` 才会由数据库强制执行外键。

新数据库使用平台初始化流程和当前 ORM 模型建表，无须重复添加这些字段。

## 验证

本地迁移回归可运行：

```bash
venv/bin/python -m pytest app/tests/test_api_case_migration.py -q
```

测试使用临时 SQLite 文件，覆盖重复迁移、旧数据保留、外键限制和必须显式指定数据库；不会访问运行中的平台数据库。
