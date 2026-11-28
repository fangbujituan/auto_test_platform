# ATP API 引擎 v2 平台接入与切换

本说明对应 `app/services/api_engine_host.py`、`app/routes/api_engine.py` 与 `app/models/api_engine_run.py`。核心规格和离线用法见 [引擎 README](../app/engine/api_engine/README.md)，整体交付范围见 [交付记录](api-engine-upgrade-delivery.md)。完整平台统一使用 `pip install -r requirements.txt` 安装运行依赖，其中已包含 API 引擎核心与平台运行依赖子集。默认配置模板见 `.env.example`。实现默认关闭新执行入口；本文的测试均未调用真实业务接口，也未部署或切换生产流量。

## 配置与授权

| 环境变量 | 默认值 | 含义 |
|---|---|---|
| `API_ENGINE_V2_ENABLED` | `false` | 切换受管 API 执行；查询结果的消费者应先升级 |
| `API_ENGINE_STORAGE_KEY` | 无 | 必须显式提供 Fernet 密钥，用于加密接受时的有效输入 |
| `API_ENGINE_DOMAIN` | `atp` | 共享数据库中的执行域和容量作用域 |
| `API_ENGINE_WORKER_ENABLED` | `true` | 是否在当前应用进程中启动固定数量的 worker |
| `API_ENGINE_CONCURRENCY` | `2` | 当前执行域允许同时运行的数量，数据库条件更新控制 |
| `API_ENGINE_CAPACITY` | `100` | 等待与执行中的运行总上限；满额提交返回 429 |
| `API_ENGINE_IDEMPOTENCY_SECONDS` | `86400` | 接受时固定的幂等有效期 |
| `API_ENGINE_LEASE_SECONDS` | `30` | worker 所有权租约；过期后恢复状态，不重执行业务 |
| `API_ENGINE_MAX_TIMEOUT` | `300` | 运行硬预算上限，单位秒 |
| `API_ENGINE_SYNC_WAIT_SECONDS` | `10` | 同步接口对已有运行或无空闲槽位时的等待上限 |
| `API_ENGINE_MAX_INPUT_BYTES` | `4000000` | 原始规格与有效配置快照分别适用的 JSON bytes 上限 |
| `API_ENGINE_PROJECT_POLICIES` | `{}` | 以项目 ID 字符串为键的宿主授权策略 JSON |

`/run` 能立即领取运行时，会等待其自身运行预算，**不受 10 秒等待配置限制**。长期运行建议用 `/submit` 后轮询。`capabilities.host.sync_wait_scope` 明确返回此范围。

密钥应来自部署密钥管理，不从个人登录、浏览器 Cookie 或本机凭证自动取得。可在受控环境用 `Fernet.generate_key()` 生成。当前没有多密钥解密或在线密钥轮换协议；更换密钥前应处理在途运行与旧加密输入保留要求。更换密钥会使旧输入不可解密、同键有效规格摘要无法匹配，不应通过轮换解决幂等冲突。

新宿主默认只允许 `GET/HEAD/OPTIONS`，不允许业务重试或取消后清理。保存过的 POST 接口也不会因此取得执行权限，开启 v2 前必须给项目显式授权所需方法。以下是一个示意策略，实际 origin、方法、凭证及扩展由项目负责方配置：

```json
{
  "42": {
    "allowed_origins": ["https://api.example.test"],
    "allowed_methods": ["GET", "HEAD", "OPTIONS", "POST"],
    "allow_retries": false,
    "allow_cleanup_on_cancel": false,
    "credential_refs": [],
    "limits": {"timeout": 60, "max_instances": 100}
  }
}
```

未配置 `allowed_origins` 时，从该项目已保存的 API、TestCase、所选环境前置 URL 推导 origin；模板只使用可信项目变量解析。调用者提交的初始变量不能扩展目标授权。未选择环境时，只加载未绑定环境的变量，不合并所有环境。

默认插件白名单为 `status_code/json_path/text_contains/response_time/header/json_subset/diff/json_schema/response_compare/regex`，断言、提取、轮询均受授权约束。规格未填写插件版本时，宿主在接受时绑定当前注册版本；排队后版本发生不兼容变化会在执行预检失败，零业务请求。平台程序可在 worker 启动前向 `app.extensions["api_engine_auth_providers"]` 和 `app.extensions["api_engine_observers"]` 注入可信扩展；规格本身不能注册代码或覆盖宿主策略。

## HTTP 契约

以下路径均以 `/api/api-engine` 为前缀。用户接口沿用平台登录认证，并额外核对运行实际所属项目的成员和读/执行权限。Agent 使用相同契约，不提供另一套绕过授权的入口。

| 方法与路径 | 行为 |
|---|---|
| `GET /capabilities` | 规格、已安装能力、宿主开关与预算 |
| `POST /validate` | 校验规格与宿主授权；不执行目标 HTTP、token 兑换或被测数据库读取 |
| `POST /preview` | 返回经过脱敏的有效计划；同样没有业务请求 |
| `POST /submit` | 接受后返回 202 和 `run_id`；复用终态时返回 200 |
| `POST /run` | 同步尝试执行；未取得终态时仍返回 202 和 `run_id` |
| `GET /runs/{run_id}` | 运行状态、门禁和报告状态 |
| `GET /runs/{run_id}/result` | 状态及已持久化结果；运行中内容为临时证据 |
| `POST /runs/{run_id}/cancel` | 按运行 ID 请求取消；等待中直接取消，执行中先进入 `cancelling` |

