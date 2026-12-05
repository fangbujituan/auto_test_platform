# 项目设置

项目详情左侧的「项目设置」仅对当前项目负责人显示，集中提供基本信息、成员管理、接口默认值及现有项目资源入口。基本信息与接口默认值保存在服务端，刷新或更换设备后仍生效。项目名称、简介、图标、颜色、状态及接口默认值共享一个修订版本，避免多个窗口覆盖彼此的设置。

## 权限与数据范围

- 项目设置入口及 `GET/PUT /api/projects/{project_id}/settings` 均要求当前用户在本项目的成员角色为 `owner`。项目管理员 `admin`、普通成员和只读用户不能查看或修改项目设置。
- 平台管理员身份不绕过本项目负责人检查；平台管理员同时具有本项目 `owner` 成员身份时才允许访问。其他项目的负责人身份也不会授予当前项目设置权限。
- 负责人访问仍保留已有项目权限约束：读取需要 `project:read`，写入需要 `project:manage_member`。后端独立拒绝直接请求，隐藏菜单不是唯一保护。其他模块及历史基本信息、删除接口继续使用原有权限规则。
- 普通项目读者通过 `/context` 获取菜单权限标记和默认环境，接口调试不依赖完整设置接口，也不会获取完整配置或设置页资源统计。
- 默认环境仅允许选择本项目的环境。环境被删除后，该默认值回退为空；设置读取不会因此创建或修改数据库记录。
- 资源概览统计当前项目全部接口、需求、缺陷、测试用例管理条目、成员及环境，不受其他工作台的筛选条件影响。`test_cases` 指测试用例管理条目，不包含接口下的派生接口用例。
- 图标及颜色同时返回给项目列表；历史项目默认使用文件夹图标及 `#6366f1`。

## 配置与实际行为

| 配置 | 约束 | 行为 |
| --- | --- | --- |
| 项目名称 | 去除首尾空格后 2–100 字符，全平台唯一 | 更新项目显示名称 |
| 项目简介 | 最多 2000 字符 | 保存项目说明 |
| 图标 | `folder`、`connection`、`box`、`flag`、`lightning` | 项目视觉标识 |
| 颜色 | `#` 加六位十六进制字符 | 项目图标颜色 |
| 默认环境 | 当前项目环境，或 `null` | 接口调试省略环境选择时使用；显式选择或显式清空优先 |
| 请求超时 | 1–300 秒整数，默认 30 秒 | 接口调试未单独配置超时时使用；接口/用例/执行中的明确设置优先 |
| 跟随重定向 | 布尔值，默认 `false` | 接口调试的默认 HTTP 重定向行为；明确请求配置优先 |
| 项目状态 | `1` 启用、`0` 停用 | 延续现有状态语义：停用后受管 API 执行被禁止，不代表所有模块进入只读归档状态 |

执行默认值用于已保存接口、临时接口、接口用例调试，以及多接口顺序运行。这些调试适配器中的 `timeout: null` 表示继承项目默认，明确填写的超时优先。原始 v2 受管请求仅在省略 `timeout` / `allow_redirects` 时继承项目默认，显式 `timeout: null` 仍按原有协议校验失败。两类调用省略 `environment_id` 都使用项目默认环境，显式 `environment_id: null` 表示不使用环境。

自动化任务与独立用例自身的明确执行配置保留优先级，并非全部任务默认值均由此模块覆盖。项目设置不覆盖平台执行上限、安全策略或目标访问限制。

成员管理、环境与全局变量继续使用各模块已有服务。需求自定义字段和工作流仍在需求模块管理，未纳入本次页面。页面不保存缺少实现的通知、Mock 或 AI 开关。

## API

`GET /api/projects/{project_id}/context` 需要本项目 `project:read` 权限，仅返回：

```json
{
  "code": 0,
  "data": {"can_manage_settings": false, "default_environment_id": null}
}
```

