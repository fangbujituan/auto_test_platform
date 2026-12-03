export const apiScriptTemplates = [
  { id: 'wait', title: '等待时间', description: '延迟一段时间后发送请求', icon: 'Clock',
    code: '# 等待 500 毫秒\nctx.wait(500)\n',
    hint: '等待计入脚本总超时（默认 3 秒）；较长等待可使用自动化中的等待步骤。' },
  { id: 'database', title: '连接数据库', description: '查询数据并保存为运行变量', icon: 'Coin',
    code: '# 使用项目已配置的数据库连接\n# 按需修改 SQL，通过 :参数名 绑定参数\nresult = ctx.db.query("connection_id", "SELECT :value AS value", {"value": 1})\nctx.variables.set("query_result", result["rows"])\n',
    hint: '仅支持 SELECT 查询，最多返回 500 行。连接信息由项目配置提供，查询计入脚本总超时。' },
  { id: 'variables', title: '设置变量', description: '读取并设置本次运行的变量', icon: 'SetUp',
    code: '# 请求中可通过 {{user_id}} 引用\nuser_id = ctx.variables.get("user_id", "demo-user")\nctx.variables.set("user_id", user_id)\n' },
  { id: 'headers', title: '设置请求头', description: '添加认证信息或自定义请求头', icon: 'Key',
    code: '# 从运行变量读取 token\ntoken = ctx.variables.get("token", "")\nctx.request.headers["Authorization"] = "Bearer " + str(token)\n' },
  { id: 'params', title: '设置请求参数', description: '在发送前调整查询参数', icon: 'EditPen',
    code: 'ctx.request.params["page"] = 1\nctx.request.params["page_size"] = 20\n' },
  { id: 'dynamic', title: '时间戳与 UUID', description: '生成时间戳和唯一请求标识', icon: 'Refresh',
    code: 'ctx.variables.set("timestamp", ctx.utils.timestamp())\nctx.request.headers["X-Request-ID"] = ctx.utils.uuid()\n' },
  { id: 'signature', title: '生成签名', description: '使用 HMAC-SHA256 签名请求体', icon: 'Lock',
    code: '# 请在运行变量中配置 signing_key\nkey = ctx.variables.get("signing_key", "")\npayload = ctx.utils.json_dumps(ctx.request.body)\nctx.request.headers["X-Signature"] = ctx.utils.hmac_sha256(key, payload)\n',
    hint: '签名内容应与服务端约定一致；使用变量占位符的请求体需先准备好实际签名内容。' },
  { id: 'log', title: '调试日志', description: '在执行结果中查看准备进度', icon: 'Document',
    code: 'ctx.log("前置准备完成")\nctx.log("当前时间戳", ctx.utils.timestamp())\n' },
]

export function scriptTemplateCode(template, { waitMs = 500, connectionId = '' } = {}) {
  if (template.id === 'wait') return `# 等待 ${waitMs} 毫秒\nctx.wait(${waitMs})\n`
  if (template.id === 'database') return template.code.replace('"connection_id"', JSON.stringify(String(connectionId || 'connection_id')))
  return template.code
}
