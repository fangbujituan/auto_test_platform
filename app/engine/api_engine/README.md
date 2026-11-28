# ATP API 执行引擎 2.0

ATP 原有 Spec → Loader → Context → Runner → HTTP/检查 → Reporter 的通用架构继续保留。此次升级补齐执行正确性、可信结果、受管控制及通用扩展。具体业务流程、表名、凭证和忽略字段由宿主注入。

实现状态、验证证据和限制见 [交付记录](../../../doc/api-engine-upgrade-delivery.md)。需求、任务、实现约定分别见 `doc/api-engine-upgrade-{prd,plan,design}.md`；平台接入见 [平台指南](../../../doc/api-engine-platform-guide.md)。历史一期设计保存在 `.kiro/specs/api-engine/`。

## 独立调用

完整平台仍统一使用 `pip install -r requirements.txt` 安装。只独立调用 API 引擎时，可以安装最小核心依赖，不需要 Flask、ORM、个人 `.env` 或 AI 依赖：

```bash
python -m pip install -r requirements-engine.txt
```

Python 脚本使用主入口保护，支持 spawn 子进程：

```python
from app.engine.api_engine import ApiEngine
from app.engine.api_engine.context import ExecutionContext

if __name__ == '__main__':
    engine = ApiEngine(default_reporters=[])
    context = ExecutionContext(policy={'allowed_origins': ['http://127.0.0.1:8080']})
    spec = {
        'schema_version': '2.0',
        'mode': 'verify',
        'requests': [{
            'step_id': 'health', 'method': 'GET', 'url': 'http://127.0.0.1:8080/health',
            'assertions': [{'type': 'status_code', 'config': {'expected': 200}}],
        }],
    }
    print(engine.preview(spec, context=context))  # 零目标 I/O
    # 本地服务准备好后显式执行：
    # result = engine.run(spec, context=context)
    # print(result.to_dict())
```

| 方法 | 语义 |
|---|---|
| `capabilities()` | 返回规格版本、功能和插件名称/版本/参数描述 |
| `validate(spec, context=...)` | 全规格预检，返回 valid/errors；不换 token、不观察数据库 |
| `preview(...)` | 返回预检、稳定实例展开、预算和摘要 |
| `run(spec, context=..., control=..., reporters=...)` | 同步返回 CollectionResult；无效规格在发送前拒绝 |
| `run_file(path, allowed_root=...)` | 读取授权根目录内、大小受限的 JSON，复用同一流水线 |

持久化 `submit/status/cancel/result` 属于平台宿主。HTTP 路径为 `/api/api-engine/`，具体参数与示例见平台指南。

## 规格与变量

默认 `verify` 要求每个 main/check 步骤有显式检查；`debug` 允许无断言，但输出 unverified、gate=blocked。缺变量默认拒绝，只有 debug + allow_missing_variables 才允许保留模板并告警。

- 完整 `{{name}}` 引用保留数字、布尔、对象和 null；字符串内插值编码为文本。
- 变量优先级为已通过步骤的提取值、数据行/初始值、注入的项目/环境值。同名失败提取会使旧值失效。
- 当前步骤断言可使用该步骤待提交的提取值；只有全部必需检查通过才提交下游。
- `body_provided` 区分未提供 Body 与 JSON null；false、0、空字符串、空数组/对象和 DELETE Body 都会真实发送。
- `data_rows × matrix × iterations × targets × requests` 有展开上限。行、轮次、目标的变量和 Cookie 隔离，同链路内共享 Cookie。
- 目标 URL、凭证引用、允许插件和预算上限来自宿主策略，规格不能放宽这些约束。

离线规格样例：`examples/api-engine/chain.json`、`examples/api-engine/compare.json`。这些样例不指向真实业务环境。

## 结果与门禁

| 维度 | 含义 |
|---|---|
| lifecycle | 运行生命周期，例如 finished、cancelled、interrupted |
| step.status | passed / failed / error / skipped / cancelled / unverified |
| verdict | 检查与执行事实的聚合结论 |
| report_status | pending / complete / degraded / failed |
| gate | passed / failed / blocked，CI 和 Agent 应读取这个字段 |

finished 只表示生命周期结束。零检查、未执行步骤、执行错误、取消和必需证据缺失都不能得到 passed 门禁。必需 Reporter 完成确认后才发布最终门禁；可选报告失败为 degraded。取消不撤销已经发生的外部副作用，未知请求结果不能据此重放。

统计中准备/清理动作不计作测试。`test_total` 包含未完成和未验证的必需测试；通过率为 `test_passed / test_total`，完整度为 `(test_passed + test_failed) / test_total`。每次重试单独计 attempt，同一逻辑步骤仍计一个实例。

