# 统一文件服务

更新：2026-11-29。

文件服务为 Skill 来源包、Excel 比对输入及普通附件提供统一上传入口和私有存储。业务接口通过 `fileId` 引用文件，不接收宿主文件路径。文件上传成功只表示保存了原始文件；Skill 内容检查和版本登记、Excel 解析及数据库比对仍由各业务完成。

## 范围

- API 入口为 `/api/files`，覆盖上传、列表、元数据、鉴权下载、移入回收站和恢复。
- 支持个人文件和项目文件，用途为 `skill_package`、`excel_compare`、`attachment`。
- 文件内容存储在本地私有目录，元数据和业务引用存入数据库。
- 前端文件中心为 `/files`。Skill 与 Excel 使用同一上传 API，再向各自业务接口提交 `fileId`。
- 首版不包含 S3/TOS、公开分享链接、病毒扫描、在线文档预览或分片续传。

本说明根据仓库实现编写。验证范围和命令见文末；不代表已执行生产迁移、容器部署或生产容量验证。

## API 与权限

所有文件 API 使用平台已有会话认证。浏览器修改请求携带 `X-CSRF-Token`，并通过同源 `Origin`/`Referer` 校验；不能通过自定义用户名请求头取得他人身份。下载同样需要有效会话，不提供无需鉴权的静态文件地址。

### 接口约定

| 方法与路径 | 输入 | 结果 |
| --- | --- | --- |
| `GET /api/files/policy` | 可选查询参数 `project_id` | 上传策略、各用途的扩展名、限额及 `read`/`upload` 权限 |
| `POST /api/files` | multipart：单个 `file`、`purpose`、可选 `projectId` | `201` 和文件元数据 |
| `GET /api/files` | 可选 `project_id`、`purpose`、`status`、`page`、`page_size` | 当前范围内的可见文件列表 |
| `GET /api/files/<id>` | 文件 ID | 元数据；可读取仍保留的回收站记录 |
| `GET /api/files/<id>/download` | 文件 ID | 校验内容后作为附件下载 |
| `DELETE /api/files/<id>` | 文件 ID | 移入回收站，不立即销毁内容 |
| `POST /api/files/<id>/restore` | 文件 ID | 恢复仍在保留期内的文件 |

查询不传 `project_id` 表示个人范围，传入正整数表示对应项目；它不是“查询所有项目”。上传的表单字段使用 `projectId`；若同时传查询参数 `project_id`，两者必须一致。不能通过传入另一项目 ID 改变已有文件归属。

策略顶层 `permissions` 表示通用附件权限，`purposes.<用途>.permissions` 表示该用途的独立权限。仅拥有 Skill 权限的角色也可以取得策略，不因此获得附件读取权限；个人范围的 `skill_package` 权限为 false。

列表 `status` 为 `ready`（默认）或 `trashed`，`page` 默认 1，`page_size` 默认 30、最大 100。普通响应为 `{"code":0,"data":...}`；列表额外返回 `total`、`page`、`pageSize`。时间为 UTC ISO 字符串。

元数据包含 `id`、`name`、`size`（字节）、`sha256`、`contentType`、`purpose`、`projectId`、`createdAt`、`expiresAt`、`status`、`downloadUrl`、`referenceCount`。`id` 是不透明的 32 位十六进制标识；响应不暴露存储路径。`downloadUrl` 指向需要登录的下载 API，不能作为公开分享链接使用。

下载使用 `Content-Disposition: attachment`、`X-Content-Type-Options: nosniff` 和 `Cache-Control: no-store`。服务端读取私有对象时检查普通文件类型、大小和 SHA-256，在临时副本完成校验后交给调用者，不直接将实时存储路径交给业务解析器。

### 权限

| 范围与用途 | 读取 | 上传 | 删除、恢复 |
| --- | --- | --- | --- |
| 个人 `attachment` / `excel_compare` | 仅上传者 | 已登录的活跃用户 | 仅上传者 |
| 项目 `attachment` / `excel_compare` | `project:read` | `project:update` | 仍有读取权的上传者，或具备读取权及 `project:manage_member` 的成员 |
| 项目 `skill_package` | `skill_evaluation:read` | `skill_evaluation:write` | 仍有读取权的上传者，或具备读取权及 `skill_evaluation:admin` 的成员 |

Skill 包必须属于项目。平台管理员沿用已有项目权限规则，但不会因此读取其他用户的个人文件。权限每次请求重新检查；成员撤权后，已知文件 ID 或下载地址不继续授予访问。项目文件列表也会隐藏当前用户无权读取的 Skill 包。

