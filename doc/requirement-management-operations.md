# 需求管理：部署与接口说明

## 部署迁移

运行依赖通过项目统一入口安装，包含 `bleach[css]>=6.2.0`：

```bash
venv/bin/python -m pip install -r requirements.txt
```

升级前备份目标数据库，并通过部署环境注入 `REQUIREMENT_DATABASE_URI`（SQLAlchemy 连接串）。在停止需求写入的维护窗口显式执行：

```bash
venv/bin/python -m app.migrations.requirement_migration
```

迁移支持 SQLite、MySQL/MariaDB，可重复执行。未设置目标连接串时直接退出，不读取默认开发数据库，也不由应用启动自动执行。

迁移内容：

- `requirements` 新增 `revision` 和 `description_text`；现有修订号初始化为 1，搜索文本由清理后的描述生成。
- 新增项目内创建时间、更新时间复合索引。
- 新增 `requirement_number_sequence` 事务编号序列表，起点取现存合法 ATP 编号的最大值。
- 新增 `requirement_create_requests` 创建幂等记录，关联请求内容指纹、用户、项目和创建结果。
- 新增 `owner_id`、`planned_start_date`、`planned_end_date`；存量值保持空，不推断负责人或排期。
- 新增保存视图、评论、关联关系、批量请求及逐项结果表。
- 新增项目字段/流程配置、需求扩展、个人标记及真实状态事件表；不补造存量流转时间。
- 为 `test_case_management` 增加稳定执行身份 `execution_identity`，新增 `managed_case_execution_rounds` 和 `managed_case_executions`；不生成历史执行结果。
- MySQL 的 `operation_logs.detail` 扩为 `MEDIUMTEXT`，容纳富文本前后值。
- 保留原描述和创建/更新时间；旧业务数据不被重写成新需求。

迁移完成后部署并重启应用。部署时应确保运行代码、依赖和数据库结构一起就绪；`db.create_all()` 不会为已有表补列或索引，不能代替迁移。可在应用上下文中运行 `check_requirement_schema()` 检查新增列和辅助表是否齐全。

本地开发库 `localhost:3306/business` 已完成 P0、P1、P2 迁移。P0 备份为 `data/backups/requirements-20261128-114930/`。前次协作及扩展迁移的完整备份、表结构清单和前后哈希核验记录在 `data/backups/requirements-collaboration-20261128-121637/`（目录均被 Git 忽略）。前次协作及扩展迁移前数据库共有 3 条需求；所有原有列、记录及标签关联的哈希与迁移后相同，原创建/更新时间未变。项目页面的数量取决于项目范围，不等同于整个数据库数量。

本轮人工执行迁移仍使用上述主迁移入口，内部调用 `migrate_managed_case_executions()`。本地 MySQL 的迁移前备份与核验文件位于 `data/backups/requirements-remaining-20261128-152503/`，其中 `verification.json` 记录 `original_data_preserved: true`、`identity_idempotent: true`、新增表检查通过及 `schema_check: passed`。迁移前后所有原有列和记录哈希一致，重复迁移不重建已有执行身份；核验时库内管理用例数为 0，未向业务库添加测试执行结果。执行身份回填对已有记录的行为另由隔离迁移测试覆盖。

## 接口契约

沿用 `/api/requirements` 前缀与真实登录会话、CSRF 和项目权限。成功结果使用 `{code: 0, data: ...}`；业务参数错误返回 HTTP 400，越权 403，版本/幂等冲突 409，已删除创建结果的重放返回 410，更新缺少版本返回 428。参数错误响应包含可读 `message`，可定位时提供 `field`。

| 接口 | 行为 |
|---|---|
| `GET /api/requirements` | 项目需求列表，响应 `data: {items,total,page,per_page,pages}` |
| `GET /api/requirements/overview?project_id=...` | 项目完整可见范围的 `{total,unfinished,testing,participating}`；不应用列表临时筛选 |
| `GET /api/requirements/metadata?project_id=...` | `statuses`、`priorities`、`sort_fields` 及布尔型 `permissions` |
| `GET /api/requirements/{id}` | 完整需求详情 |
| `GET /api/requirements/{id}/neighbors` | 必须提供与该需求所属项目一致的 `project_id`；按列表相同条件与最新顺序查询相邻项，响应 `{previous_id,next_id,matches}`；忽略分页，不返回全项目记录 |
| `POST /api/requirements` | 创建；首次 HTTP 201，相同请求重放 HTTP 200 |
| `PUT /api/requirements/{id}` | 更新并返回已提交的完整需求，包括新版本 |
| `DELETE /api/requirements/{id}` | 按既有删除权限删除，并记录操作日志 |
| `GET /api/requirements/statuses` | 保留旧入口，返回中文状态标签 |