## 通用扩展

| 能力 | 契约 |
|---|---|
| 断言 | status_code、json_path、json_subset、text_contains、response_time、header、diff、json_schema、response_compare |
| 提取 | json_path、regex、header；required、显式 default 与 null/缺失分开 |
| 差分 | 类型严格比较、路径忽略/容差/白名单归一化；JSON Schema Draft 2020-12，仅本地引用 |
| 跨响应/目标 | 引用已完成响应；跨目标以首个目标为参考，参考目标仍须独立有效检查 |
| 鉴权 | Header/Bearer、宿主提供器、凭证引用、显式刷新；sign 接收最终 URL/Headers/body_bytes |
| 重试 | 默认一次；多次须显式 authorized+idempotent，稳定 Idempotency-Key、有限退避；403 不隐式刷新 |
| 观察 | HTTP 只读观察、MySQL 固定参数化查询模板；全部谓词同时满足，持续不存在覆盖完整窗口 |
| 阶段 | setup/main/check/cleanup；动作须 action_statuses，清理有触发条件、总预算与取消许可 |

插件注册器拒绝重名，输出参数契约、版本与所需能力；Rule 可用 `version` 精确指定版本，不接受隐式版本范围。每个运行固定注册快照。规格不能提供代码或动态导入模块。

MySQL 是可选宿主扩展。宿主提供表列白名单、固定模板、连接工厂与只读账号；核心不含业务表名或生产连接配置。清理只能用已提交/初始变量，不能从失败响应猜测资源 ID。

## 超时、资源与证据

默认运行硬预算 300 秒、最大实例数 1000、单响应 2 MB、事件证据 4 MB。可配置 main_timeout 与 cleanup_timeout；清理不会延长硬截止。宿主可以进一步收紧预算。

HTTP、断言、提取、鉴权、观察器与普通 Reporter 在可终止的 spawn 单元中执行；取消、截止和所有权丢失会回收执行单元。扩展必须可序列化，网络/数据库资源在工作进程内创建和关闭，状态变化显式返回。宿主提供的时钟、探针、受管报告回调属于可信控制适配器，必须使用有界实现；`bounded_host` 不是对不受信任代码的沙箱。

官方客户端不读取系统代理；TLS 默认验证，重定向逐个检查目标，跨来源不转发凭证。Cookie 显式返回到链路会话。当前每次阻塞调用启动子进程，没有跨请求 TCP 连接池复用；适合功能回归，性能开销见交付基准，不能据此当作压测引擎。

所有公开结果使用 `to_dict()` 获取脱敏、可序列化视图。事件包括 attempt、鉴权与观察的开始/终态。受管凭证和标记的敏感值在请求/响应/异常/报告中脱敏；未知业务秘密需通过 sensitive_paths 或宿主 secrets 声明。完整响应用于检查；超响应预算直接报错，超证据预算停止后续发送并阻断门禁。

必需 Reporter 声明 `required=True`，写入失败应抛出。普通 Reporter 需可 pickle；最终回调收到的是待确认门禁。持久化确认失败不会导致业务请求自动重发。

## 平台兼容与验证

原 `run_inline_request/run_inline_sequence/run_single_api/run_api_sequence/run_test_case/run_test_cases/run_automation_task` 门面仍保留，平台 Loader 负责解析数据库模型。旧调试入口公开 debug 有效模式；业务错误、缺检查和报告失败不再映射为无条件通过。新存储和页面先部署，新执行开关默认关闭；开启/回退步骤见平台指南。

完整平台已安装 `requirements.txt` 后，执行下面的引擎测试时额外安装 `requirements-engine-test.txt`。下列命令分别用于最小核心测试环境和最小平台测试环境；`requirements-engine-host.txt` 是包含核心的平台运行依赖子集，不包含 pytest，不能替代完整平台安装。

```bash
# 最小核心测试环境
python -m pip install -r requirements-engine-test.txt
python -m pytest -c pytest-engine.ini tests/api_engine/unit tests/api_engine/contracts
python -m pytest -c pytest-engine.ini tests/api_engine/transport

# 最小平台测试环境：运行依赖与测试工具一起安装
python -m pip install -r requirements-engine-host.txt -r requirements-engine-test.txt
python -m pytest -c pytest-engine.ini tests/api_engine/platform
python scripts/verify_api_engine_local_mysql.py
npm --prefix client run test:engine
npm --prefix client run build
```

普通平台测试使用临时 SQLite；真实 MySQL 验证显式启动新的本地 Unix socket 实例并自动清理，不读取现有数据库配置。旧 tests 中有业务网络脚本，不将其作为本升级的默认测试集合。CI 定义位于 `.github/workflows/api-engine.yml`。
