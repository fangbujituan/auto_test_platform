# ATP 执行引擎升级交付记录

日期：2026-11-27。分支：`codex/api-engine-upgrade`，起点：`8ce22aa`。

用户授权为“单独拉一个分支，实现此开发计划”。实现沿用开发计划的 P0+P1 推荐基线，P2 不纳入。本轮代码、测试、示例、迁移脚本、CI 与操作说明均在该分支；不包含现有数据库迁移、业务环境请求或发布部署。

## 实现索引

| 工作包 | 已落地内容 | 主要验证证据 |
|---|---|---|
| EN-01 | 2.0 规格、分维度结果、实例/attempt 标识、设计与基准脚本 | `contracts/test_regressions_review.py`、本页性能记录 |
| EN-02 | 单调截止、可终止 spawn 调用、取消/租约丢失回收 | `transport/test_runtime_security.py`、`test_transport_loopback.py` |
| EN-03 | 惰性 app 导入、配置注入、纯 run/run_file | `contracts/test_independent_runtime.py`，禁止 Flask/ORM/AI 导入的子进程验证 |
| EN-04 | 全规格预检、能力发现、精确插件版本、目标/方法/凭证/能力预算 | `unit/test_core_execution.py`、`test_checks_semantics.py` |
| EN-05 | 真实请求 bytes、空值/null/DELETE、非 JSON、会话隔离、TLS/重定向 | transport 三组测试，含本机实收 wire 校验 |
| EN-06 | 类型保持、全部检查、必需提取、失败输出不传播 | `unit/test_checks_semantics.py`、`contracts/test_checks_execution.py` |
| EN-07 | lifecycle/verdict/report/gate 分离、完整度和通过率 | `unit/test_core_execution.py`、`contracts/test_regressions_review.py` |
| EN-08 | 稳定展开、fail_fast/continue、依赖、取消与清理预算 | `unit/test_core_execution.py`、review 回归 |
| EN-09 | attempt/鉴权/观察事件、必需报告确认、全链路脱敏 | runtime_security、auth_poll、平台真实 Core+DB sink |
| EN-10 | 加密运行快照、幂等、容量、领取/取消 CAS、租约恢复、加法迁移 | `platform/test_host.py`，临时 SQLite 与真实 MySQL |
| EN-11 | inline/API/TestCase/manual/cron/webhook 统一宿主，唯一 scheduler | 平台参数化入口与 cron 修订/触发时刻用例 |
| EN-12 | 统一 HTTP 契约、实际项目权限、状态展示、轮询与幂等恢复 | platform HTTP 用例、`client/src/{api,utils}/apiEngine.test.js` |
| EN-13 | 统一依赖安装与独立测试入口、100 次生命周期回归、前后端/数据库分层 | pytest-engine.ini、requirements.txt、独立运行测试 |
| EN-14 | 授权根目录 JSON、摘要、数据行/matrix、各维度隔离 | unit/core 与组合工作流 |
| EN-15 | Header/Bearer、刷新提供器、最终准备 bytes 签名与防修改 | auth_poll、loopback HMAC 校验 |
| EN-16 | 显式授权幂等重试、共享上限/键、恢复标记 | extensions_execution、review 与组合工作流 |
| EN-17 | 通用 diff、容差/忽略来源、Draft 2020-12 Schema | `unit/test_checks_advanced.py` |
| EN-18 | 双目标与跨响应引用、独立命名空间、防止覆盖参考响应 | extensions_execution、review 的名称碰撞回归 |
| EN-19 | 完整谓词轮询、持续窗口、可中断观察与增量记录 | `unit/test_auth_poll.py`、组合工作流 |
| EN-20 | 只读 HTTP/MySQL 模板观察、参数化、表列白名单、连接关闭 | `platform/mysql_observer_check.py`，真实只读账号与事务 |
| EN-21 | setup/main/check/cleanup、动作条件、条件清理/取消许可 | core、review 与组合工作流 |
| EN-22 | 组合验收、迁移演练、README/平台指南、性能原始记录、CI | 本文、两份指南、benchmark JSON、验证命令 |

