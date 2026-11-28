# 登录与认证部署说明

更新时间：2026-11-28。

当前默认使用用户名密码登录。两种认证模式共用 ATP 用户、数据库会话和项目权限；租户 SSO 目前完成接口准备，未注册真实适配器，尚不能连接真实供应商账号登录。此范围对应“尚未申请，先完成默认登录和 SSO 接口准备”。

后续扩展见 [多供应商认证与部署方式设计约束](auth-deployment-architecture.md)。当前配置作用于整个部署，尚未实现多租户隔离或订阅权益，不能仅靠切换配置获得这些能力。

安全检查状态（2026-11-28）：后续审查确认的响应展示存储型 XSS、修改密码与管理员重置的并发覆盖、修改密码校验缺少限流、匿名 CSRF 事务创建缺少限流，共 4 项问题尚未修复。下文测试通过记录不代表当前版本已通过安全验收。

## 已实现的行为

- `AUTH_MODE` 默认 `local`。本地模式不读取 SSO 配置文件或访问外部身份服务。
- 登录后使用 HttpOnly、SameSite=Lax Cookie。会话 ID 只以哈希存库，支持空闲/绝对过期、注销和用户禁用校验；不接受旧 mock token 或 `X-Username` 身份。
- 写请求使用与浏览器/会话绑定的 CSRF token 和同源校验。Axios、SSE 与前端路由均已切换；登录后不自动重放原写请求。
- 项目权限按实际资源归属校验；项目角色 `admin` 不代表平台管理员。平台管理权限使用独立 `users.is_platform_admin` 字段。
- 认证配置版本持久化到 `auth_policy`：切换模式必须增加 epoch，拒绝版本回退并撤销旧会话；旧配置实例不再接受请求。
- 用户身份表支持稳定外部身份映射，SSO 新用户不自动获得项目和平台权限。SSO 配置缺失、适配器未注册时启动失败。
- 生产不开放账号/角色初始化 HTTP 接口；旧初始化脚本不再为生产创建默认测试账号。

## 现有部署升级

先备份数据库并停止旧 Web 实例承接请求。在已配置数据库环境的项目目录执行：

```sh
venv/bin/python -m app.manage_auth migrate
venv/bin/python -m app.manage_auth grant-admin <已核验的管理员用户名>
```

`migrate` 可重复执行，保留用户 ID、密码哈希及业务关系，增加认证表并允许 SSO 用户无密码。不根据用户名或旧项目角色自动提升平台权限。MySQL/MariaDB 为生产迁移目标；SQLite 迁移用于本地和测试。

Docker 部署可在更新镜像后使用一次性容器迁移：

```sh
docker compose run --rm --no-deps flask-app python -m app.manage_auth migrate
docker compose run --rm --no-deps flask-app python -m app.manage_auth grant-admin <已核验的管理员用户名>
```

迁移前先确保 MySQL 已运行。管理命令不启动 Web、调度器、测评 worker 或外部 SSO 服务。迁移不会初始化所有业务表及角色；新部署仍需按原有初始化流程创建业务表/权限，再创建管理员账号。

```sh
venv/bin/python -m app.manage_auth create-local <用户名> --platform-admin
```

密码通过隐藏的终端输入，两次确认，不写入参数或日志，长度为 8～1024 字符。已有合法密码哈希保留，短于新密码策略的历史密码仍可登录，修改密码时执行新策略。

## 配置

