# Skill / Agent / CLI 测评

三类测评共用项目之外的列表、详情和公共页头。测评页面不显示项目切换，数据按当前登录用户隔离。记录存入 `evaluations`，每条记录对应一次执行；需要重跑时新建记录，保留历史结果。

## 启动与迁移

```sh
source venv/bin/activate
python -m app.migrations.evaluation_migration
python run.py
```

迁移只新增或补齐测评表，不重建项目与现有测试表。开发环境自动启动数据库队列 worker；任务先入库再执行，浏览器刷新不会丢失记录。执行中断且租约超时的任务标记失败，不自动重跑有副作用的任务。取消会终止执行进程组。生产多进程部署建议关闭内嵌 worker，单独运行：

```sh
EVALUATION_WORKER_ENABLED=false python -m app.services.evaluation_worker
```

Web 服务也设置 `EVALUATION_WORKER_ENABLED=false`。单 worker 串行执行，多个 worker 使用数据库条件更新争抢任务。长任务依靠租约和心跳维持所有权。首版没有调度优先级、自动重试或分布式沙箱资源管理。

## 默认可用能力

- CLI：`Python CLI 基础验收` 真实执行 `python3 --version`，验证退出码和标准输出。可在套件配置中增加其他命令及断言。
- Skill：`Skill 调用冒烟` 使用 skill-up v0.14.0 检查 Agent 加载 Skill 后能否返回能力说明。它只验证基本调用与输出格式，业务正确性需编写专门的用例和断言。
- Agent：已有独立列表、详情和执行记录。配置 `type: agent` 的 skill-up 套件后可运行；默认不放置虚构的 Agent 用例。

## Skill 引擎

ATP 通过 argv 调用官方 skill-up，不复制其源码。当前适配器已验证 **v0.14.0**。从 [官方 Release](https://github.com/alibaba/skill-up/releases/tag/v0.14.0) 下载对应系统与架构的二进制，按官方 checksums 校验。设置 `EVALUATION_SKILL_UP_BIN` 为二进制绝对路径；默认读取项目 `.tools/skill-up`。二进制与运行产物不提交 Git。

执行协议：`skill-up run <eval.yaml> --output-dir <run> --iteration 1 --parallelism 1 --format html --event-log <run>/events.jsonl`。解析 `iteration-1/result.json` 中的用例与断言，保留 JSON、HTML、事件和日志文件。退出码 1 的失败报告仍会展示。基线 `without_skill` 不混入 `with_skill` 的通过率。

## Skill 来源和执行 Agent

创建 Skill 测评需要选择用例套件、Skill 来源和执行 Agent。来源可为：

- **本地文件/目录**：是 ATP 服务端文件系统中的路径。目录须含 `SKILL.md`；选择 `SKILL.md` 时带上同目录支持文件，其他 Markdown 文件按单文件 Skill 处理。来源只读复制到每次执行的独立目录。
- **HTTPS Git 仓库**：填写仓库根 URL，可选分支/标签及 Skill 子目录；不支持带凭证的 URL、网页 tree/blob 链接或 SSH 地址。默认允许 GitHub、GitLab、Gitee；私有平台由管理员配置允许的域名与访问方式。未实现浏览器本地文件上传。

执行 Agent 配置在 `app/config/evaluation_agents.json`：

- Codex 使用 skill-up 内置适配器，复用服务端 CLI 的现有登录。可用性检测只验证命令安装，不保证模型鉴权成功。默认使用单轮用例和 `workspace-write`；不启用绕过沙箱参数。v0.14.0 的多轮 resume 行为不同，因此本机适配器拒绝多轮及用户模拟器。
- 其他执行 Agent 使用独立配置入口，尚未配置时禁用。需提供其实际可调用的命令或 HTTP 接口，并按 [skill-up 自定义引擎协议](https://github.com/alibaba/skill-up/blob/v0.14.0/docs/design/custom-engine.md) 配置 `engine.custom`；不会假设桌面产品存在 CLI。

## 配置

| 环境变量 | 默认值 / 用途 |
| --- | --- |
| `EVALUATION_SUITES_FILE` | `app/config/evaluation_suites.json`，服务端管理的用例、命令与断言 |
| `EVALUATION_AGENTS_FILE` | `app/config/evaluation_agents.json`，执行 Agent 注册表 |
| `EVALUATION_RESULTS_DIR` | 项目 `evaluation-results/`，每条测评一个 ID 子目录 |
| `EVALUATION_SKILL_UP_BIN` | 项目 `.tools/skill-up` |
| `EVALUATION_WORKER_ENABLED` | `true`，测试环境不启动后台线程 |
| `EVALUATION_LOCAL_SKILL_ROOTS` | ATP 根目录、`~/.codex/skills`、`~/.agents/skills`；多个根用系统路径分隔符分隔 |
| `EVALUATION_GIT_HOSTS` | `github.com,gitlab.com,gitee.com`，逗号分隔 |

套件和 Agent 配置由管理员维护，API 只接受套件 ID 与来源，不接受 Shell 命令或环境变量值。需要传给引擎的凭证在服务端环境中设置，并在 `envKeys` 中声明名称。结果以鉴权下载提供，HTML 作为附件，不以内嵌脚本执行。删除为软删除，不立即清理文件。

## 验证

运行依赖统一由根目录的 `requirements.txt` 安装；以下命令同时额外安装测试工具 pytest，pytest 不属于运行依赖。

```sh
venv/bin/python -m pip install -r requirements.txt 'pytest>=8.0.0,<9'
venv/bin/python -m pytest app/tests/test_evaluation_api.py app/tests/test_evaluation_runner.py -q
cd client
npx vitest run src/api/evaluation.test.js
npm run build
```

测试使用隔离 SQLite 和临时目录。检测到本地 skill-up 后，会通过真实二进制运行确定性本地测试替身，验证进程、断言与报告协议；不会调用真实 Codex 或付费模型，也不据此宣称 Skill 的业务能力已通过。

## 演示数据

需要预览列表分页、各类状态和节点详情时，可为已有用户显式生成 mock 数据：

```sh
# 先查看会新增多少条，不迁移数据库，也不创建记录或产物
venv/bin/python -m app.seed_evaluation_demo --username test --dry-run

# 为指定已有用户生成数据，不创建用户、不启动服务
venv/bin/python -m app.seed_evaluation_demo --username test

# 按需为所有已启用用户生成；不会涉及未启用用户
venv/bin/python -m app.seed_evaluation_demo --all-users
```

每个用户的 Skill、Agent、CLI 各生成 12 条记录，包含待执行、排队中、进行中、已完成、失败和取消状态。Skill 示例涵盖本地路径、仓库 URL 和不同执行 Agent；三个模块的详情均包含模拟节点、检查项、日志，以及可下载的演示 JSON / Markdown 报告。

记录名称带 `[演示]`，接口返回 `isDemo: true`，报告也明确注明未执行真实 Agent、Skill 或 CLI。进行中和排队状态是静态展示，不会进入真实执行队列，不会触发进程或模型调用。演示记录可以直接在列表删除；该操作只影响选中的演示记录。

脚本按用户和固定套件 ID 幂等生成。重复运行不会增加重复记录、覆盖已有内容或恢复已删除的演示，也不会修改真实测评。完成上节测试依赖安装后，演示数据测试可独立运行：

```sh
venv/bin/python -m pytest app/tests/test_evaluation_demo.py -q
```
