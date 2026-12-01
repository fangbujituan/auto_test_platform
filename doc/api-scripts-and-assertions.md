# 接口前后置脚本与断言

接口详情与接口用例共用 Python 前置脚本、后置脚本和可视化断言编辑器。发送使用当前编辑内容，不需要先保存。接口保存写入 `apis`；新用例独立保存脚本与断言快照，之后修改源接口不会覆盖这些快照。旧用例未覆盖的配置继续继承源接口，显式编辑保存后独立生效。其余请求字段仍沿用已有的差异覆盖规则。

## 执行顺序

前置脚本 → 变量替换 → 最终请求校验 → HTTP（及已配置的重试）→ extracts 提取 → 后置脚本 → 可视化断言 → 汇总结果。前后置脚本各执行一次，不随 HTTP 重试重复执行。

前置脚本失败或断言失败时不发送请求。网络错误无响应时跳过后置脚本。4xx/5xx 是有效 HTTP 响应，仍执行后置脚本和断言。后置脚本异常保留响应和已产生的日志，继续独立的表格断言。任何脚本异常均使步骤为 error；断言不满足为 failed。所有检查通过才为 passed；没有实际执行任何检查为 unverified。禁用的断言不执行。

脚本输出变量仅在当前步骤验证通过时提交给后续步骤，失败时清除同名旧变量；不写入环境变量数据库。表格断言可引用当前步骤的提取/脚本变量。前置脚本可读取环境与已验证步骤变量。变量替换使用 `{{name}}`。

## Python 接口

第一版是受限 Python 语法解释器（`bounded-ast-v1`），不是完整 CPython 执行环境。支持赋值、字典/列表/下标、算术和比较、if、for、f-string、assert；不支持 import、函数/类定义、while、任意属性反射、文件、网络、进程或第三方包。用户代码不经过 Python `eval`/`exec`，由 AST 白名单解释器在可终止的独立进程执行；受总运行取消、脚本时间、操作步数、数据体积和日志体积约束。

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
- 常用函数：`len/str/int/float/bool/min/max/sum/sorted/abs/round/range`，字典 `get/keys/values`，字符串 `lower/upper/strip/startswith/endswith/split/replace/join`。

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