提交、校验、预览使用同一信封，拒绝未知宿主字段。提交/运行必须提供 `Idempotency-Key` 请求头，或信封中的 `idempotency_key`；请求头优先。

```json
{
  "project_id": 42,
  "environment_id": null,
  "spec": {
    "schema_version": "2.0",
    "name": "health-check",
    "mode": "verify",
    "limits": {"timeout": 30},
    "requests": [{
      "step_id": "health",
      "method": "GET",
      "url": "https://api.example.test/health",
      "assertions": [{"type": "status_code", "config": {"expected": 200}}]
    }]
  }
}
```

成功信封为 `{"code":0,"data":{...}}`；提交结果包含 `accepted/reused/run_id/state/lifecycle/verdict/report_status/gate/effective_mode`。失败返回结构化 `error.code/message/details`，权限失败为 401/403，规格失败 422，幂等冲突或过期 409，容量满 429，缺少存储密钥或入口关闭 503。

幂等作用域为 **执行域 + 项目 + 执行身份 + 提交键**。同键、同有效配置复用原运行；不同配置拒绝。项目变量、环境、策略变化也可能改变有效配置。键过期返回 `idempotency_key_expired` 并保留原 `run_id`；新的主动执行应使用新键。请求响应丢失时保留原键重试，不能因为网络失败就自动换键重做业务。

只有 `gate=passed` 才表示门禁通过，不能依据 `finished/completed` 或收到 HTTP 响应推断通过。执行生命周期、验证结论和报告状态独立表达。最终事务确认前公开的 `gate` 始终为 `blocked`、`report_status` 为 `pending`；没有证据的旧结果为 `unknown`，没有统计分母显示 `N/A`。

## 持久化、截止时间与故障恢复

新增四张表：`api_engine_host_states`、`api_engine_runs`、`api_engine_steps`、`api_engine_attempts`。运行保存加密有效输入、HMAC 规格摘要、身份范围、有限幂等期、版本、worker token 与租约；步骤和尝试按稳定 ID 去重。MySQL 加密输入列使用 `MEDIUMTEXT`。

业务开始前先取得必需报告存储确认。attempt 开始、结束、步骤及临时报告逐步持久化；最终终态、容量释放与兼容统计投影在同一事务完成，使用 worker token、有效租约和取消状态条件更新。取消先于最终提交时，最终结果不能覆盖为通过。

执行中的 HTTP/可信阻塞扩展、所有权探测、报告写入与最终终态事务均由 `RunControl` 监督隔离进程，使用同一剩余硬预算。最终落库超时或确认丢失时，不追加预算查询或强行发布结果，而返回最后确认的活动状态及 `run_id`。之后查询可能发现已提交终态；没有完成事务则在租约失效后标记 `interrupted/outcome_unknown`，保留持久化证据和未开始实例，不重新执行业务。

提交、鉴权、配置解析、领取、状态查询、租约恢复及旧页面投影查询属于控制面 SQL，不包含在业务运行的硬预算中。部署时应分别配置数据库连接/读写/锁等待超时与 Web 服务请求超时；当前代码不承诺这些 HTTP 控制面操作具有引擎的硬截止保证。取消和进程终止不能撤销已经发生的远端副作用。

每应用实例启动固定 worker 线程，数据库容量与领取约束覆盖同域多进程。`stop_api_engine_host(app, timeout=5)` 设置停止信号、阻止新领取及下一次业务发送（包括 cleanup）、终止受监督的阻塞调用并等待 worker 退出。已注册 `atexit` 正常退出钩子；WSGI/进程管理器的退出钩子也可显式调用同一函数，无需替换服务器信号处理。停止后的未确认运行保留活动记录，租约恢复时记为 unknown，不发布通过。返回 `False` 表示线程尚未全部退出，不能把等待超时当作已完成退出；进程强制终止仍依赖下一实例的租约恢复。

## 旧入口和统计

开关关闭时保留旧执行路径。开启后 inline、已保存 API、TestCase、手工自动化、Webhook、cron 进入同一核心管道。API 调试默认 `debug`，回归默认 `verify`；显式零断言调试只表示未验证。

已保存 API 的 `/test` 在 `debug` 模式下遇到相对路径且无法解析出基础 URL 时，返回 HTTP 200、`code=0` 和 `data.execution_status="not_executed"`，提示填写基础 URL 或选择配置了前置 URL 的环境。此结果的 `success`、`passed` 为 false，`gate="blocked"`，没有被测响应或 `run_id`；不发送请求、不创建运行记录、不轮询。前端对明确缺少地址的配置提前提示。`verify` 模式及非法协议、凭证 URL 等配置继续按校验失败处理，不自动使用 ATP 页面地址作为被测服务地址。

