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

## 外观与配色

在 `/settings?tab=appearance` 选择浅色 / 深色模式、四套预设配色，或自定义主题色、主要按钮文字、正文与辅助文字。两种模式分别保留配色；编辑时仅更新右侧预览，点击“保存设置”后应用到需求、接口、自动化、用例和 Bug 管理。支持撤销、恢复默认、十六进制颜色校验及文字对比度提示。

设置通过 `atp_appearance_settings` 保存在当前浏览器，刷新后自动恢复，同源的其他标签页也会同步；不跨浏览器或设备同步。旧版仅包含主题、侧边栏和分页偏好的设置仍兼容。状态、优先级、HTTP 方法、步骤类型和用户设置的标签颜色保留各自语义。

公共颜色由 `src/utils/appearance.js` 生成 Element Plus 及 `--app-*` 变量，`src/assets/appearance.css` 处理按钮等公共控件的前景色。新增模块应使用这些变量，避免重新定义局部主色或写死普通文字颜色。

## 资源链接

接口管理支持通过 URL 定位已保存的资源，并保留 `projectName` 参数：

- 接口：`/projects/:projectId?projectName=testProject&api_id=ID`
- 接口管理下的接口用例：`/projects/:projectId?projectName=testProject&api_id=ID&case_id=ID`
- 需求抽屉：`/projects/:projectId/requirements?projectName=testProject&detail=ID`

打开接口或接口用例、切换页签时，地址栏会同步当前资源；复制链接到新窗口或刷新页面可恢复该资源。浏览器前进、后退会保留本页未保存的草稿，但刷新页面不会保存草稿，请先保存修改。

需求抽屉全屏按钮旁的链接按钮可复制当前需求链接，同时保留列表筛选条件。团队分享时应使用同事可访问的部署域名；`localhost` 仅指向访问者本机。资源链接仍受原有登录和访问权限控制。

## 接口目录拖放

新增接口目录默认排在所属层级最上方。目录拖到其他目录前后可排序或更换层级，放到目录上则成为其子目录。插入线表示前后位置，整行高亮表示放入。禁止将目录放入自身或后代。

拖动时以 35% 不透明度显示当前条目的单行图标和名称，预览位于鼠标下方；展开目录的子树不进入预览，便于看清目标文字和落点。

接口可拖入任意目录或末尾的“未分类”，也可放到其他接口前后修改所属目录和顺序。接口用例仅能在所属接口内排序；拖到所属接口外松开不修改数据。“未分类”作为接口落点保留，本身不能拖动。

拖放通过 `PUT /api/projects/:projectId/folders/tree/move` 按来源、目标和落点原子更新，刷新或换浏览器后仍保留。保存期间暂停拖动，失败时恢复原位置；成功后读取数据库中的完整目录树，同时保留展开状态、选中资源和未保存的请求草稿。

已有数据库启用前运行增量迁移，给 `apis` 和 `test_cases` 增加 `sort_order`；原有目录排序字段沿用，旧记录不重写：

```bash
API_TREE_DATABASE_URI='<目标数据库连接串>' \
  venv/bin/python -m app.migrations.api_tree_ordering_migration
```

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
