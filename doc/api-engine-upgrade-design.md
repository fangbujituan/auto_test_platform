# API 引擎升级实现约定

日期：2026-11-27。对应需求 v0.2、开发计划 v0.1；用户已指示在独立分支实现该计划。

## 入口与装配

`ApiEngine.validate/preview/run/run_file` 接收 schema_version=2.0 的规格或 CollectionSpec。validate/preview 不发送业务请求；run 同步返回 CollectionResult。平台宿主提供持久化 submit/status/cancel/result，并调用同一 run/SequenceRunner。原 run_* 门面仍属于平台适配，公开 effective_mode；历史调试兼容映射为 debug，零检查不再代表通过。

ExecutionContext 只接收注入的项目/环境变量、全局 Header、前置 URL、目标策略、凭证引用及插件。普通包导入不读取 .env、不初始化 Flask/日志/数据库。插件必须预先安装，禁止用规格导入模块或执行脚本。

## 规格与实例

规范化时补 step_id；行、轮次、目标组成隔离链路。每个链路使用独立 Cookie/变量作用域，同一链路内共享会话。实例标识包含 step/data_row/iteration/target，attempt 为同一实例的尝试编号。matrix 先计算展开数量再展开；超过上限时零请求。

请求 Body 使用 body_provided 区分未提供和 JSON null。`{{value}}` 完整引用保留类型，字符串插值才编码为文本。断言可读本步骤待提交提取值，只有满足必需检查后才提交正常下游；失败生产者会使同名旧变量失效。清理仅能使用已提交/初始变量；本次未引入失败输出专用资源引用，资源 ID 不确定时拒绝清理而不猜测。

setup/cleanup 须指定 action_statuses。cleanup 在本链路 main/check 后执行，支持 always/success/failure；显式条件未触发的清理是未适用动作，结果保留 skipped/cleanup_condition_not_met，不当作测试豁免。已触发但未完成的必需清理阻断门禁。取消后只有 cleanup_on_cancel 为 true 的预声明清理可执行。清理总预算受 cleanup_timeout 与运行剩余硬截止共同限制。

## 结果与证据

生命周期、步骤状态、运行验证、报告状态、质量门禁分别表达。未执行的计划实例均有结果。test_total 包含必需测试的 error/skipped/cancelled/unverified，不包含准备/清理；通过率为 test_passed/test_total，完整度为 (test_passed+test_failed)/test_total。检查级统计不将 action_status 或双目标参考占位项计作有效比较。

门禁 blocked 优先于 failed。正常执行但检查失败为 failed；无检查、取消、缺步骤、执行/配置错误或必需证据缺失为 blocked。必需 Reporter 确认前，gate 不发布 passed。可选报告失败为 degraded；必需报告失败不重发业务请求。

attempt_started 在发送前发出，attempt_finished 在发送结束或异常时发出；这两个事件用于界定已获调度许可的在途请求。取消与执行许可通过宿主事件/事务顺序仲裁，取消不承诺撤销已经在途的外部副作用。对未知请求结果保留 outcome_unknown，不自动重放。

输出统一经过 Redactor。受管凭证、敏感 Header 与显式标记字段的值及已知编码形式在日志/证据/错误/结果中脱敏；内部请求与断言仍使用完整值。超过响应上限直接 error；超过证据预算阻止继续发送并阻断 gate，不在截断正文上执行断言。

## 截止时间与扩展

RunControl 使用单调时钟维护主流程与运行硬截止。HTTP、检查器、可阻塞提供器和观察器在 spawn 子进程中执行；超时/取消/失去所有权会 terminate/kill/join 回收。父进程接收显式返回状态，HTTP Cookie 状态随结果返回，不依赖子进程对父对象的修改。普通回调 Reporter 同样隔离；平台持久化 sink 使用显式数据库配置建立独立连接，不能跨进程传 ORM/session。

自定义插件需可被 spawn 序列化，并把状态更新作为返回值。第三方 transport 只允许类和纯状态；clone/close 单次最多 2 秒且不超过剩余硬预算，不能持有父进程连接或文件对象。POSIX worker 用父 PID 监护在父进程消失时退出；该线程机制不保证任意永久占用 GIL 的原生扩展。插件内部任意创建无法管理的子进程或绕过客户端的网络行为不属于可授予能力；宿主只注册符合执行协议的受信任插件。工作进程终止不代表远端业务事务已撤销。

鉴权刷新不自动决定业务重发；max_attempts 默认 1。多次尝试要求显式 authorized+idempotent，并共享稳定 Idempotency-Key。401 可按显式刷新配置处理，403 不隐式刷新。鉴权、退避、观察、清理都消耗同一运行预算。

response_compare 的 response_id 引用已完成步骤。带 target_id 时引用首个目标的目标限定响应；参考目标本身保存结果，必须另有有效检查。后续目标执行实际比较，同一行和轮次隔离引用。JSON Schema 使用 Draft 2020-12，仅允许本地引用。

poll 每次观察必须同时满足所有 conditions；持续条件用 absence_window 表达完整观察窗口。HTTP 默认只允许 GET/HEAD/OPTIONS 观察，MySQL 观察器由宿主配置固定查询模板和表列白名单，值参数化并执行只读事务。业务库真实验收另行选择授权环境，测试使用临时资源。

## 兼容与部署

先迁移存储、部署能解释新结果的消费者，再启用新执行。所有新旧对照采用固定响应或本地夹具，不对真实写请求双发。记录有效版本和来源，每次执行只有一个统计主来源。回退停止新提交并处理在途运行，保留新结果/未知事实，不回填历史质量通过、不重放未知写请求。