- 保存 API `/test`、`/run-sequence`、手工自动化与 Webhook 在 `execution_version="2.0"` 时返回异步运行，并要求提交键。旧同步调用仍返回兼容投影，并附加新语义；未完成时必须按返回的 `run_id` 查询。
- TestCase 保持同步接口和 TestResult 投影，检查真实项目权限，批量输入不允许跨项目上下文，保留输入顺序。
- 自动化取消必须携带 `run_id`，单凭 `task_id` 不会伪造完成。Webhook token 仅授权所属任务，执行身份为任务作用域；后续用户查询仍须有项目权限。
- 每应用只有一个 `automation_scheduler`。cron 使用 APScheduler 实际计划时刻，以及任务内容/修订生成幂等键；重复 occurrence 复用运行，旧修订回调被拒绝。重启恢复未来计划，不补执行业务结果未知的旧运行。
- 自动化运行只生成 TaskExecution/Detail 兼容统计；TestCase 运行只生成 TestResult；inline/已保存 API 调试不额外写旧统计。规范运行记录是 gate 和验证统计的依据，避免同一运行重复计数。
- 现有 `quality_metrics.py` 继续使用 TestResult，范围是 API TestCase 趋势；它不是所有新引擎运行的完整仪表盘。历史自动化统计使用规范 run 的 pass rate/completeness，无证据值保持空。

前端先读 capabilities，再选择新入口。提交键和接受后的 run_id 存在当前用户的 sessionStorage 中，网络不确定时保留；页面通过有界、可停止的轮询恢复运行。卸载页面会停止轮询，不等于取消后台任务。响应 false/null 和缺失状态码按原值展示，不补成 200。

旧版单接口 `/test` 同步 POST 的浏览器等待上限为 330 秒，覆盖引擎 300 秒硬预算与结果回传余量；其他请求继续使用 10 秒超时，新版仍通过短提交和轮询获取结果。同步请求超时不会自动重发。真实传输结果使用引擎的脱敏、可 JSON 序列化投影，字节内容按 UTF-8 文本或带编码信息的 base64 返回。

## 迁移与回退顺序

1. 先发布能读取新语义的后端消费者和前端，保持 `API_ENGINE_V2_ENABLED=false`。核对策略、密钥及目标环境；默认只读方法会拒绝尚未授权的 POST/DELETE。
2. 对明确指定的数据库执行增量迁移。脚本不加载个人 `.env`，不自动选择开发库：

   ```sh
   API_ENGINE_DATABASE_URI='<explicit SQLAlchemy URI>' venv/bin/python -m app.migrations.api_engine_migration
   ```

   迁移可重入，创建四表、检查列与唯一约束，必要时将 MySQL 旧 `TEXT` 输入列扩为 `MEDIUMTEXT`。缺少必需列或约束会失败，不自动编造修复。应用 `create_app` 也会检查并执行此增量迁移，应在切换前确认运行账号权限。
3. 在隔离环境运行本文验收，再启用指定部署的 v2 开关；先 validate/preview 后提交测试运行，核对接受、查询、取消、故障恢复与统计。
4. 回退前停止新提交和 cron 触发，等待或按 run_id 取消在途运行，再关闭新执行开关。保留新增表、密钥和新结果读取能力。旧未知运行不能转换成一次新的旧引擎调用；回退不会删除证据或反向迁移表。

没有自动数据保留/清理作业；过期幂等记录仍保留用于审计和拒绝误复用，需单独制定保留策略。

## 可复现验证

以下命令在已安装完整平台运行依赖的虚拟环境中执行，额外安装测试依赖。若只准备最小 API 引擎平台验收环境，应安装 `requirements-engine-host.txt` 和 `requirements-engine-test.txt`；host 文件只是运行依赖子集，不自带 pytest，也不替代完整平台安装。

```sh
venv/bin/python -m pip install -r requirements-engine-test.txt
venv/bin/python -m pytest -c pytest-engine.ini -q tests/api_engine/platform/test_host.py
npm --prefix client run test:engine
npm --prefix client run build
venv/bin/python scripts/verify_api_engine_local_mysql.py
```

本机 MySQL 脚本要求已安装 `mysqld`，创建独立 `/tmp` 数据目录，仅打开私有 Unix socket，不使用既有服务、数据库、配置或凭证，退出时关闭实例并删除临时目录。它调用 `verify_api_engine_mysql.py` 创建/删除唯一 `atp_engine_test_*` 库，运行平台事务与只读 MySQL 观察器测试。也可以明确设置 `API_ENGINE_MYSQL_TEST_URL` 和 `API_ENGINE_ALLOW_TEMP_DATABASE=1` 使用获准的专用测试服务器；该账号须能创建并删除测试库及测试用户。

平台测试覆盖加密大输入、可重入迁移、同键并发提交/领取、冲突/过期/容量、跨项目权限、取消竞态、租约恢复无重放、版本绑定、真实阻塞 DB sink/最终 CAS 回收、等价多入口及单一兼容统计来源；业务 transport 均为假实现。当前实际数据库版本和最终结果见交付记录。CI 配置或 SQLite 通过不代表另一 MySQL 版本已完成实测。