| 环境变量 | 默认值 | 说明 |
| --- | --- | --- |
| `AUTH_MODE` | `local` | `local` 或 `sso`，仅配置后端 |
| `AUTH_SESSION_EPOCH` | `1` | 正整数；每次模式变化或整体撤销会话时递增，不能回退 |
| `AUTH_PUBLIC_BASE_URL` | 空 | 生产必须为实际 HTTPS origin，不带路径或尾随业务地址；本地同源代理可留空 |
| `AUTH_COOKIE_SECURE` | 开发 false、生产 true | 生产和 SSO 模式不得关闭；不设置时按环境选择 |
| `AUTH_SESSION_TTL_SECONDS` | `28800` | 绝对有效期，秒 |
| `AUTH_SESSION_IDLE_TIMEOUT_SECONDS` | `3600` | 空闲有效期，秒，不超过绝对有效期 |
| `AUTH_LOGIN_MAX_ATTEMPTS` | `10` | 每个用户名在窗口内的最多尝试次数；来源 IP 使用五倍上限 |
| `AUTH_LOGIN_WINDOW_SECONDS` | `300` | 数据库共享的限流窗口，秒 |
| `AUTH_TRUSTED_PROXY_HOPS` | `0` | 仅当后端受网络限制、只能从单层可信代理访问时设 `1`，恢复真实客户端 IP；不信任转发 Host/Proto |
| `AUTH_SSO_AUTO_PROVISION` | `true` | 未来通过适配器验证后，是否允许无映射员工建档 |
| `SSO_CONFIG_FILE` | 空 | 未来受控只读 JSON 配置路径；本地模式忽略 |

生产最小配置示例：

```dotenv
FLASK_ENV=production
AUTH_MODE=local
AUTH_SESSION_EPOCH=1
AUTH_PUBLIC_BASE_URL=https://atp.example.com
AUTH_COOKIE_SECURE=true
```

将示例域名替换为真实域名。Compose 已通过 `env_file` 注入配置，前端启动时读取 `/api/auth/config`，切换配置无需重新构建前端。

HTTPS 证书仍由实际入口提供，仓库 Nginx 不自签证书。Compose 后端端口改为仅绑定 `127.0.0.1`，用户通过 Nginx 访问；Compose 显式设置信任一层代理，Nginx 覆盖转发 IP 头，避免用户共享同一个登录限流桶。直连开发默认不信任转发头。开发 Vite 和 Nginx 保留原始 Host，避免 Cookie 写请求的 Origin 校验失败。若还有外部反向代理，须按实际网络边界重新配置可信链路，保留浏览器 Origin，并设置固定公开地址。

应用访问日志不记录认证响应、请求体和查询参数，Nginx 对认证与 Webhook 路径做脱敏；Gunicorn 和开发入口的服务器访问日志不再重复输出原始 URL。上游负载均衡/网关日志仍需由部署侧采用同等策略。

## 日常账号管理

```sh
venv/bin/python -m app.manage_auth reset-password <用户名>
venv/bin/python -m app.manage_auth disable <用户名>
venv/bin/python -m app.manage_auth enable <用户名>
venv/bin/python -m app.manage_auth grant-admin <用户名>
venv/bin/python -m app.manage_auth revoke-admin <用户名>
venv/bin/python -m app.manage_auth cleanup
```

账号管理变更撤销该用户的旧会话；禁用还会在后续每次请求校验。修改权限不取消已经入队的任务。`cleanup` 清理过期/撤销会话、过期登录事务和限流记录，部署侧可纳入已有维护任务；本次没有新建自动化。

未来绑定已核验的 SSO 身份：

```sh
# 默认只预检查；subject 是官方稳定身份标识，不是昵称或自填邮箱
venv/bin/python -m app.manage_auth bind-sso <用户名> --namespace <身份域> --subject <稳定标识>
venv/bin/python -m app.manage_auth bind-sso <用户名> --namespace <身份域> --subject <稳定标识> --apply
```

已属于另一个用户的身份不能覆盖。绑定保留原 User.id 和项目关系；命令参数不得填写 access token、应用密钥等凭据。

## 租户 SSO 后续接入

当前已实现配置校验、模式化页面、重定向入口、一次性回调事务、浏览器绑定、nonce 传递、身份映射及统一会话。配置文件只能选择在代码中显式注册的适配器，不允许通过配置导入任意 Python 路径。