列表与详情增加以下字段：

```json
{
  "version": "ATP000001:2",
  "assignees": [{"id": 1, "username": "alice"}],
  "sprint_name": "Sprint A",
  "permissions": {"read": true, "create": true, "edit": true, "delete": true, "manage": true, "manage_tags": false}
}
```

`version` 是不透明字符串，客户端必须原样保存并回传，不能自行递增或转为数字。版本绑定需求编号与修订号，防止记录 ID 被复用后旧页面修改了新记录。`manage` 对应项目成员管理权限；`manage_tags` 对应平台管理员的全局标签管理权限，两者不同。

### 列表参数

| 参数 | 规则 |
|---|---|
| `project_id` | 必填，所有查询均限制为当前有权项目 |
| `scope` | `all` / `participating` / `created` / `recent`，默认 `all` |
| `statuses` / `priorities` | 合法枚举值的 CSV；同字段 OR |
| `sprint_ids` / `assignee_ids` / `tag_ids` | 正整数 ID 的 CSV；同字段 OR，不同字段 AND |
| `sprint_empty` / `assignee_empty` | `1` 查询未关联；与该字段的具体 ID 互斥 |
| `recent_ids` | `recent` 范围所用的本设备访问顺序，最多 50 项；去重并过滤跨项目/不存在记录 |
| `keyword` | 去除首尾空格后，在标题、编号、描述纯文本中按字面匹配；最多 500 字，`%` 和 `_` 不作为通配符 |
| `sort_by` / `sort_order` | `updated_at` / `created_at` / `priority`，`asc` / `desc`；默认更新时间降序，同值 ID 降序 |
| `page` / `per_page` | 正整数；默认 1 / 20，每页最多 100；界面提供 20 / 50 / 100 |
| `id` | 可选，仅检查指定条目是否仍满足全部条件，供连续浏览的候选验证使用 |

旧单值参数 `status`、`priority`、`sprint_id`、`assignee_id` 继续有效；同一字段同时提供新旧参数时优先使用新参数。空多选表示不限，不表示未关联。最近浏览范围始终按 `recent_ids` 顺序返回，不使用普通排序。

### 创建、更新与富文本

- 标题去除首尾空白后为 1–200 字；合法状态和优先级来自元数据。
- 冲刺必须属于当前项目；关联人必须为本项目有效成员；标签须存在。仅支持白名单字段。
- 创建携带 `client_request_id`，同一草稿重试沿用此值；内容改变后再次新建使用新值。旧调用可省略，省略时不提供跨请求重放去重。
- 同一用户、项目和创建标识只能对应一种规范化内容；不同内容返回 409。已创建结果在之后被删除时重放返回 410，不会重新创建；原关联成员或标签失效不妨碍返回既有创建结果。
- PUT 必须携带最后读取的 `version`；409 时保留未提交输入，用户重新加载并核对后再提交。仅修改标签也会推进修订号。
- 描述采用标签、属性、URL 协议和 CSS 白名单；支持常规文字格式、列表、表格、链接、图片、颜色和对齐。允许 PNG/JPEG/GIF/WebP 的 base64 图片，不允许 SVG/HTML data URL、脚本和事件属性。
- 描述原始请求最多 500 KB，清理后 UTF-8 内容最多 60 KB，以兼容现有 MySQL `TEXT` 容量；超限返回 `field: description`，客户端应保留输入。

## 协作与扩展契约