文件 ID 不存在或当前用户无权读取时返回 `404 / NOT_FOUND`。已有读取权限但目标业务的范围或用途不匹配时，分别返回 `409 / FILE_SCOPE_MISMATCH`、`409 / FILE_PURPOSE_MISMATCH`。上传者身份不能绕过已撤销的项目读取权限。

### 上传检查

实际策略以 `/api/files/policy` 为准；当前默认如下：

| 用途 | 格式 | 最大文件大小 |
| --- | --- | --- |
| `skill_package` | `zip` | `FILE_MAX_UPLOAD_BYTES`、`SKILL_EVALUATION_MAX_UPLOAD_BYTES`、50 MiB 三者的最小值 |
| `excel_compare` | `xlsx`、`xls` | `FILE_MAX_UPLOAD_BYTES`，默认 50 MiB |
| `attachment` | `txt/log/md/csv/json/yaml/yml/pdf/png/jpg/jpeg/gif/webp/zip/xlsx/xls/doc/docx/ppt/pptx` | `FILE_MAX_UPLOAD_BYTES`，默认 50 MiB |

拒绝空文件、路径分隔符、控制字符和超过 255 个 UTF-8 字节的文件名。存储名由服务端生成。上传同时限制 HTTP 请求体和实际读取字节数，不只依赖浏览器报告的大小；共享入口限制 multipart 字段数量和字段内存。

ZIP 与基于 ZIP 的 Office 文件限制成员数为 10,000、声明的展开总量不超过 `min(200 MiB, 当前用途上限 × 20)`，拒绝加密、不支持的压缩方式及异常压缩比，并检查 ZIP 完整性及 Office 必要条目。XLS 检查 OLE 头及工作簿目录链；图片、PDF 等检查对应文件头。这些属于格式检查，不是病毒扫描，也不保证任意业务解析器的内存或执行时间有界。Skill 登记继续执行更严格的包路径和成员类型检查：解压后单个文件最多 50 MiB、累计展开总量最多 64 MiB、冻结包最多 1000 个文件。组合交付包的外层和内层共用展开大小及条目数量预算，内层 ZIP 本身也计入展开预算；冻结和运行前再次检查最终包的大小及文件数。超限错误会说明单文件或总大小原因，并给出实际大小及上限。

常见错误还包括 `413 / FILE_TOO_LARGE`、`400 / FILE_EXTENSION_NOT_ALLOWED`、`400 / FILE_TYPE_INVALID`、`400 / FILE_ARCHIVE_LIMIT`、`409 / FILE_INTEGRITY_FAILED`。身份/CSRF 错误沿用平台认证响应中的 `error_code`；文件服务错误使用 `reasonCode`。入口代理产生的 413 不保证使用应用 JSON 格式。

## 生命周期与引用

- `attachment` 默认长期保留，没有未绑定自动过期时间；文件中心上传使用这一用途。
- `skill_package` 和 `excel_compare` 上传时设置临时保留期，默认 24 小时。到期后不能继续下载或用于业务，且从可用列表中隐藏。
- Skill 版本登记通过 `FileReference` 绑定原始 ZIP，清除其 `expiresAt`。绑定与业务记录共享数据库事务；引用唯一键避免同一业务重复绑定。
- Excel 比对没有持久化业务记录需要保留原文件，因此比对成功后不创建永久引用，不延长原上传的保留期。
- 有业务引用的文件不可移入回收站，返回 `409 / FILE_REFERENCED`，清理任务同样跳过它们。当前没有面向客户端的引用创建/解除 API。
- 软删除将状态改为 `trashed`，下载返回 `410 / FILE_TRASHED`。默认在回收站保留 7 天；恢复不会延长临时文件原有期限。超过临时期限或回收站期限的恢复请求返回 `410 / FILE_EXPIRED`。
- 物理清理由维护命令执行。已到期但尚未清理的文件不可用；到期不意味着已立即释放磁盘。完成物理清理的记录保留 `purged_at`，API 返回 404。

服务端的绑定、删除、恢复和实际清理使用同一文件行锁；不能靠客户端显示的引用数判断最终是否允许删除。未绑定 Skill/Excel 上传可以在保留期内重试，无需每次业务失败都重新上传。

## 业务接入

### Skill ZIP

1. `POST /api/files`，上传用途为 `skill_package`，并带目标项目的 `projectId`。
2. 成功后，向 `POST /api/skill-evaluation/skills/<skill_id>/versions` 提交 JSON：`{"fileId":"<上传返回的 id>"}`，保留当前项目上下文。
3. 后端再次校验文件用途与项目，验证存储内容，然后进行 Skill 包解压、交付结构识别、`SKILL.md` 校验和内容冻结；登记成功后绑定版本引用。

支持普通 Skill 包和组合交付包：