未申请资源前保持 `AUTH_MODE=local`。未来仍需完成：

1. 取得正式接入文档，确认内网/外网环境、协议、稳定身份字段及允许员工范围。
2. 实现 `app/services/auth/providers.py` 定义的 `SSOProvider`，在应用启动前通过 `register_sso_adapter` 注册；不得信任回调中的用户名或只解码 JWT。
3. 实现协议要求的后端验真、应用绑定、时效和员工范围检查。当前宿主只支持顶层 GET、显式 state 的重定向回调；如需 POST 回调、SDK/JWT exchange、PKCE 秘密存储，需按获批协议扩展后再启用。现有 `/sso/exchange` 明确拒绝调用。
4. 适配器配置以只读文件挂载；不提交凭据。当前 LoginRedirect.context 只能保存非秘密 JSON，nonce 由宿主传入 complete_login。
5. 核验上游注销及撤权时效，完成真实测试环境联调、域名/回调注册和账号映射。
6. 更新为 SSO 模式、递增 epoch，以统一配置完整切流。认证上游不可用不会自动开放本地密码入口。

接口契约：`GET /api/auth/config` 返回公开模式；`GET /api/auth/csrf` 返回 `data.csrf_token`；密码登录返回 `data.user` 并设置 Cookie；`GET /api/auth/current` 返回可信用户；关闭的入口返回 403，失效会话返回 401，上游故障返回 503。

ATP 登出目前只撤销本应用会话，不表示退出身份供应商的全局登录。真实 SSO 不可用及未联调状态不能据测试替身的通过结果宣称接通。

## 回退与验证

回切 `local` 时再次递增 epoch，完整停止旧实例或切流，不允许混合模式滚动承接请求。保留身份绑定和数据；SSO 专属账号没有本地密码，必须通过受控管理命令设置后才能使用密码登录。不得回退到接受 mock token 的旧代码。

先按完整平台安装入口 `pip install -r requirements.txt` 准备运行环境，再额外安装测试依赖。`requirements-engine-host.txt` 只是平台运行依赖子集，不包含 pytest。

```sh
venv/bin/python -m pip install -r requirements-engine-test.txt
venv/bin/python -m pytest app/tests/test_auth_session.py app/tests/test_auth_sso.py app/tests/test_auth_permissions.py -q
cd client
npx vitest run
npm run build
```

认证测试使用临时 SQLite、真实随机 Cookie 和测试 SSO 适配器，覆盖模式、CSRF、撤销、限流、身份映射、回调重放及跨项目权限。现有测评、看板、Swagger 导入与 API 引擎测试已迁移到真实会话。生产 MySQL 迁移及真实 SSO 仍需部署环境验证；本次没有操作用户现有数据库或申请资源。

2026-11-28 验证记录：

- 新增认证、SSO 接口与权限测试 89 项通过，包含旧密码在途登录遇到重置、可信代理限流及数据库迁移保留数据。
- 前端 13 个测试文件、101 项测试通过，生产构建通过；有既有包体积提示。
- 在独立临时数据库和独立无头 Chrome 中验证默认密码入口、登录、刷新保持、退出及退出后路由拦截；没有使用用户浏览器资料或执行 AI/测试任务。没有页面脚本异常。
- 测评、看板、Swagger 导入及 API 引擎平台的 5 份定向回归共 80 项通过。
- 扩大运行 `app/tests` 时，两个环境管理测试文件因缺少 `hypothesis` 无法收集；排除这两个文件后，219 项通过、3 项调度器测试失败。
- 调度器的 3 项失败已在原始基线的隔离副本复现（3 failed / 5 passed）：实现使用带 revision 的任务 ID，测试仍查旧 ID。本次未改调度器或放宽这些断言。
- 额外 API 引擎全目录检查在 51 项通过后主动中止，未完成全量，不能视为全目录通过。定向平台回归已完成。