| 接口 | 行为 |
|---|---|
| `GET/POST /api/requirements/views` | 当前项目个人/共享视图；`visibility` 为 `personal/project` |
| `PUT/DELETE /api/requirements/views/{id}` | 保存或删除视图，必须带最后读取的 `version`；共享写入需项目管理权限 |
| `GET /api/requirements/groups` | 按 `status/sprint` 统计全部匹配结果；列表用 `group_by/group_key` 分页读取单组 |
| `POST /api/requirements/batch` | 当前页指定对象逐项更新；整体及逐项幂等、版本校验，分别返回成功与失败 |
| `GET/POST /api/requirements/{id}/comments` | 分页评论，发送带 `client_request_id`；重试不重复写入 |
| `GET /api/requirements/{id}/activities` | 当前需求活动，结构化字段前后值及兼容旧日志 |
| `GET /api/requirements/{id}/tracking` | 有权关联对象、实际执行范围、最新结果及统计 |
| `GET /api/requirements/{id}/tracking/candidates` | 同项目、按对象类型分页查询可关联候选 |
| `POST/DELETE /api/requirements/{id}/relations` | 建立/解除关联，不删除目标对象 |
| `GET/PUT /api/requirements/extension-settings` | 项目自定义字段与流程配置；写入需 `manage_member` 和配置版本 |
| `GET/PUT /api/requirements/{id}/extensions` | 层级、自定义字段、实际状态历史；写入复用需求版本 |
| `PUT /api/requirements/{id}/personal` | 当前用户关注/收藏，绝对布尔值更新，可安全重试 |
| `GET /api/requirements/projection` | 同查询完整范围的轻量投影；单批最多 500 条，游标和快照继续加载，查询变化返回 409 |
| `GET /api/requirement-links/{kind}/{id}` | managed/api/bugs 对象的关联需求分页，校验项目及双方读取权限 |
| `GET /api/managed-case-executions/metadata` | 管理用例的记录权限、合法结果与可选环境 |
| `GET/POST /api/managed-case-executions/rounds` | 项目共享人工测试轮次，创建要求环境选择与幂等标识 |
| `GET/POST /api/managed-case-executions` | 管理用例分页执行历史及追加结果；写入需用例更新权限 |
| `GET /api/managed-case-executions/{id}` | 不可变人工执行证据，含原用例、环境、轮次、执行人和说明 |
| `PUT /api/tags/{id}` | 平台管理员更新全局标签名称与六位十六进制颜色 |

负责人、排期与自定义字段支持在主创建/更新接口内原子保存。元数据增加 `custom_fields` 和 `workflow_enabled`。创建有自定义必填字段时必须提供合法 `custom_values`；开启流程后新需求从 `draft` 开始，并校验起点节点要求。状态变更由服务端校验允许的方向、角色、节点和边的必填条件，行内、详情和看板使用相同规则。扩展修改与普通更新共享 `version`，不能相互覆盖。

保存视图配置包含查询、`columns/density/group_by/layout`，其中布局为 `table/board/gantt/tree`。`personal`、嵌套 `advanced_filter` 可保存；分页、滚动和最近浏览的具体记录不保存。最近浏览不能共享；“我参与/我创建/关注/收藏”始终由当前查看者身份解析。查询增加 `owner_ids/owner_empty/overdue`。

`advanced_filter` 为 JSON 条件树：组使用 `{op: "and"|"or", conditions: [...]}`，叶子使用 `{field, operator, value}`；最多 4 层、50 个节点、15 KB。字段及比较方式均为服务端白名单。列表、分组及相邻需求采用同一查询条件。

批量请求格式为 `{project_id, items:[{id,version}], changes, client_request_id}`。关联人和标签支持添加、移除、替换；服务端逐项校验权限和版本，重放仍重新校验当前权限。失败项重试需要重新读取并让用户核对版本；不会覆盖已成功对象。

关联类型明确区分管理用例 `managed`、API 用例 `api`、缺陷 `bugs`，不同表的相同 ID 不能混用。跳转用例/缺陷树通过 `requirement_id` 精确过滤；目标读取权限与需求读取权限均需满足。API 用例沿用既有详情 API，以只读弹窗展示。执行结果只读取服务端返回的受限结果地址。

管理用例使用新增的人工执行记录，来源明确标为人工；API 用例使用实际引擎快照和历史结果。人工轮次在项目内共享且环境固定，失败/异常说明必填，执行人和时间来自服务端。记录追加保存，按用户/项目/请求标识持久幂等；用例稳定 UUID 隔离删除后复用的 ID 和编号。仅每个选定范围的最新记录参与统计；最新运行中记录覆盖历史通过。已完成 = 通过 + 失败 + 异常；通过率 = 通过 / 已完成；执行覆盖率 = 已完成 / 关联用例。零分母显示“—”，缺失执行解密配置返回可重试错误，不伪造空结果。缺陷非 `closed` 均属未关闭。

