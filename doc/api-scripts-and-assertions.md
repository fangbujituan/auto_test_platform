# 接口前后置脚本与断言

接口详情与接口用例共用 Python 前置脚本、后置脚本和可视化断言编辑器。发送使用当前编辑内容，不需要先保存。接口保存写入 `apis`；新用例独立保存脚本与断言快照，之后修改源接口不会覆盖这些快照。旧用例未覆盖的配置继续继承源接口，显式编辑保存后独立生效。其余请求字段仍沿用已有的差异覆盖规则。

前置脚本编辑器右侧提供可搜索的常用模板：等待时间、连接数据库、设置变量、设置请求头、设置请求参数、时间戳与 UUID、生成签名、调试日志。选择模板后可预览代码，调整等待毫秒数或选择项目数据库连接，再插入到脚本末尾。插入保留已有内容与启用状态，可通过编辑器撤销；返回模板列表可继续选择其他模板。窄屏下模板面板排列在编辑器下方。模板插入的是普通 Python 脚本，保存格式不变，不需要新增数据库迁移。

## 执行顺序

前置脚本 → 变量替换 → 最终请求校验 → HTTP（及已配置的重试）→ extracts 提取 → 后置脚本 → 可视化断言 → 汇总结果。前后置脚本各执行一次，不随 HTTP 重试重复执行。

前置脚本失败或断言失败时不发送请求。网络错误无响应时跳过后置脚本。4xx/5xx 是有效 HTTP 响应，仍执行后置脚本和断言。后置脚本异常保留响应和已产生的日志，继续独立的表格断言。任何脚本异常均使步骤为 error；断言不满足为 failed。所有检查通过才为 passed；没有实际执行任何检查为 unverified。禁用的断言不执行。

脚本输出变量仅在当前步骤验证通过时提交给后续步骤，失败时清除同名旧变量；不写入环境变量数据库。表格断言可引用当前步骤的提取/脚本变量。前置脚本可读取环境与已验证步骤变量。变量替换使用 `{{name}}`。

## 统一变量引用

接口调试、已保存接口、接口用例、批量执行和自动化 HTTP 步骤共用同一套变量解析。编辑和保存时保留 `{{变量名}}`，执行时先运行前置脚本，再替换请求中的引用。`{{token}}` 和 `{{ token }}` 等价；中文、下划线、点、连字符名称可按完整名称引用，例如 `{{api-host}}`、`{{service.name}}`。点不表示对象属性访问。

| 位置 | 示例与行为 |
| --- | --- |
| 基础 URL、接口路径、环境前置 URL | `{{base_url}}`、`/users/{{user_id}}`；完整 URL 和相对路径均在解析后执行目标校验 |
| Headers、项目全局参数（Header） | `Authorization: Bearer {{token}}`；最终值使用文本，数字和布尔变量也可引用 |
| Params、Body 表单 | 字段值填 `{{user_id}}`；选数字或布尔类型时也会保留变量引用，到执行时解析 |
| JSON Body | `{"id": {{user_id}}, "data": {{payload}}}`；递归处理对象和数组中的值 |
| Raw Body | `user={{user_id}}`，支持普通文本内插值 |
| 断言配置、提取表达式和提取默认值 | 如期望值 `{{expected_code}}`、JSONPath `$.items[{{index}}].id`；缺失的必需变量会报错 |
| 自动化条件、循环次数、遍历数据、等待时间 | 对应配置可引用运行变量；解析后的类型和取值仍须符合该步骤要求 |
| 数据库步骤的绑定参数 | `{"id":"{{user_id}}"}`；SQL 使用 `:id`，变量引用放在参数值中 |
| 请求鉴权配置、重试幂等键 | 引用变量后仍遵循原有凭证授权、目标限制和重试规则 |

JSON 编辑器支持变量引用语法：值可直接写 `{{user_id}}`，例如 `{"id": {{user_id}}}`；整个 Body 可写成 `{{payload}}`。引用自动显示蓝色，支持保存、重新打开、复制、撤销和快捷键。旧的 `{"id":"{{user_id}}"}` 写法继续兼容，完整引用回显为不带引号的形式。当一个值恰好是单个引用时，保留变量原类型：脚本写入的数字、布尔值、对象、数组和 `null` 不会被强制转成字符串。与其他文字拼接时仍使用 JSON 字符串，例如 `"user-{{user_id}}"`。除变量值外，其余内容遵循 JSON 语法，字段名仍需双引号。

编辑器将引用转换为兼容的占位符数据后保存，变量实际值仅在服务端执行时解析。引号、换行等由最终 JSON 序列化处理，不把变量内容当代码执行。缺逗号、未闭合括号等 JSON 格式错误仍会阻止保存和发送，避免使用编辑前的旧请求体。URL、Header、Params、表单及 JSON / Raw Body 的变量显示为蓝色文字；引用内不增加边距或字距，输入框的字体与光标保持一致。

环境管理中的变量值保持文本类型；需要数值、布尔值或结构化 JSON 时，在前置脚本中显式转换和导出：

```python
ctx.variables.set("user_id", int(ctx.variables.get("user_id", "1001")))
ctx.variables.set("enabled", True)
ctx.variables.set("payload", {"name": "测试用户", "tags": ["demo"]})
```

同名变量优先级由高到低为：当前前置脚本写入值、此前验证通过步骤的运行变量、执行参数/数据行变量、所选环境变量、项目全局变量。不选环境时仅加载全局变量和历史未绑定环境的变量，不读取其他环境。变量缺失默认阻止执行并报告变量名，不用空字符串替代。

