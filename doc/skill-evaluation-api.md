# Skill 测评控制面 API

本模块使用独立的 `skill_eval_*` 表，按 ATP 项目共享资源，不读取、转换或信任旧 `evaluations` 演示数据。本文描述当前已实现接口；运行环境和发布认证的配置见运行部署说明。

## 请求与权限

- 前缀：`/api/skill-evaluation`；使用 ATP 现有登录会话和 CSRF 机制。
- 列表请求必须携带 `?project_id=<id>`。写请求可携带 `projectId`，同时提供时必须与 query、资源所属项目一致。
- 成功：`{"code":0,"data":...}`。列表额外包含 `total`，支持 `page`、`page_size`（上限 100）。
- 失败：`{"code":409,"message":"...","reasonCode":"...","details":...}`，HTTP 状态与 `code` 一致。HTTP 200 不代表测评通过；应读取 `gate.status`。
- 项目权限：`skill_evaluation:read / write / execute / review / admin`。平台管理员不自动获得 `review`；用例作者和任何编辑者不能发布自己的用例集，版本登记人不能审核自己的来源包。
- 取消：执行者只能取消自己发起的运行；有本项目 `admin` 权限者可应急取消，并记录原因。
- 资格消费还要求调用者列入服务端 `SKILL_EVALUATION_PIPELINE_USER_IDS`，且在该项目有显式成员 `execute` 权限。平台管理员身份本身不满足流水线消费条件。

## 接口表

| 方法与路径 | 权限 | 说明 |
| --- | --- | --- |
| GET `/overview` | read | 项目资产/套件/计划/运行计数及当前权限 |
| GET / POST `/skills` | read / write | 列表、登记 Skill 资产 |
| GET / POST `/skills/:id/versions` | read / write | 不可变版本列表；引用已上传的 ZIP 文件 ID 或 Git commit 导入；兼容旧 multipart 上传 |
| POST `/versions/:id/review` | review | 来源、脚本和依赖的独立审核记录 |
| GET / POST `/suites` | read / write | 用例集列表、新建草稿 |
| GET / PUT `/suites/:id` | read / write | 查看或按 `revision` 条件修改草稿 |
| POST `/suites/:id/validate` | write | 用正反样例真实执行内置判定器 |
| POST `/suites/:id/publish` | review | 独立发布通过验证的草稿；已发布内容不可原地修改 |
| GET `/runtimes` | read | 安全的运行组合能力、可用性与发布认证状态 |
| POST `/plans/preflight` | execute | 检查配置、范围、包完整性、认证及预算，不启动 Agent |
| GET / POST `/plans` | read / execute | 查询、预检并冻结计划 |
| POST `/plans/:id/runs` | execute | 异步创建队列运行；要求 `Idempotency-Key` |
| GET `/runs`、`/runs/:id` | read | 查询运行及逻辑执行单元、尝试、结果 |
| POST `/runs/:id/cancel` | execute + 所有权/admin | 请求取消并保留历史证据 |
| GET `/runs/:id/report` | read | 从冻结计划与归档证据重算门禁，返回结构化报告 |
| GET `/runs/:id/artifacts/:path` | read | 校验目标文件清单项、摘要、安全路径和项目权限后以附件下载；取消或证据不全的运行仍可下载已有完整文件，下载成功不代表整体证据完整或门禁通过 |
| GET `/runs/:id/qualification` | read | 查询并重新验证限定范围的发布资格；不因查询自动签发 |
| POST `/qualifications/:id/consume` | 显式流水线身份 | 摘要、运行组合、调用范围和幂等校验后消费 |

## 关键数据约定

资产写入示例：

```json
{"projectId":1,"name":"report-skill","description":"生成结构化报告","invocationModes":["explicit"]}
```

版本上传先调用统一 `POST /api/files`，multipart 中包含 `file`、`purpose=skill_package` 和当前 `projectId`，再以 `{"fileId":"<返回的文件ID>"}` 调用版本登记接口。ZIP 根目录必须有 `SKILL.md`。文件 ID 必须属于当前项目且用途匹配；登记成功后绑定原始文件，禁止删除仍被版本引用的 ZIP。旧客户端直接发送 multipart 的 `file` 字段仍被兼容，并使用同一文件服务。详见 [统一文件服务](file-service.md)。`fileId` 与 `source` 不可同时提供。Git 导入使用：

```json
{"source":{"type":"git","url":"https://github.com/owner/repo","commit":"<精确40位commit>","subdir":"skills/report"}}
```

Git 域名由服务端允许列表控制；不接受任意本机路径、可移动分支或请求内凭证。导入会计算全包文件清单和摘要；同一资产同摘要返回已有版本。API 不返回服务端包存储路径。

用例示例：

```json
{"id":"report-total","title":"报告总数","type":"task","severity":"critical","prompt":"在 report.json 写入总数 3。","assertions":[{"id":"total","type":"json_equals","path":"report.json","pointer":"/total","expected":3,"required":true,"category":"result"}]}
```

用例 `type` 为 `task / routing`，严重性为 `critical / normal`；`routing` 必须声明布尔 `expectedTrigger`。格式由统一 policy 模块严格校验。运行器不支持的能力在预检阻断，不静默删掉场景。