需求活动使用不可变需求编号识别新日志，兼容旧日志以创建边界隔离；删除后 ID 复用不会串入原需求的评论、关系、个人标记、状态历史或活动。旧操作审计仍保留。


### 人工执行记录与关联反查

人工执行使用独立存储和 `source: "manual"`，不会写入或冒充 API 引擎结果。查询、记录和证据接口都必须显式提供 `project_id`；元数据与历史还需 `case_id`。读取要求 `test_case:read`，创建轮次及追加记录要求 `test_case:update`。

| 操作 | 提交内容与约束 |
|---|---|
| 新建轮次 | `{project_id, name, environment_id, client_request_id}`；名称 1–100 字；环境必须属于项目，也可显式传 `null` 表示未指定，不能省略环境选择 |
| 追加执行 | `{project_id, case_id, round_id, status, notes, client_request_id}`；轮次与用例必须属于当前项目；备注最多 10,000 字，失败与执行异常必须填写非空说明 |
| 读取历史 | `GET /api/managed-case-executions?project_id=...&case_id=...`，可按 `round_id` 过滤；按记录时间和 ID 降序，支持 20 条默认分页、每页最多 100 |
| 读取证据 | `GET /api/managed-case-executions/{id}?project_id=...`；返回保存时的用例编号/标题、环境、轮次、执行人、时间、结果与说明 |

结果值为 `passed / failed / error / queued / running / cancelled / skipped`。执行人和时间由服务端生成；轮次环境固定，环境删除或重新创建后向旧轮次追加记录返回 409，需要新建轮次。记录仅追加，不提供覆盖历史结果的更新接口。相同用户、项目及幂等标识的同内容重放返回既有结果，不同内容返回 409，缺少幂等标识返回 428。管理用例的稳定执行身份避免删除后复用数字 ID 或编号时继承旧执行结果。

需求追踪按 `(case_type, case_id)` 区分管理用例与 API 用例。人工记录按项目、用例稳定身份、选定环境及人工轮次参与查询，每个范围只取最新一次记录；人工轮次的范围标识为 `manual-round:{id}`。API 用例继续采用真实引擎快照与历史执行结果。两者共同使用上文的已完成数、通过率和执行覆盖率口径，来源始终单独标识。

反查入口为 `GET /api/requirement-links/{kind}/{id}?project_id=...`，`kind` 只能为 `managed / api / bugs`。要求同时有目标对象与需求的读取权限，目标必须属于显式项目；数字 ID 相同的不同对象类型不会混用。返回分页需求摘要及 `target`，默认每页 20、最多 100，`keyword` 最多 200 字并按需求名称/编号字面匹配。删除目标时在同一事务中清理该类型的关联，避免新对象复用 ID 后继承旧关系。

### 节点进度与实际历时

项目配置的 `workflow.nodes[].progress` 可设为 0–100 整数，或 `null` 表示不适用。省略时使用阶段默认值：

| 状态 | 默认节点进度 |
|---|---|
| `draft` | 0% |
| `pending` | 10% |
| `approved` | 20% |
| `in_progress` | 40% |
| `testing` | 80% |
| `done` / `closed` | 100% |
| `rejected` | 不适用 |

`GET /api/requirements/{id}/extensions` 返回 `progress`，包括 `enabled`、`percent`、`basis: "node_milestone"`、`outcome`、`actual_started_at`、`actual_finished_at`、`history_complete`、`elapsed_seconds` 和 `current_duration_seconds`。阶段值由当前节点配置决定，回退时随当前节点回退，不累加历史访问次数；未启用流程或当前状态没有配置节点时，百分比为空。它表达流程阶段，不代表已完成工作量或测试覆盖率。

真实状态事件按时间和事件 ID 排序。每段停留时间从该事件到下一事件计算，当前段计算至当前时间；总历时只有在首条事件记录了初始进入状态时才计算。缺少初始事件时，开始与总历时为空，不以需求创建时间补造。处于 `done / closed / rejected` 时，本次结束取进入当前终态的真实事件时间；重新打开后结束时间清空，总历时继续以真实流程起点计算。拒绝状态单独标为 `rejected`，不会因结束流程就推算为完成 100%。