上述测试路径均相对 `tests/api_engine/`，前端路径另行标明。原有业务解耦设计保留；新增的是正式的独立装配边界、可靠执行和通用扩展，没有引入 具体业务表名、业务错误码或环境常量。

## 验证范围与结果

最终核心、平台和本机传输测试共 **222 项全部通过**，分批验收：220 项统一复验通过（277.86 秒）；100 次生命周期用例随独立入口/核心专项共 30 项通过（138.81 秒）；最后新增的 Header 大小写鉴权/签名回归与鉴权轮询专项 21 项通过，既有签名 bytes 专项 3 项通过。扣除重叠后共 222 项。100 次生命周期用例在统一批次中不重复执行，没有豁免未通过用例。

- 前端引擎状态、请求幂等恢复与轮询：7 passed；生产构建通过（6.86 秒），保留既有大 chunk 告警。
- 原有 Dashboard、测评 API/Runner 回归：97 passed（9.66 秒），均使用临时数据库或假进程。
- 完整 `create_app('testing', start_background_services=False)` 冒烟通过：内存 SQLite、禁止网络连接、不开启后台服务；仍有既有 OpenAPI schema 重名告警。
- MySQL 9.7.1 私有临时实例：**28 passed**（104.26 秒），覆盖全部 22 项平台事务与 6 项观察器验收；仅有既有 Query.get 弃用告警。
- 组合工作流覆盖 2 行 × 2 目标、401 刷新与重试、跨目标比较、轮询、主检查失败、取消后获准清理；验证 12 个实例、16 个 attempt、8 个测试及 4 个独立观察。

以下是按当前统一安装入口重跑的命令，pytest 作为测试工具额外安装，不属于运行依赖。本轮最终验收采用上述分批方式，生命周期与 Header 回归均已实际执行：

```bash
venv/bin/python -m pip install -r requirements.txt 'pytest>=8.0.0,<9'
venv/bin/python -m pytest -c pytest-engine.ini tests/api_engine/unit tests/api_engine/contracts tests/api_engine/transport tests/api_engine/platform -q
venv/bin/python scripts/verify_api_engine_local_mysql.py
venv/bin/python -m pytest -c pytest-engine.ini app/tests/test_dashboard_overview.py app/tests/test_evaluation_api.py app/tests/test_evaluation_runner.py -q
npm --prefix client run test:engine
npm --prefix client run build
```

MySQL 验证脚本使用已安装的 mysqld，忽略系统配置，在新建 `/tmp/atp-mysql-*` 中初始化数据，关闭 TCP/MySQLX，仅开私有 Unix socket；测试结束停止自己启动的进程并删除临时数据。不使用现有 docker-compose 或业务数据库。观察器验收单独点名收集，缺环境直接失败，不用 skip 冒充通过。

CI 配置包括 Python 3.11/3.13 核心、临时平台测试、MySQL 8.4 服务与 Node 22 前端。Python 环境统一安装 `requirements.txt` 并额外安装 pytest；核心独立性由禁止 Flask/ORM/AI 导入的子进程契约验证。此处记录本机结果；尚未推送执行远端 CI，也未把 MySQL 9.7.1 的本机结论当作 8.4 实测结论。

## 性能基准与执行边界

脚本 `scripts/benchmark_api_engine.py` 从 Git 提取原始 `8ce22aa` 到临时目录，以相同假 transport、3 步、每步 1 个断言分别执行旧版和当前版。每组预热一次、采样 10 次，包含有/无内存 Reporter 两种情况；不执行真实 HTTP 或 SQL。原始数据见 [api-engine-benchmark.json](api-engine-benchmark.json)。