- 普通 Skill 包的根目录包含 `SKILL.md`，也允许 ZIP 外层只有一个包装目录。
- 组合交付包的根目录没有 `SKILL.md`，但包含唯一一个顶层 Skill ZIP，以及同级的 CLI 安装包等附件。平台展开这个 Skill ZIP，将其中的 Skill 内容与同级附件合并；内层 Skill ZIP 也允许一个包装目录。

只自动展开这一层 Skill ZIP，不继续递归寻找更深的 ZIP。包含多个顶层 ZIP、合并路径重复或大小写及等价字符冲突时返回 `PACKAGE_INVALID`，不会猜测来源或覆盖文件。外层和内层累计最多 1000 个文件、2000 个文件及目录条目，内层 ZIP 本身计入文件数；两层继续使用相同的路径、链接、压缩比及累计展开大小限制。

同级附件按原文件名保留在冻结包中，参与文件清单及内容摘要，并随整个 Skill 包挂载到运行容器。内层 Skill ZIP 的内容参与摘要，ZIP 容器本身不再作为冻结包成员；原始上传包仍由文件服务保留。因此相同的 Skill 内容和附件会得到与手工整理后上传相同的摘要，附件变化会形成新版本。导入阶段只校验和保存文件，不安装或执行 `.tgz` 等附件；安装步骤由运行环境或 Skill 执行流程负责。

旧版直接 multipart 上传到版本接口的调用仍走同一文件服务。Git 导入继续使用 HTTPS 仓库、精确 commit 与可选子目录，不需要预上传文件。文件上传成功并不等于 Skill 包有效，也不等于来源已完成独立审核。

Skill 的冻结包、执行证据分别使用 `SKILL_EVALUATION_STORAGE_DIR`、`SKILL_EVALUATION_RESULTS_DIR`；它们独立于原始上传的 `FILE_STORAGE_DIR`。仅备份原始 ZIP 不能替代完整 Skill 数据备份。

### Excel 比对

1. 以个人范围、`purpose=excel_compare` 上传 `.xlsx` 或 `.xls`。
2. 向 `POST /api/toolbox/compare-excel-db` 提交 JSON：

```json
{
  "fileId": "<上传返回的 id>",
  "sql": "SELECT id, name FROM example_table",
  "mappings": [
    {"excel_column": "编号", "db_column": "id", "is_key": true},
    {"excel_column": "名称", "db_column": "name", "compare": true}
  ],
  "sheet_name": "Sheet1"
}
```

`sheet_name` 可省略。接口要求 1–200 项字段映射；`is_key`、`compare` 使用 JSON 布尔值。旧 multipart 调用仍可用，后台经统一服务上传后再比较。返回保留旧 `success`/`report` 键，并在 `data` 中提供 `report` 和 `fileId`。

`.xlsx` 读取依赖 `openpyxl`，`.xls` 读取依赖 `xlrd`，均列在 `requirements.txt`。缺少读取组件返回 `503 / EXCEL_READER_UNAVAILABLE`。Excel 比对仍使用原有平台数据库连接和 SQL 执行逻辑；文件权限隔离不等同于数据源权限、只读 SQL 或查询资源隔离。

前端在业务重试时复用已经上传的 `fileId`。更换文件或切换项目会清除当前选择并取消未完成请求；浏览器取消不保证服务端尚未保存文件，未绑定对象由文件服务生命周期处理。

## 存储与部署

上传路由需要 Flask 3.1 及以上版本，以使用每请求的 `max_content_length` 和表单限制。升级时按 `requirements.txt` 重新安装依赖，不能只替换代码而继续使用 Flask 3.0。

| 配置 | 默认值 | 用途 |
| --- | --- | --- |
| `FILE_STORAGE_DIR` | 项目根目录下 `file-storage/` | 原始文件私有存储目录 |
| `FILE_MAX_UPLOAD_BYTES` | `52428800`（50 MiB） | 通用文件大小上限；用途规则可能更严格 |
| `FILE_TEMP_TTL_HOURS` | `24` | 临时未绑定上传的保留期 |
| `FILE_TRASH_RETENTION_DAYS` | `7` | 回收站保留期 |
| `SKILL_EVALUATION_MAX_UPLOAD_BYTES` | `52428800`（50 MiB） | Skill 来源 ZIP 大小上限 |

应用应具有私有目录的读写权限。不要把该目录挂在前端静态路径下，也不要用 Nginx `alias` 直接暴露文件。

仓库 `docker-compose.yml` 将宿主 `/opt/vplatform/auto_test_platform/file-storage` 挂载到后端 `/app/file-storage`，并设置 `FILE_STORAGE_DIR=/app/file-storage`。后端容器使用 UID 1000 的 `appuser`；部署时应预先创建宿主目录并赋予对应用户所需权限。容器重建应复用同一持久卷；多个 API 实例必须共享该存储与数据库。