字段与流程配置保存后会刷新已打开且无未保存输入的详情；有未保存输入时保留内容并提示重新载入，不覆盖正在编辑的表单。

### 完整范围投影

`GET /api/requirements/projection` 复用列表的项目权限、查询范围、筛选、排序及组内条件，忽略表格的 `page/per_page`。只返回看板、排期与层级所需的轻量字段，不返回描述 HTML、标签集合或自定义大字段，也不逐行获取完整详情。

- `project_id` 必填；`limit` 默认为 500，单批最多 500。
- 首次请求不带游标；继续加载必须同时原样回传 `cursor` 和 `snapshot`。
- 响应为 `{items, summary, snapshot, next_cursor, complete, batch_limit}`。`summary` 包含全部匹配结果的 `total`、`status_counts` 及 `date_range: {start,end}`。
- 快照绑定当前用户、项目、查询及匹配需求的 ID/版本。继续加载时查询或匹配结果变化返回 409；客户端不能把不同快照的批次拼接为完整结果。
- 层级字段包含 `parent_id / parent_title / parent_matches`；父项信息只来自同项目，`parent_matches` 表示父项是否也匹配当前查询。

看板、甘特和层级不受原表格页码限制。界面先自动载入最多 1,000 条匹配记录，仍有余量时提供“继续加载 / 加载全部剩余 / 停止加载”。累计条数等于查询总数且服务端确认末批后才显示完整；此前显示已载数量与总数。完整视图编辑或新建后刷新，会继续保持完整加载目标。

网络失败保留已验证批次，可从原游标重试；取消保留已载内容，可继续加载。查询变化时旧数据标为过期、禁止编辑并要求刷新。登录失效、权限撤回或项目删除时清除已载记录。旧项目或旧查询的迟到响应不会进入当前视图。

甘特从首批起使用全部匹配需求的排期时域，看板数量也来自全查询摘要。树在同一查询的完整记录集中连接父子关系；尚未载入的匹配父项可继续加载定位，筛选外父项仅作为关联上下文标识，不计入匹配总数。更新后重新排序，并恢复仍有效的滚动锚点与行焦点。

## 验证命令与结果

运行依赖统一由 `requirements.txt` 安装，测试工具 pytest 额外安装。后端使用临时 SQLite 和真实测试会话：

```bash
venv/bin/python -m pip install -r requirements.txt 'pytest>=8.0.0,<9'
venv/bin/python -m pytest \
  app/tests/test_requirement_workbench.py \
  app/tests/test_requirement_collaboration.py \
  app/tests/test_requirement_extensions.py \
  app/tests/test_requirement_integration.py \
  app/tests/test_requirement_projection.py \
  app/tests/test_requirement_reverse_links.py \
  app/tests/test_managed_case_execution.py \
  app/tests/test_requirement_project_cleanup.py \
  app/tests/test_auth_permissions.py \
  app/tests/test_dashboard_overview.py -q
```

本轮后端联合回归 **295 项通过**。覆盖权限撤回、项目边界、参数校验、幂等重放、批量部分失败、版本互锁、节点权限与进度、真实执行状态、人工执行证据、关系反查、完整范围投影、旧库迁移及项目删除清理。

```bash
cd client
npx vitest run src/utils/requirement*.test.js src/api/requirementLinks.test.js src/views/TestCaseManagement.test.js src/components/requirements
npm run build
```

前端联合回归 **20 个文件、180 项通过**；生产构建成功，仍有既有的大包体积提示。新增真实 Element Plus 嵌套弹窗测试，覆盖确认层级高于父弹窗、连续确认层级递增及取消结果；人工执行关闭和路由离开同时发生时，共用一次未保存确认。

### 本轮浏览器验证记录（2026-11-28）

本轮写入验证使用临时 SQLite、独立端口 `12159` 和隔离测试账号，样本包含 1,108 条需求；页面使用生产构建产物。未向业务库写入测试需求、人工执行结果或父子关系。