本机环境：Python 3.13.14；`macOS-26.6.2-arm64-arm-64bit-Mach-O`。基准期间未并行运行其它验收任务。

| 实现 / Reporter | 3 步 p50（ms） | p95（ms） | 逻辑步骤/秒 | 父进程峰值 RSS（MiB） | 单子进程峰值 RSS（MiB） |
|---|---:|---:|---:|---:|---:|
| 旧版 / 无 | 1.131 | 1.248 | 2614.559 | 70.062 | 0.0 |
| 旧版 / 有 | 1.657 | 2.015 | 1781.345 | 69.594 | 0.0 |
| 升级版 / 无 | 2668.648 | 2886.415 | 1.111 | 41.734 | 40.672 |
| 升级版 / 有 | 4597.048 | 4758.281 | 0.674 | 41.438 | 40.672 |

RSS 为各进程各自测得的最大值，不能直接当作同时刻的整棵进程树峰值。升级版无 Reporter 的 3 步 p50 为约 2.67 秒，有 Reporter 约 4.60 秒；这是当前明显的性能限制，应在启用前据实际回归规模评估。

当前实现为每次可阻塞调用创建可终止进程，且受管报告/探针使用独立连接。它明显增加了短请求调度开销；旧版无强取消和报告门禁，两者保障也不同。这次升级改善正确性与控制能力，不代表吞吐提升。基准是单机工程开销记录，样本数少且受宿主调度影响，不作为服务端 HTTP 延迟或平台容量承诺。

当前不复用跨请求 TCP 连接池；功能回归配置应给启动、检查与报告预留预算。1000 实例是防止规格失控的上限，不保证在默认 300 秒内完成。进程常驻化与连接复用需要后续在相同取消/截止测试下优化；不能用关闭隔离来换取假性性能提升。

## 明确的实现约定

1. 清理只使用已提交或初始变量；没有开放失败响应的隐式传播。条件不成立的清理有明确 skipped 原因；已触发却未完成的清理阻断门禁。
2. 插件来自可信安装代码，必须满足可序列化、受控 I/O 与显式状态返回协议；这是插件执行协议，不是任意 Python 的安全沙箱。时钟、取消探针和 `bounded_host` 适配器由宿主保证有界。
3. 第三方 transport 使用纯状态适配协议，不能把父进程 Session、数据库连接或文件描述符交给子进程“代关闭”。真实 HTTP 使用官方 HttpClient；请求资源在 worker 内创建并回收。clone/close 单次最多 2 秒且服从运行剩余预算；POSIX 父进程死亡监护覆盖常规 Python/HTTP/DB 阻塞，不保证任意永久占用 GIL 的原生扩展。
4. `max_evidence_bytes` 限制事件正文预算，`max_response_bytes` 限制单响应读取。序列化后的完整结果包含汇总及重复索引，不承诺整个 JSON bytes 数恰好小于事件预算；超预算不会产生通过门禁。
5. 插件版本采用精确匹配；受管提交绑定实际版本，版本变化导致预检失败，不静默换实现。规格不能指定任意模块导入。
6. 门禁以新版结果为准，历史缺证据的记录不回填 passed。平台仅保留一个兼容统计主来源；独立通用运行通过新 run/result 查询。
7. 重试和取消后清理由宿主策略授权，规格自己的标志不能扩大授权。存储失败、租约失效或未知业务结果不重放业务请求。

## 切换与回退

操作参数、迁移、API 示例、项目授权与恢复流程见 [平台指南](api-engine-platform-guide.md)。新执行开关 `API_ENGINE_V2_ENABLED` 默认关闭。启用前配置加密存储密钥、项目允许目标/方法/插件与预算，使用测试项目验证结果消费者，再开启受管入口。

回退时停止新提交并排空或取消在途运行，保留新表和证据，不重放未知写请求，不回到会把未验证结果显示为通过的旧消费者。本轮未修改现有数据库，也未切换真实业务流量。