草稿写入包含 `name`、`cases`、`coverage`；更新与发布必须提交读取到的 `revision`。覆盖说明使用 `coverage.summary`，验证说明使用 `coverage.validatorValidation`，但文字说明不能替代以下实际验证。

```json
{"revision":1,"fixtures":{"report-total":{"positive":{"files":{"report.json":"{\"total\":3}"}},"negative":{"files":{"report.json":"{\"total\":4}"}}}}}
```

`/validate` 在服务端临时目录运行同一套纯判定器，不执行样例脚本。每条正例必须通过全部必达断言，反例必须使至少一个必达断言失败。服务端 `validation` 记录套件、验证器、样例摘要及逐断言结果；验证器摘要同时绑定运行器判定代码和门禁规则代码。草稿编辑后验证失效，客户端不能写入或伪造该字段。发布请求包含 `revision`、`reviewNote`；审核者必须独立于所有作者。正式套件至少有一条必达的产物内容、结构或状态断言，不能仅用关键词断言或可选产物诊断项满足此条件；场景是否充分覆盖业务仍由质量审核者判断，本接口不声称自动证明完整覆盖。

计划写入字段：

```json
{"projectId":1,"name":"报告能力验收","purpose":"development","skillVersionId":1,"suiteId":1,"runtimeId":"codex-docker-v1","scope":["explicit"],"repeats":1,"includeWithoutSkill":false,"budget":{"maxSeconds":600,"maxTurns":30,"maxToolCalls":100}}
```

- `purpose`：`development / first_release / regression`。正式计划要求已独立审核来源和套件、有效判定器验证、每个场景至少重复 3 次，以及真实认证的运行组合。
- 首次发布必须包含 `includeWithoutSkill:true`；回归必须指定同一 Skill 的不同 `baselineVersionId`，基线需有资格消费记录。**消费代表发布流水线接纳，不等于平台证明部署已完成。** 基线包也需要来源审核。
- `scope`：`explicit / natural`；声明 `natural` 时必须具备可靠的原生选择事件能力与正负场景。文件读取或回答关键词不能证明自然选用。
- 预算约束整份计划所有配置、重复和重试的合计用量。时长、轮次、工具次数和 Token 预算必须为正整数；`maxTurns` 上限 10000，`maxToolCalls` 上限 100000。Codex 每个执行单元至少需要一轮，轮次预算低于预计执行单元数会在预检时阻断。费用预算允许范围内有限小数，未知或非有限数值不能作为限额。
- 首版正式计划只允许内置默认门禁；开发计划可传受支持的 `gatePolicy` 阈值。未经审核的自定义发布阈值会被阻断。
- 预检返回 `{ready,issues,checks,estimatedUnits,snapshotDigest}`。创建计划再次预检；启动运行再次校验冻结包、运行组合、套件和验证器摘要。
- 逻辑执行单元由场景、配置和重复序号唯一确定；`without_skill` 不生成目标 Skill 自然选用单元。

`Idempotency-Key` 为 8 至 128 位字母、数字或 `_.:-`。创建运行同键同请求返回同一运行，同键不同计划返回冲突；配额检查和入队通过数据库协调锁串行化，避免并发突破配额。

## 结果与发布

运行生命周期与业务门禁分开。运行可处于 `queued / preparing / running / grading / completed / failed / cancelled`；业务失败也可能是执行正常结束的 `completed`。门禁为 `passed / failed / inconclusive / not_applicable`，开发试跑不能产生发布资格。

详情包含 `units`；每项有 `caseId`、`configuration`、`repeatIndex`、`status`、`result`、`attempts`、`assertions` 和 `evidence`。`result` 的有效性、断言和证据由真实运行器及独立验证器提供，HTTP 请求不能提交结果或改成通过。

资格消费请求包含 `skillDigest`、`runtimeId`、`scope`，并携带 `Idempotency-Key`。消费前重新检查计划快照、认证、验证器摘要、归档证据和报告摘要。缺失证据、过期或不匹配的资格不能消费。

## 显式迁移与验证范围

```bash
venv/bin/python -m app.migrations.skill_evaluation_migration --dry-run
venv/bin/python -m app.migrations.skill_evaluation_migration
```

默认迁移仅创建新模块表、初始化队列协调行并登记五项权限，不向现有角色自动授予权限、不导入演示记录。旧系统使用内置项目角色时，部署方可显式使用 `--grant-built-in-roles` 升级，先加 `--dry-run` 检查差异：系统 `admin/owner` 获得 read/write/execute/admin，`member` 获得 read/write/execute，`viewer` 获得 read；不会授予 review、修改自定义角色或改变项目成员。现有角色 API 不支持编辑权限，不能把默认迁移完成视为角色授权完成。首次初始化系统角色已纳入相同基础映射，日常启动不会重置授权。

自动化验证位于 `app/tests/test_skill_evaluation_api.py`，使用真实会话、临时 SQLite 和真实 ZIP 冻结，覆盖跨项目隔离、独立审核、版本校验、判定器正反例、幂等、并发队列配额、摘要变更和伪造存储通过结果。测试中的运行器可用性被明确替换为离线 fixture；这些测试不等于真实模型端到端验收，也不授予运行组合发布认证。