脚本通过 `ctx.variables.get(...)` 读取、`ctx.variables.set("name", value)` 导出；普通 Python 局部赋值不会自动导出。脚本源码、SQL 原文、说明字段和对象字段名不做模板替换。变量值中的另一个 `{{...}}` 不会递归展开，避免数据被再次解释为模板。后置脚本变量可用于本次断言与验证通过后的后续步骤，不能改变已经发送的请求。

## Python 接口

执行器使用受限 Python 语法解释器（`bounded-ast-v1`），不是完整 CPython 执行环境。支持赋值、字典/列表/下标、算术和比较、if、for、f-string、assert；不支持 import、函数/类定义、while、任意属性反射、文件、任意网络访问、进程或第三方包。数据库访问仅通过下述受控查询接口。用户代码不经过 Python `eval`/`exec`，由 AST 白名单解释器在可终止的独立进程执行；受总运行取消、脚本时间、操作步数、数据体积和日志体积约束。

前置示例：

```python
ctx.variables.set("timestamp", ctx.utils.timestamp())
ctx.request.headers["X-Request-ID"] = ctx.utils.uuid()
ctx.request.params["page"] = 1
ctx.log("请求准备完成")
```

前置可修改 `ctx.request.headers`、`params`、`body` 的下标内容，不允许修改目标域名、HTTP 方法、权限和执行策略。URL 仍由原请求和模板变量决定，并经过已有目标域名校验。

后置示例：

```python
body = ctx.response.json()
ctx.assert_equal(ctx.response.status_code, 200, "HTTP 状态")
ctx.assert_equal(body["code"], 0, "业务成功")
ctx.variables.set("order_id", body["data"]["id"])
ctx.log("HTTP 耗时", ctx.response.elapsed_ms)
```

`ctx.response` 还提供只读 `headers`、`body`、`body_raw`、`size`。响应副本的修改不会改变原始执行证据；直接赋值响应字段会报错。

- `ctx.variables.get(name, default=None)`：读变量；`ctx.variables.set("name", value)`：写运行变量，名称必须是字符串字面量和有效标识符，方便执行前检查依赖。
- `ctx.check(condition, name)`、`ctx.assert_equal(actual, expected, name)`：记录检查；原生 `assert condition, "名称"` 同样记录结果，失败后继续其他检查。
- `ctx.log(*values)` / `print(*values)`：带行号日志，经运行报告统一脱敏。
- `ctx.utils.timestamp()`：Unix 秒；`uuid()`：随机 UUID。
- `ctx.utils.json_dumps(value)`、`json_loads(text)`、`sha256(text)`、`hmac_sha256(key, text)`。
- `ctx.wait(milliseconds)`：等待有限的非负毫秒数；布尔值、负数、非数字或单次等待达到脚本总超时会报错。等待与代码、数据库查询合计受 `API_SCRIPT_TIMEOUT` 限制（默认 3 秒，包含进程启动），多次等待不会重置预算；支持运行取消。长等待建议使用自动化中的等待步骤。
- `ctx.db.query(connection_id, sql, params={})`：通过当前项目配置的连接执行单条参数化 `SELECT`，返回 `{rows, row_count, affected_rows}`。即使连接配置可写，脚本查询也强制只读；最多 500 行并受脚本数据大小限制。使用 `:name` 绑定具名参数，不在 SQL 中拼接变量。连接使用 `API_ENGINE_PROJECT_POLICIES` 的 `database_connections`，与自动化数据库步骤共用来源；未配置连接时不能插入数据库模板。`GET /api/projects/<id>/apis/script-database-connections` 沿用接口的登录与项目读取权限，仅返回连接 ID、名称，凭证不进入脚本或浏览器。
- 常用函数：`len/str/int/float/bool/min/max/sum/sorted/abs/round/range`，字典 `get/keys/values`，字符串 `lower/upper/strip/startswith/endswith/split/replace/join`。

数据库查询示例（`reports` 需由管理员在当前项目配置；按需替换表、列与参数）：

```python
result = ctx.db.query("reports", "SELECT id FROM orders WHERE id = :id", {"id": ctx.variables.get("order_id")})
ctx.variables.set("query_result", result["rows"])
ctx.wait(500)
```

连接错误、非法 SQL、查询超时沿用脚本失败处理，前置阶段失败时不会发送请求；查询变量也遵循当前步骤验证成功后才提交的规则。

脚本结构：`{"language":"python","enabled":true,"code":"..."}`；空对象/空代码不执行。断言沿用 `{type, name, config, enabled}`，缺省 enabled 为 true。期望值按 JSON 类型比较，不把字符串 `"0"` 转为数字 `0`。

## 部署配置与升级

限制默认值只在 `app/config/api_scripts.py` 定义，统一配置层读取 `.env` / 部署环境变量，业务代码消费配置；对应参数已加入 `.env.example`：

| 参数 | 默认值 |
| --- | --- |
| API_SCRIPT_TIMEOUT | 3 秒（包含独立进程启动） |
| API_SCRIPT_MAX_SOURCE_BYTES | 32768 |
| API_SCRIPT_MAX_STEPS | 10000 |
| API_SCRIPT_MAX_VALUE_BYTES | 262144 |
| API_SCRIPT_MAX_LOG_BYTES | 16384 |

新数据库建表自动包含脚本列。已有数据库须在部署新代码前执行增量迁移；仅增加 `apis.pre_script` 和 `apis.post_script` 两个可空 JSON 列，不重写原接口、用例和历史数据，可重复执行：

```bash
# 通过部署环境设置 API_SCRIPT_DATABASE_URI 为目标数据库 SQLAlchemy URI
venv/bin/python -m app.migrations.api_scripts_migration
```

迁移不自动读取 `.env` 或选择数据库。脚本与断言属于用户业务数据，保存数据库；执行限制属于部署配置，不存进用户脚本。