`can_manage_settings` 依据本项目实际 `owner` 成员身份计算。`GET /api/projects` 的每个项目也包含这一布尔字段，供项目卡片判断是否显示设置入口。平台管理员拥有本项目负责人身份时，即使列表中的 `role` 仍显示 `platform_admin`，此字段也会正确返回 `true`。默认环境返回当前有效的项目默认环境 ID，未设置或已删除时返回 `null`。

`GET /api/projects/{project_id}/settings` 仅向本项目负责人返回完整设置；非负责人返回 403。成功响应：

```json
{
  "code": 0,
  "data": {
    "project": {"id": 1, "name": "示例项目", "description": "项目说明", "status": 1},
    "settings": {
      "revision": 0,
      "icon": "folder",
      "color": "#6366f1",
      "default_environment_id": null,
      "request_timeout": 30,
      "follow_redirects": false
    },
    "permissions": {"manage": true, "delete": true},
    "stats": {"apis": 0, "requirements": 0, "bugs": 0, "test_cases": 0, "members": 1, "environments": 0},
    "environments": []
  }
}
```

`PUT /api/projects/{project_id}/settings` 同样仅允许本项目负责人调用，支持部分更新：

```json
{
  "revision": 0,
  "name": "示例项目",
  "description": "新的说明",
  "settings": {"request_timeout": 45, "follow_redirects": false}
}
```

成功后返回与 GET 相同的完整数据，`revision` 递增。缺少版本返回 428；过期版本或重复名称返回 409；字段错误返回 400；跨项目默认环境及越权写入返回 403。未知字段、字符串数字及布尔值伪装的整数会被拒绝。接口支持部分更新；页面的基本设置和接口执行页签共享草稿，统一提交名称、简介及配置，状态操作则仅提交 `status`，均使用当前修订版本防止覆盖。

兼容接口 `PUT /api/projects/{project_id}` 保留原基本信息请求格式，但同样需要 `project:manage_member`，并更新共享修订版本。其历史表单携带的 `id` 被忽略，项目归属始终以路径为准；历史 `description: null` 按空简介处理。

## 数据库升级

本次只新增 `project_settings` 表，不对 `projects` 或已有环境表进行 ALTER，也不回填项目数据。未保存过设置的项目在读取时使用默认值，`revision` 为 0。新部署的应用初始化会通过已有 `db.create_all()` 创建该表；已有部署也可在启动新版本前显式执行幂等迁移：

```bash
PROJECT_SETTINGS_DATABASE_URI='mysql+pymysql://USER:PASSWORD@HOST/DB' \
  python -m app.migrations.project_settings_migration
```

迁移必须显式指定目标数据库，不加载 `.env` 或隐式选择开发库。它只创建新表；重复运行保留已有配置，发现缺少平台基础表或不完整的新表时明确报错。

## 删除项目

删除使用现有 `project:delete` 权限和单一数据库事务，连同已有删除范围一并清理项目设置、环境、前置 URL、环境变量、全局变量和全局请求头。删除任一步失败会整体回滚。

当前删除链路尚未覆盖自动化任务、项目文件、测评资源及受管接口执行记录的完整生命周期。有这些关联资源时返回 409 并保留全部数据，不尝试绕过外键或仅删除项目主体。页面会呈现具体阻止删除的资源类别。数据库外键冲突也返回 409，避免残留不完整数据。

## 验证

```bash
venv/bin/python -m pytest app/tests/test_project_settings.py app/tests/test_project_settings_migration.py -q
```

隔离 SQLite 数据库启用外键并使用真实会话，覆盖负责人专属访问、项目管理员/普通成员/只读用户/平台管理员拒绝、平台管理员兼任负责人、跨项目负责人隔离、最小执行上下文、字段校验、持久化、并发修订、环境回退、旧接口兼容及删除事务回滚。执行默认值的实际传递另由接口执行集成测试覆盖。
