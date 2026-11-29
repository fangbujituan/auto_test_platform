# 质量指标看板

入口：`/dashboard`。看板使用现有 Vue 3、Element Plus 和 ECharts，不引入其他管理后台框架或演示数据。

## 架构

`Dashboard.vue → useDashboard → api/dashboard.js → /api/dashboard/overview → dashboard_service → ORM`

- 页面负责布局与已有模块的导航；组合函数负责筛选、快照和刷新生命周期。
- 看板路由按需加载，图表与页面样式随看板加载，不增加其他页面的首次加载体积。
- `DashboardChart.vue` 统一图表注册、动画、容器 resize、主题变化和实例清理。图表仅按需注册 ECharts 模块。
- `dashboard.css` 所有看板规则限定在 `.dashboard-page` 内；弹窗规则限定在 `.execution-dialog`，不会影响其他模块。
- 路由负责登录校验、参数校验与错误响应；聚合服务负责数据库查询。没有迁移、新增模型或新增运行依赖。
- 保留 `/stats` 和旧 quality trend 的兼容接口；新页面仅使用 `/overview`，避免混用旧全库统计范围。

## 数据范围与指标口径

`GET /api/dashboard/overview?days=30&project_id=123`

`days` 支持 7、14、30、90，`project_id` 可省略。按 Asia/Shanghai 自然日统计，包含今天；对比区间为此前等长时间。响应沿用 `{code: 0, data: {...}}`，禁止浏览器缓存。

| 指标 | 真实来源与口径 |
| --- | --- |
| 项目范围 | 当前登录用户的 ProjectMember 关系；显式选择无权项目返回 403 |
| 资产 | 启用 Api、TestCaseManagement、TestCase；当前目录、需求；未删除自动化任务 |
| 执行量、趋势、分布 | TestResult 与 TaskExecutionDetail 两种步骤来源合并，任务父记录不再次计入步骤数 |
| 通过率 | 通过步骤 / 全部步骤（包括跳过、未知）；没有步骤返回 null |
| 平均耗时 | 有效的非负步骤耗时，单位秒；没有样本返回 null |
| 接口覆盖 | 启用接口中已绑定启用管理用例或启用自动化任务的接口，按 distinct 接口去重；依据显式绑定，不猜测 URL |
| 待处理缺陷 | open、in_progress、reopened；高优先级为 high、critical；分布包含所有缺陷状态 |
| 最近执行 | 时间范围内最近 8 条接口结果/自动化批次；completed 结合结果归一，保留 execution_status 原流程状态 |
| 自动化运行 | 当前未删除任务、启用任务、时间内执行批次及当前仍在 running 的批次 |
| AI 测评 | 当前用户、所选时间范围，独立于项目；排除 is_demo/is_deleted，UTC 时间转到同一自然日窗口 |

资产为当前库存，执行与测评遵循时间范围。无样本比例显示 `—`，零数量显示 `0`。看板不生成随机趋势，也不向现有数据库写入样本。

## 交互

项目/时间切换会清理旧快照并取消过期请求；手动刷新、每 60 秒自动刷新，后台标签暂停轮询，恢复可见时刷新。失败显示错误；同一筛选保留上次快照并标记待更新，禁止导出过期数据。卸载清理计时器、请求、观察器和图表。

CSV 导出当前筛选快照，包括资产、趋势、项目、最近执行、缺陷/用例状态、自动化和个人测评；并非全量历史执行导出。使用 UTF-8 BOM，正确引用换行/引号，转义可能被表格识别为公式的文本字段。

## 设计参考

通过 GitHub 官方 REST API 核实以下仓库许可证并读取实际看板源码。仅参考布局与组件划分，从零编写本项目实现，没有复制模板源码。

- [vue-pure-admin welcome](https://github.com/pure-admin/vue-pure-admin/blob/main/src/views/welcome/index.vue) — MIT；响应式 KPI、主趋势和侧栏、记录表格。
- [Vben Element Plus analytics](https://github.com/vbenjs/vue-vben-admin/blob/main/apps/web-ele/src/views/dashboard/analytics/index.vue) — MIT；概览、分布图及图表组件分离。
- [Apache ECharts](https://github.com/apache/echarts) — Apache-2.0；沿用项目已有依赖绘制混合趋势和环图。

## 验证

运行依赖统一由根目录的 `requirements.txt` 安装；以下命令同时额外安装测试工具 pytest，pytest 不属于运行依赖。

```sh
venv/bin/python -m pip install -r requirements.txt 'pytest>=8.0.0,<9'
venv/bin/python -m pytest app/tests/test_dashboard_overview.py -q
cd client
npx vitest run src/composables/useDashboard.test.js src/utils/dashboard.test.js src/api/dashboard.test.js
npm run build
```

后端测试使用临时 SQLite，不写开发数据库；覆盖权限、日期边界、两种执行来源、删除过滤、绑定去重、测评范围、空值及错误响应。前端测试覆盖请求竞争与清理、自动刷新、空样本、趋势总量和 CSV 引用与公式转义。
