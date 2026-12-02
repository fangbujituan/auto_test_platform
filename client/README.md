# ATP 前端 (Vue 3 + Vite)

自动化测试平台前端，基于 Vue 3 + Element Plus + Vite 构建。

## 技术栈

- Vue 3（Composition API / `<script setup>`）
- Vite 7.x — 构建工具
- Element Plus — UI 组件库
- Vue Router 4 — 路由管理
- Axios — HTTP 客户端
- WangEditor — 富文本编辑器

## 快速开始

```bash
npm install
npm run dev
```

开发服务器运行在 http://localhost:5173

## 构建

```bash
npm run build
npm run preview   # 预览构建产物
```

## 资源链接

接口管理支持通过 URL 定位已保存的资源，并保留 `projectName` 参数：

- 接口：`/projects/:projectId?projectName=testProject&api_id=ID`
- 接口管理下的接口用例：`/projects/:projectId?projectName=testProject&api_id=ID&case_id=ID`
- 需求抽屉：`/projects/:projectId/requirements?projectName=testProject&detail=ID`

打开接口或接口用例、切换页签时，地址栏会同步当前资源；复制链接到新窗口或刷新页面可恢复该资源。浏览器前进、后退会保留本页未保存的草稿，但刷新页面不会保存草稿，请先保存修改。

需求抽屉全屏按钮旁的链接按钮可复制当前需求链接，同时保留列表筛选条件。团队分享时应使用同事可访问的部署域名；`localhost` 仅指向访问者本机。资源链接仍受原有登录和访问权限控制。

## 接口目录排序

新增接口目录默认排在所属层级最上方。拖动目录到同级目录前后即可调整顺序；移动到其他父目录仍使用目录菜单中的“移动”操作。“未分类”、接口和接口用例不参与目录排序。

顺序通过 `PUT /api/projects/:projectId/folders/reorder` 提交完整同级目录 ID 列表，事务写入数据库的 `api_folders.sort_order`，刷新或换浏览器后仍保留，无需数据库迁移。保存期间暂停拖动，失败时恢复原顺序；目录列表发生变化时重新加载后再排序。

## 测评

顶部 Agent、Skill、CLI 测评分别进入 `/evaluations/agent`、`/evaluations/skill`、`/evaluations/cli` 列表。三类复用列表和详情组件，详情路径为 `/evaluations/<type>/<evaluationId>`。搜索条件与分页参数保留在 URL 中。

测评页面使用不带项目切换的公共页头，并保留公共页尾；项目页面仍保留项目切换。测评记录通过 `/api/evaluations` 接口查询、创建、执行、取消和删除，不再读取本地演示数据或保存浏览器删除状态。

新建测评时从 `/api/evaluation-suites` 选择服务端配置的测评对象和用例套件。没有可用套件时显示配置提示。创建后在详情页开始测评；执行中的列表和详情自动刷新，终态停止轮询。详情展示实际节点、检查项的预期与实际、执行日志和可下载产物，所有产物请求使用当前登录鉴权。

Skill 测评另外选择来源和执行 Agent：来源支持 ATP 服务端本地文件 / 目录，或 HTTPS Git 仓库（可指定分支 / 标签与仓库内 Skill 目录）；执行 Agent 来自 `/api/evaluation-agents`。前端不会提交任意 Shell 命令，来源访问范围与 Agent 执行配置由服务端管理。

## 项目结构

```
src/
├── api/            # 后端 API 请求封装
├── components/     # 公共组件（AI 聊天、JSON 编辑器、环境变量面板等）
├── views/          # 页面视图
├── router/         # 路由配置
├── App.vue         # 根组件
└── main.js         # 入口文件
```