- 人工执行：创建项目共享轮次及固定环境，保存失败结果与说明，详情可回看环境、轮次、执行人和时间。管理用例失败 1 条、API 用例通过 1 条时，已完成执行为 2，通过率为 50%，执行覆盖率为 100%。
- 反向关联：管理用例详情展示 2 条关联需求；API 用例及缺陷详情各展示对应关联需求，缺陷入口可返回需求详情。管理用例中的未保存输入在跳转前提示，取消保留输入，放弃后完成跳转。
- 节点进度：项目测试节点配置为 75%，流转完成后为 100% 并显示真实结束时间；回退后恢复 75%，本次结束时间清空。
- 完整范围：看板和甘特均从首批 1,000 条继续加载到 1,108 条，显示完整状态；甘特显示全查询排期范围。层级中将已载入子需求关联至尚未载入的匹配父需求，页面显示明确提示，点击载入父需求后完成全部 1,108 条加载，并正确连接父子关系与缩进。
- 关闭保护：人工执行输入后按 Esc 只出现一次可见确认，确认层级高于执行弹窗；“继续填写”保留输入，“放弃并离开”关闭表单。已对需求模块共用确认入口修复层级，避免被局部高层级弹窗遮挡。
- 收尾复测期间浏览器控制台未记录 error。以上是本轮已执行路径的验证证据，不等同于生产并发或全部需求文档场景的完整验收。

人工执行写入与项目删除按相同顺序锁定项目行；外键开启的删除、事务回滚及 ID 复用已有自动回归。尚未专项实测 MySQL 上项目删除与新增轮次的并发互斥，SQLite 幂等并发测试不作为该互斥行为的证明。

### 此前浏览器验证记录

以下保留此前阶段的验证范围，本轮新增功能以紧邻上方记录为准。

实际 `localhost:5173` 与本地 MySQL 已验证视图入口、需求详情、个人标记入口、测试追踪、评论加载，以及独立详情返回原列表。验证期间本地后端退出造成的连接失败已通过恢复服务解决；这些只读验证未修改业务数据。

隔离浏览器验证使用临时 SQLite、独立端口和测试账号，已覆盖创建/评论/个人视图保存、批量优先级提交与结果、管理/API 用例同 ID 区分、执行结果弹窗、2 条关联用例中 1 条通过时的 100% 通过率/50% 执行覆盖率、看板成功移动及流程拒绝回退、甘特排期、层级、嵌套筛选、草稿保存/恢复、连续创建和自定义必填字段。该轮验证时看板、甘特及层级仍显示当前页；本轮完整范围实现见上文“完整范围投影”。草稿仅在当前浏览器，按用户/项目隔离，最多 20 条、保留 30 天。

最终浏览器复测确认：独立详情返回时保留关键词/嵌套筛选/视图配置，焦点回到同一需求按钮；连续创建两条时正文及 Undo/Redo 历史清空，关闭后未再出现 wangEditor 已销毁实例的延迟事件错误。实际写入验证全部在隔离 SQLite 中完成。

### 隔离性能测量

2026-11-28 列表与详情阶段执行的性能基准保存在 `doc/requirement-management-benchmark.json`：临时 SQLite 中 10,006 条需求，单进程、并发 1、无网络、每接口预热 5 次/采样 30 次。100 行列表 P95 为 40.72 ms，组合筛选列表 49.04 ms，详情 3.43 ms，概览 5.50 ms。该样本用于本机回归，不代表生产 MySQL、真实网络或大规模执行历史的性能验收。复测命令：

```bash
venv/bin/python -m app.tests.benchmark_requirement_workbench --output doc/requirement-management-benchmark.json
```

本轮另外在隔离 SQLite 和真实测试会话下测量完整范围投影：匹配 10,000 条需求，单批 500 条，首批约 0.093 秒、18 条 SQL、约 193 KB；连续读取 20 批并验证全部 10,000 条约 1.602 秒，单批载荷约 192–193 KB。测量采用 Flask 测试客户端，不含真实网络与浏览器渲染时间；测试种子含大描述，但投影查询不读取或返回描述正文。这是本机隔离测量，不是生产 MySQL 的吞吐、并发或性能承诺。复测命令：

```bash
venv/bin/python -m pytest app/tests/test_requirement_projection.py::test_large_scope_uses_bounded_payloads_and_queries_without_loading_html -q -s
```
