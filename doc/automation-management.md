# 自动化管理实现说明

更新：2026-12-02。自动化详情以场景用例为单位组织步骤、运行配置和报告。左侧导航只包含场景目录和场景用例；UI 自动化、通知和独立测试数据管理仍不在本模块范围内。

## 步骤与执行语义

| 类型 | 配置 | 行为 |
| --- | --- | --- |
| `api` / `case` | 关联已保存接口或单接口用例 | 接受运行时读取来源当前配置并冻结；允许重复导入，生成独立步骤 ID |
| `http` | `request`，使用现有 RequestSpec 字段 | 直接 HTTP 请求；cURL 由前端解析为同一配置，不执行 Shell |
| `group` | `{}` | 顺序执行子步骤 |
| `if` | `left`, `operator`, `right` | 运算符支持 eq/ne/gt/gte/lt/lte/contains/exists/truthy；分别执行 children 或 else 分支 |
| `for` | `count`, `index_variable` | 非负整数次数或完整 `{{variable}}`；索引从 0 开始 |
| `foreach` | `items`, `item_variable`, `index_variable` | 遍历 JSON 数组或完整变量引用；循环变量在结束后恢复外层值 |
| `script` | `script: {enabled, language, code}` | 复用受限 Python 解释器和 `ctx` API，不允许任意 Python/系统调用 |
| `database` | `connection_id`, `sql`, `params`, `output_variable` | 使用项目预配连接执行单条参数化语句；输出可供后续步骤使用 |
| `wait` | `seconds` | 非负秒数或变量；单次最多 300 秒，可取消 |
| `scenario` | `task_id` | 引用同项目已启用场景，接受运行时递归冻结子步骤；拒绝循环引用 |

新导入的单接口用例必须具有 `api_id`，不提供调试用例导入入口。已存在的旧关联仍兼容读取与执行。

场景“导入”会深拷贝步骤树，之后两边独立编辑；场景“引用”会在每次接受运行时读取被引用场景的最新步骤，并冻结到该次运行。引用的子步骤使用外层场景的环境、循环次数、失败策略和间隔，不额外继承来源场景的运行配置。

## 模块边界

- `app/services/automation_plans.py`：步骤配置校验、事务内增删改、来源归属、树结构、场景复制与引用、稳定 ID、冻结执行计划。该层不执行 HTTP、Python 或 SQL，也不自行提交事务。
- `app/routes/automation_workspace.py`：分页来源摘要、数据库连接摘要、步骤创建与场景导入、预检查、活动运行发现和脱敏快照。
- `app/services/automation_executor.py`：手动、Cron、Webhook 的统一入口，复用 API/用例加载器、宿主和引擎。
- `app/engine/api_engine/workflow.py` 与 `runner/workflow_runner.py`：结构化流程静态检查、分支与循环执行、脚本/数据库/等待步骤、结果证据。HTTP 步骤仍复用现有 StepExecutor。
- `ApiEngineRun`：加密输入快照、幂等、队列、取消、租约和持久化报告。任务模块不另建运行状态机。
- `AutomationRunDialog`：环境覆盖、检查已保存配置、保存并执行或执行已保存版本。
- `AutomationReport`：实际运行状态、验证结论、步骤证据与冻结配置。旧历史没有采集的证据不会补造。

## 数据与事务规则

`automation_task_cases` 继续作为步骤存储，新增 `step_type`、`name`、`config`、`parent_id`、`branch`。旧行的 `step_type=NULL` 从 `api_id`/`case_id` 推导类型；旧关联 ID、启用状态与排序不改变。

GET 步骤接口返回平铺节点；只有 group/if/for/foreach 能作为可编辑父节点，else 只允许挂在 if 下。服务端验证父节点属于同一场景、拒绝循环与孤儿节点。删除容器同步删除全部后代，保留原接口/用例资源。

批量导入先验证全部来源再写入；场景复制先验证来源配置、节点数和合并深度，再创建全部副本。排序请求必须包含当前全部步骤的完整排列；序号用于同父节点同分支的先后顺序，不改变父子关系。新增或修改步骤类型使用新建操作，PATCH 不允许把现有节点原地转换为另一类型。

每个场景最多 1000 节点、最多 16 层；引用展开后同样检查节点数和深度。引擎另对循环实际产生的实例数、运行时长及证据大小施加上限。

禁用容器会连同其子树排除出执行计划。运行来源清单保留 `enabled` 与 `effective_enabled`，区分节点自身启用与父级停用造成的跳过。普通节点 ID 为 `task-{行ID}`；引用子节点加入引用节点路径前缀，重复引用也不会覆盖证据。排序不改变逻辑 ID。

纯根级 HTTP/API/用例场景仍使用原 requests 顺序计划；含结构化步骤时增加 `workflow` 树，每个 request 节点通过 `config.request_id` 关联 requests 中的 `step_id`。结构化流程的 `source.planned_steps=null`，由界面显示动态执行规模，避免把未选分支或循环当成固定分母。控制步骤本身成功不代表验证通过；真实断言与请求证据决定验证结论。

