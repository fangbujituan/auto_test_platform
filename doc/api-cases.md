# 从接口保存用例

接口详情页的“保存为用例”创建一条引用该接口的 API 测试用例。名称必填；用例保存在原接口的目录子级，修改用例不修改原接口。请求中与源接口不同的字段保存为覆盖值，其他字段在读取和执行时继承接口的最新配置；`headers`、`params`、`body` 按整个字段替换，不做对象深度合并。新建用例会独立保存断言、前置脚本和后置脚本快照；接口后续修改不会覆盖它们。升级前的用例若未保存这些字段，继续继承源接口，显式编辑并保存后形成独立配置。

勾选“保存响应”时保存当前响应快照；没有响应时留空。响应快照是示例，不会自动生成 `expected_response` 或其他断言。请求参数覆盖、响应示例和真实执行结果分别存储。删除仍有关联用例的源接口会被阻止，应先处理其用例。

## 导入 cURL 后的首次保存

导入 cURL 后保持未保存状态，页面提供“发送”和“保存接口”，保存后才显示“保存为用例”。点击“发送”（或 `Ctrl/⌘+Enter`）直接调试当前请求，不创建或修改接口、用例记录；响应仍在当前页签展示。

点击“保存接口”或按 `Ctrl/⌘+S` 都会弹出目录选择窗，即使已经选过目录也需确认。弹框预填当前目录，未选择时保存到根目录；取消不会创建接口，重复按快捷键也不会跳过确认。确认后保存当前请求和已收到的响应，失败保留草稿及弹框；保存期间继续编辑的内容仍标记为未保存。

## 发送后的响应保存

接口或接口用例收到新的 HTTP 响应后，页签会标记为未保存。按 `⌘S`（Windows/Linux 为 `Ctrl+S`）会同时保存当前请求配置与该响应：接口覆盖 `apis.response_example` 中的响应体，接口用例覆盖 `test_cases.response_snapshot` 中的完整响应对象（包括状态码、响应头、响应体与原始响应文本等已有字段）。接口刷新后仍只恢复响应体；用例恢复完整快照。`false`、`0`、空字符串及 `null` 响应体会按原值保存。

没有新响应时，修改名称或请求配置不会重写已保存响应；连接失败或平台请求失败的错误文本也不会覆盖响应示例。保存失败会保留未保存状态，保存期间收到的下一次响应仍需再次保存。

上述保存通过已有资源 ID 执行 `PUT`，原地更新同一条数据库记录，不追加接口、用例或响应版本。只有新建接口或“保存为用例”会创建资源记录。“发送”产生的运行记录、步骤和用例执行结果属于独立执行历史，可能随执行次数增加，`⌘S` 不会创建这些历史记录。本次响应保存功能沿用现有字段，不需要额外数据库迁移。

## 已有数据库升级

### 字段说明

Params、Headers 和 Body 表单中的“说明”独立保存在接口与用例的 `field_descriptions` JSON 列中，与真实请求值分离。接口及用例的创建、更新、详情和目录树都使用顶层字段，例如：

```json
{"field_descriptions":{"params":{"page":"页码"},"headers":{"X-Version":"客户端版本"},"body":{"quantity":"购买数量"}}}
```

只允许 `params`、`headers`、`body` 三个组，各组必须是字段名到字符串说明的映射。更新时省略该字段保持现有说明，传 `{}` 清空全部说明；空组与空字符串同样可保存。该字段不属于 `request` 或 `request_overrides`，不会发送为 HTTP 参数、请求头或请求体，也不参与脚本变量替换。

新建接口用例时，省略 `field_descriptions` 会快照源接口当前的说明；显式提供时保存提供的说明。之后接口与用例各自编辑、清空，互不影响。旧记录的空列读取为 `{}`，不会把后来新增的接口说明补入旧用例。

已有数据库在部署本次代码前，需要显式设置 `API_FIELD_DESCRIPTIONS_DATABASE_URI` 为目标数据库地址并执行：

```bash
venv/bin/python -m app.migrations.api_field_descriptions_migration
```

迁移只向 `apis` 和 `test_cases` 各增加一个可空的 `field_descriptions` JSON 列，可重复执行，不回填或重写请求、说明、时间和执行历史。支持 MySQL、MariaDB 和 SQLite；不读取 `.env`，不选择默认数据库。新数据库按当前 ORM 初始化即可。

### 接口用例关联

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
venv/bin/python -m pytest app/tests/test_api_field_descriptions.py app/tests/test_api_field_descriptions_migration.py -q
```

测试使用临时 SQLite 文件，覆盖重复迁移、旧数据保留、外键限制和必须显式指定数据库；不会访问运行中的平台数据库。