仓库 Nginx 设置 `client_max_body_size 51m`，为默认 50 MiB 文件留出 multipart 开销。调整文件上限时，应同步检查入口代理及应用限制。客户端上传整体超时为 120 秒；Nginx API 代理读写超时为 60 秒，该配置限制两次读写之间的等待时间，不是完整上传总时长。

备份至少覆盖文件元数据、引用表及 `FILE_STORAGE_DIR` 中的文件，恢复时保持二者一致。Skill 冻结包和证据目录按 Skill 部署文档另行持久化和备份。

## 迁移与清理

### 数据库迁移

在正确的部署环境配置下，先检查新增表计划，再执行：

```bash
venv/bin/python -m app.migrations.file_service_migration --dry-run
venv/bin/python -m app.migrations.file_service_migration
```

迁移只创建缺失的 `file_assets`、`file_references` 两张表，复用原有用户、项目及角色权限，不修改授权，不搬迁旧文件。可重复执行。应用工厂仍有原来的 `db.create_all()`，首次启动也可能创建缺失表；部署验收应明确检查实际数据库结构。

迁移命令读取部署环境和项目 `.env`；没有指定 `--dry-run` 时会建表。不要在只想检查帮助或代码时直接执行无参数迁移。已有 Skill 冻结包和业务记录仍由原模块管理，本次不会为旧文件自动回填文件服务记录或引用。

### 保留期清理

```bash
# 两种预览方式等价，不删除文件。
venv/bin/python -m app.services.file_maintenance
venv/bin/python -m app.services.file_maintenance --dry-run --limit 100

# 核对预览后，显式执行一批清理。
venv/bin/python -m app.services.file_maintenance --apply --limit 100
```

`--limit` 默认 100，范围 1–1000。命令只检查数据库中已登记的候选文件：过期的临时文件，或超过回收站期限的文件；实际删除前重新锁定文件并检查引用与状态。有效附件、未过期对象和有引用对象不会被清理。

输出包含 `dryRun`、`scanned`、`eligible`、`purged`、`skipped` 和 `errors`。逐文件失败写入 `errors`，命令在 `errors` 非空时退出 1，便于部署调度发现失败。已因前一次尝试删除内容、但数据库提交未完成的对象可以重试；不会沿符号链接删除外部文件。

仓库没有自动注册周期清理任务。部署方需在同一数据库及存储配置下调度该命令，并监控退出状态、磁盘空间和错误结果。该命令不扫描没有数据库记录的孤立文件；进程在保存文件与提交元数据之间异常退出可能留下此类对象，需受控对账处理，不能直接删除整个目录。

## 验证

本次集成在本地开发 MySQL 中新增了 `file_assets`、`file_references` 两张表，没有修改旧数据或角色权限；本地读取依赖已安装 `xlrd 2.0.2`。Chrome 中实际打开 `/files`，验证个人空间、50 MiB 上传策略、回收站切换入口和空列表正常显示。没有向用户的本地开发数据库上传测试文件；文件上传、引用和清理行为使用下述隔离环境验证。

独立审查在临时 SQLite 和临时目录中使用真实平台会话及 CSRF 中间件，检查通过：匿名与缺少 CSRF 请求拒绝、个人文件所有者隔离（包括平台管理员）、项目撤权后下载失效、下载响应头、软删恢复、业务引用防删、内容摘要篡改拒绝、路径文件名与伪造 PNG 拒绝，以及清理预览不删除、显式执行删除到期对象。

审查修复后又独立复核 5 项定向回归，均通过：仅有 Skill 权限时的策略访问、降低 Skill 大小配置及真实 Excel 格式、提交后日志异常不删除已保存文件、下载临时副本的关闭清理及符号链接拒绝、清理命令默认预览与失败退出码。

后端文件服务及业务接入回归使用临时 SQLite、实际 ZIP/Excel 和真实文件服务：

```bash
venv/bin/python -m pytest -q app/tests/test_file_service.py app/tests/test_file_integrations.py app/tests/test_skill_evaluation_api.py app/tests/test_auth_permissions.py
```

前端文件 API、文件中心和 Excel 接入检查及构建：

```bash
cd client
npm run test:files
npm run test:skill-evaluation
npm run build
```

2026-11-29 最终组合回归：文件服务、业务接入、Skill API/权限/worker、通用登录与权限共 **139 passed**；文件前端 **18 passed**、Skill/导航相关 **51 passed**；前端生产构建和 `git diff --check` 通过。后端仍有既有 SQLAlchemy Query.get 弃用及 AIChatRequest schema 重名警告。本次检查不包含真实 MySQL 的并发锁行为、生产迁移、Nginx/容器部署、真实大文件吞吐、磁盘耗尽、病毒扫描或多副本容量验证。