普通顺序场景在相邻启用 HTTP 步骤间等待，末项不额外等待。结构化场景的 HTTP 节点按配置的间隔执行；需要明确位置的等待时可加入 wait 节点。

## 接口

以下路径相对 `/api/projects/{project_id}/automations`；全部沿用项目读写或执行权限与 CSRF 校验。

| 方法/路径 | 用途 |
| --- | --- |
| GET `/sources?kind=api或case或scenario&keyword=&page=&per_page=` | 来源摘要，页大小最多 100；scenario 可传 `exclude_task_id` |
| GET `/database-connections` | 当前项目允许的连接 `id/name`，不返回 URL、用户名或密码 |
| GET `/{task_id}/cases` | 完整平铺步骤列表，包含旧 ref 摘要与新节点字段 |
| POST `/{task_id}/cases` | `items:[{kind,id}], append, parent_id, branch`；批量导入接口/单接口用例 |
| POST `/{task_id}/steps` | 新建 `{step_type,name,config,parent_id,branch,enabled}`，返回 201 |
| PATCH `/{task_id}/cases/{step_id}` | 编辑 name/config/parent_id/branch/enabled；可附同值 step_type |
| DELETE `/{task_id}/cases/{step_id}` | 删除节点及全部后代 |
| PUT `/{task_id}/cases/order` | `{order:[{id,sort_order}]}`，必须包含完整列表 |
| POST `/{task_id}/steps/import-scenario` | `{source_task_id,parent_id,branch}`，深拷贝并返回 201 |
| POST `/{task_id}/validate` | 检查已保存计划，可选 environment_id；不执行业务请求、脚本或 SQL |
| GET `/{task_id}/runs/active` | 当前任务活动运行 |
| GET `/{task_id}/runs/{run_id}/snapshot` | 授权后读取本次脱敏配置 |

例如新建一个分组，然后将 HTTP 步骤添加到该分组：

```json
{"step_type":"group","name":"订单校验","config":{}}
```

```json
{
  "step_type":"http",
  "name":"读取订单",
  "parent_id":123,
  "branch":"children",
  "config":{"request":{
    "method":"GET",
    "url":"https://example.test/orders/{{order_id}}",
    "assertions":[{"type":"status_code","config":{"expected":200}}]
  }}
}
```

## 运行策略与数据库连接

自动化沿用 `API_ENGINE_PROJECT_POLICIES`。请求仍受允许方法、目标域、插件和运行预算限制；默认方法仅 GET/HEAD/OPTIONS。预检查发现未授权方法或无有效验证时会返回具体错误，不会自动放宽策略。

数据库连接配置位于 `API_ENGINE_PROJECT_POLICIES[str(project_id)].database_connections`，形式为 `{connection_id: {name, url, read_only}}`。URL 和凭证由部署配置提供，不在前端保存。`read_only` 默认 true，仅允许 SELECT；明确设置 false 的连接可执行单条 INSERT/UPDATE/DELETE。拒绝 DDL、多语句、注释和 SQL 字符串插值，输入通过 `:parameter` 与 `params` 传递。连接访问和操作超时仍受宿主运行策略约束。部署方应配合数据库账号本身的权限限制。

完整受管运行需要 `AUTOMATION_ENGINE_ENABLED=true`（或 `API_ENGINE_V2_ENABLED=true`）、`API_ENGINE_STORAGE_KEY` 和宿主运行表迁移。不要随意替换存储密钥，否则旧快照无法解密。同一任务存在活动运行时拒绝重复新运行；相同幂等键与有效配置可查询原运行。取消不表示撤销已完成的外部副作用。

Cron 校验沿用 APScheduler，星期数字为 0=周一至 6=周日，页面展示实际时区。Webhook 令牌仅向有更新权限的用户展示；切换触发方式后旧令牌不能触发任务。删除场景保留历史记录。

## 数据库迁移

新部署由建表流程创建字段；已有数据库必须在启用新版服务前显式运行增量迁移：

```bash
AUTOMATION_DATABASE_URI='<目标数据库连接串>' \
  venv/bin/python -m app.migrations.automation_steps_migration
```

迁移只添加缺失的 enabled、step_type、name、config、parent_id、branch 及父节点索引，可重复执行；不更新或删除业务行。连接串通过环境注入，不写入仓库。执行前核对目标环境，执行后核对旧记录条数、关联 ID 与 enabled 值。

## 验证

```bash
venv/bin/python -m pytest \
  app/tests/test_automation_workspace.py \
  app/tests/test_automation_workflows.py \
  tests/api_engine/unit/test_workflow_execution.py \
  tests/api_engine/platform/test_workflow_host.py -q
```

自动化 CRUD/编译专项使用临时 SQLite；完整集成覆盖持久化节点 → build_plan → host.inspect_spec/prepare → ApiEngine.run。HTTP 使用内存 FakeTransport，数据库步骤只访问测试创建的临时 SQLite 文件。覆盖树归属/循环、级联删除、原子复制、引用冻结、重复引用唯一 ID、禁用父节点、各类型配置、只读权限、连接摘要脱敏、禁止调试用例导入，以及增量迁移幂等和旧字段保留。测试不连接真实业务数据库或发送业务 HTTP 请求。
