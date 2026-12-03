<template>
  <el-dialog :model-value="visible" :title="`${step ? '编辑' : '添加'}${title}`" width="min(860px, calc(100vw - 32px))" class="automation-step-editor" append-to-body destroy-on-close :close-on-click-modal="false" :close-on-press-escape="!saving" :show-close="!saving" @update:model-value="close">
    <div class="step-editor-content" :inert="saving || undefined">
      <el-alert v-if="error" :title="error" type="error" show-icon :closable="false" class="editor-error" />
      <el-form label-position="top" :disabled="saving" @submit.prevent="save">
        <el-form-item label="步骤名称" required><el-input v-model="draft.name" placeholder="请输入步骤名称" maxlength="200" aria-label="步骤名称" /></el-form-item>

        <template v-if="kind === 'curl'">
          <el-form-item label="cURL 命令"><el-input v-model="curlText" type="textarea" :rows="5" class="code-input" placeholder="curl 'https://example.com/api' -H 'Accept: application/json'" aria-label="cURL 命令" spellcheck="false" @input="curlParsed = false" /></el-form-item>
          <div class="curl-actions"><span>解析后可编辑请求，保存为 HTTP 步骤。</span><el-button :disabled="!curlText.trim()" @click="parseCurlRequest">{{ curlParsed ? '重新解析' : '解析 cURL' }}</el-button></div>
        </template>

        <template v-if="draft.step_type === 'http' && (kind !== 'curl' || curlParsed)">
          <div v-if="kind === 'curl'" class="preview-heading">请求预览</div>
          <el-form-item label="请求地址" required>
            <div class="request-line"><el-select v-model="request.method" aria-label="HTTP 方法" class="method-select"><el-option v-for="method in HTTP_METHODS" :key="method" :label="method" :value="method" /></el-select><el-input v-model="request.url" aria-label="请求地址" placeholder="https://example.com/api 或 {{base_url}}/path" spellcheck="false" /></div>
          </el-form-item>
          <el-tabs v-model="requestTab" class="request-tabs">
            <el-tab-pane label="Params" name="params"><p class="field-hint">查询参数以 JSON 对象填写，支持变量占位符。</p><el-input v-model="texts.params" type="textarea" :rows="7" class="code-input" aria-label="查询参数 JSON" spellcheck="false" /></el-tab-pane>
            <el-tab-pane label="Headers" name="headers"><p class="field-hint" v-pre>请求头以 JSON 对象填写，如 { "Authorization": "Bearer {{token}}" }。</p><el-input v-model="texts.headers" type="textarea" :rows="7" class="code-input" aria-label="请求头 JSON" spellcheck="false" /></el-tab-pane>
            <el-tab-pane label="Body" name="body">
              <div class="body-options"><el-checkbox v-model="request.body_provided">发送请求体</el-checkbox><el-radio-group v-model="request.body_type" :disabled="!request.body_provided" aria-label="请求体格式"><el-radio-button value="json">JSON</el-radio-button><el-radio-button value="form">Form</el-radio-button><el-radio-button value="raw">Raw</el-radio-button></el-radio-group></div>
              <el-input v-if="request.body_provided" v-model="texts.body" type="textarea" :rows="8" class="code-input" :placeholder="request.body_type === 'raw' ? '输入原始请求体' : '{&quot;id&quot;: {{user_id}}}'" aria-label="请求体" spellcheck="false" />
              <p class="field-hint">{{ request.body_provided ? request.body_type === 'raw' ? '按原始文本发送。' : request.body_type === 'form' ? '填写 JSON 键值对象，以表单形式发送。' : '填写 JSON 模板，支持对象、数组、字符串、数字及 null。' : '当前请求不发送请求体。' }}</p>
              <p v-if="request.body_provided && request.body_type !== 'raw'" class="field-hint">{{ JSON_VARIABLE_HINT }}</p>
            </el-tab-pane>
            <el-tab-pane :label="`断言 (${request.assertions.length})`" name="assertions" lazy><api-assertions-editor :key="draftKey" v-model="request.assertions" @validity="assertionsValid = $event" /></el-tab-pane>
            <el-tab-pane label="变量提取" name="extracts"><p class="field-hint">从响应提取变量，供后续步骤使用。JSON 数组示例：</p><code class="example-code">[{ "name": "token", "type": "json_path", "expression": "$.data.token" }]</code><el-input v-model="texts.extracts" type="textarea" :rows="6" class="code-input" aria-label="变量提取 JSON" spellcheck="false" /></el-tab-pane>
            <el-tab-pane label="前置脚本" name="pre" lazy><api-script-editor :key="draftKey" v-model="request.pre_script" phase="pre" :database-connections="databaseConnections" /></el-tab-pane>
            <el-tab-pane label="后置脚本" name="post" lazy><api-script-editor :key="draftKey" v-model="request.post_script" phase="post" /></el-tab-pane>
          </el-tabs>
          <el-form-item label="请求超时（秒）" class="timeout-field"><el-input-number v-model="request.timeout" :min="0.001" :step="1" controls-position="right" aria-label="请求超时秒数" /></el-form-item>
        </template>

        <template v-else-if="['api', 'case'].includes(draft.step_type)"><p class="field-hint">此步骤复用已有{{ draft.step_type === 'api' ? '接口' : '单接口用例' }}，请求与校验配置跟随关联资源。</p></template>
        <template v-else-if="draft.step_type === 'scenario'"><el-form-item label="引用场景 ID" required><el-input-number v-model="draft.config.task_id" :min="1" :precision="0" controls-position="right" aria-label="引用场景 ID" /></el-form-item><p class="field-hint">运行时执行此场景已保存的步骤。引用场景必须位于同一项目，且不能形成循环引用。</p></template>
        <template v-else-if="draft.step_type === 'group'"><p class="field-hint">创建分组后，在分组内添加子步骤，运行时按顺序执行。</p></template>
        <template v-else-if="draft.step_type === 'if'">
          <div class="condition-grid">
            <el-form-item label="条件左值"><div class="value-field"><el-select v-model="leftMode" aria-label="条件左值类型"><el-option label="文本 / 变量" value="string" /><el-option label="JSON 值" value="json" /></el-select><el-input v-model="texts.left" placeholder="{{status}}" aria-label="条件左值" /></div></el-form-item>
            <el-form-item label="运算符"><el-select v-model="draft.config.operator" aria-label="条件运算符"><el-option v-for="(label, op) in CONDITION_OPERATORS" :key="op" :label="label" :value="op" /></el-select></el-form-item>
            <el-form-item v-if="!['exists', 'truthy'].includes(draft.config.operator)" label="条件右值"><div class="value-field"><el-select v-model="rightMode" aria-label="条件右值类型"><el-option label="文本 / 变量" value="string" /><el-option label="JSON 值" value="json" /></el-select><el-input v-model="texts.right" placeholder="填写比较值" aria-label="条件右值" /></div></el-form-item>
          </div>
          <p class="field-hint">数字、布尔值、数组等请选择 JSON 值；变量写为 <code v-pre>{{变量名}}</code>。条件满足执行 IF 分支，否则执行 ELSE 分支。</p>
        </template>
        <template v-else-if="draft.step_type === 'for'">
          <el-form-item label="循环次数" required><el-input v-model="texts.count" placeholder="0 至 1000，或 {{count}}" aria-label="循环次数" /></el-form-item>
          <el-form-item label="索引变量" required><el-input v-model="draft.config.index_variable" placeholder="index" aria-label="循环索引变量" /></el-form-item>
          <p class="field-hint">填写非负整数或完整变量引用；0 次会跳过子步骤，索引变量从 0 开始。</p>
        </template>
        <template v-else-if="draft.step_type === 'foreach'">
          <el-form-item label="遍历数据" required><el-input v-model="texts.items" type="textarea" :rows="4" class="code-input" placeholder='["item1", "item2"] 或 {{items}}' aria-label="遍历数据" /></el-form-item>
          <div class="two-fields"><el-form-item label="当前项变量" required><el-input v-model="draft.config.item_variable" placeholder="item" aria-label="当前项变量" /></el-form-item><el-form-item label="索引变量" required><el-input v-model="draft.config.index_variable" placeholder="index" aria-label="遍历索引变量" /></el-form-item></div>
          <p class="field-hint">每个数组元素执行一次子步骤，可通过当前项变量访问元素。</p>
        </template>
        <template v-else-if="draft.step_type === 'wait'"><el-form-item label="等待时间（秒）" required><el-input v-model="texts.seconds" placeholder="0 至 300，或 {{delay}}" aria-label="等待秒数" /></el-form-item><p class="field-hint">支持小数或完整变量引用，单次等待最多 300 秒。</p></template>
        <template v-else-if="draft.step_type === 'script'">
          <div class="script-heading"><strong>Python 3</strong><span>处理本次运行的变量</span></div>
          <el-form-item label="脚本代码" required><el-input v-model="draft.config.script.code" type="textarea" :rows="11" class="code-input" aria-label="Python 脚本" spellcheck="false" placeholder='ctx.variables.set("ready", True)&#10;ctx.log("准备完成")' /></el-form-item>
          <details class="script-help"><summary>变量与断言示例</summary><pre>value = ctx.variables.get("name", None)
ctx.variables.set("name", value)
ctx.log("执行日志", value)
ctx.assert_equal(value, "expected", "检查名称")</pre></details>
        </template>
        <template v-else-if="draft.step_type === 'database'">
          <el-alert v-if="!databaseConnections.length" title="暂无可用数据库连接，请先由管理员配置服务器数据库连接。" type="info" :closable="false" show-icon class="database-notice" />
          <el-form-item label="数据库连接" required><el-select v-model="draft.config.connection_id" placeholder="选择服务器已配置的连接" aria-label="数据库连接" :disabled="!databaseConnections.length"><el-option v-for="connection in databaseConnections" :key="connection.id" :value="connection.id" :label="connection.name || String(connection.id)" :disabled="connection.enabled === false" /></el-select></el-form-item>
          <el-form-item label="SQL" required><el-input v-model="draft.config.sql" type="textarea" :rows="6" class="code-input" aria-label="SQL" spellcheck="false" placeholder="SELECT id, status FROM orders WHERE id = :order_id" /></el-form-item>
          <el-form-item label="SQL 参数（JSON 对象）"><el-input v-model="texts.sqlParams" type="textarea" :rows="3" class="code-input" aria-label="SQL 参数" placeholder='{"order_id": {{order_id}}}' /></el-form-item>
          <el-form-item label="结果变量" required><el-input v-model="draft.config.output_variable" placeholder="query_result" aria-label="数据库结果变量" /></el-form-item>
        </template>
      </el-form>
    </div>
    <template #footer><el-button :disabled="saving" @click="close(false)">取消</el-button><el-button type="primary" :loading="saving" :disabled="saving || (kind === 'curl' && !curlParsed)" @click="save">{{ step ? '保存步骤' : '添加步骤' }}</el-button></template>
  </el-dialog>
</template>
<script setup>
import { computed, reactive, ref, watch } from 'vue'
import ApiAssertionsEditor from '../ApiAssertionsEditor.vue'
import ApiScriptEditor from '../ApiScriptEditor.vue'
import { JSON_VARIABLE_HINT } from '../../utils/apiVariables'
import { AUTOMATION_STEP_LABELS, CONDITION_OPERATORS, HTTP_METHODS, createStepDraft, formatStepJson, parseAutomationCurl, parseForeachItems, parseStepJson, parseStepNumber, validateStepDraft } from '../../utils/automationStepForm'
const props = defineProps({ visible: Boolean, step: { type: Object, default: null }, kind: { type: String, default: 'http' }, saving: Boolean, databaseConnections: { type: Array, default: () => [] } })
const emit = defineEmits(['update:visible', 'save'])
const draft = ref(createStepDraft('http')), error = ref(''), curlText = ref(''), curlParsed = ref(false), requestTab = ref('params'), assertionsValid = ref(true), draftKey = ref(0)
const texts = reactive({ params: '{}', headers: '{}', body: 'null', extracts: '[]', left: '', right: '', items: '[]', sqlParams: '{}', count: '1', seconds: '1' })
const leftMode = ref('string'), rightMode = ref('string')
const request = computed(() => draft.value.config.request)
const title = computed(() => ({ api: '接口步骤', case: '单接口用例步骤' })[draft.value.step_type] || AUTOMATION_STEP_LABELS[props.kind === 'curl' ? 'curl' : draft.value.step_type] || '步骤')
const displayValue = value => typeof value === 'string' ? value : formatStepJson(value)
function syncRequestTexts() {
  const value = request.value
  texts.params = formatStepJson(value.params || {}); texts.headers = formatStepJson(value.headers || {})
  texts.body = value.body_type === 'raw' ? (typeof value.body === 'string' ? value.body : value.body?.raw ?? '') : formatStepJson(value.body ?? null)
  texts.extracts = formatStepJson(value.extracts || [])
}
watch([() => props.visible, () => props.kind, () => props.step], () => {
  if (!props.visible) return
  draft.value = createStepDraft(props.kind, props.step); draftKey.value += 1
  error.value = ''; curlText.value = ''; curlParsed.value = false; requestTab.value = 'params'; assertionsValid.value = true
  const config = draft.value.config
  if (draft.value.step_type === 'http') syncRequestTexts()
  leftMode.value = typeof config.left === 'string' ? 'string' : 'json'; rightMode.value = typeof config.right === 'string' ? 'string' : 'json'
  texts.left = displayValue(config.left === undefined ? '' : config.left); texts.right = displayValue(config.right === undefined ? '' : config.right)
  texts.items = displayValue(config.items ?? []); texts.sqlParams = formatStepJson(config.params || {})
  texts.count = displayValue(config.count ?? 1); texts.seconds = displayValue(config.seconds ?? 1)
}, { immediate: true })
function close(value) { if (!props.saving) emit('update:visible', value) }
function parseCurlRequest() {
  try {
    const parsed = parseAutomationCurl(curlText.value)
    if (draft.value.name === AUTOMATION_STEP_LABELS.http || !draft.value.name.trim()) draft.value.name = parsed.name
    draft.value.config.request = parsed; syncRequestTexts(); curlParsed.value = true; error.value = ''
  } catch (e) { error.value = e.message; curlParsed.value = false }
}
function save() {
  if (props.saving || (props.kind === 'curl' && !curlParsed.value)) return
  try {
    const candidate = JSON.parse(JSON.stringify(draft.value)); const config = candidate.config
    if (candidate.step_type === 'http') {
      if (!assertionsValid.value) throw new Error('请先修正断言中的 JSON 配置')
      config.request = { ...config.request, name: candidate.name.trim(), url: config.request.url.trim(), params: parseStepJson(texts.params, '查询参数', 'object'), headers: parseStepJson(texts.headers, '请求头', 'object'), extracts: parseStepJson(texts.extracts, '变量提取', 'array') }
      if (config.request.body_provided) config.request.body = config.request.body_type === 'raw' ? texts.body : parseStepJson(texts.body, '请求体', config.request.body_type === 'form' ? 'object' : undefined)
    } else if (candidate.step_type === 'if') {
      config.left = leftMode.value === 'string' ? texts.left : parseStepJson(texts.left, '条件左值')
      if (!['exists', 'truthy'].includes(config.operator)) config.right = rightMode.value === 'string' ? texts.right : parseStepJson(texts.right, '条件右值')
    } else if (candidate.step_type === 'for') config.count = parseStepNumber(texts.count, '循环次数')
    else if (candidate.step_type === 'wait') config.seconds = parseStepNumber(texts.seconds, '等待时间')
    else if (candidate.step_type === 'foreach') config.items = parseForeachItems(texts.items)
    else if (candidate.step_type === 'database') config.params = parseStepJson(texts.sqlParams, 'SQL 参数', 'object')
    emit('save', validateStepDraft(candidate, props.databaseConnections)); error.value = ''
  } catch (e) { error.value = e.message || '请检查步骤配置' }
}
</script>
<style scoped>
.editor-error, .database-notice { margin-bottom: 18px; }
.request-line { width: 100%; display: flex; gap: 8px; }
.method-select { width: 126px; flex-shrink: 0; }
.code-input :deep(textarea), .example-code { font-family: 'SFMono-Regular', Consolas, monospace; font-size: 12px; line-height: 1.7; }
.field-hint { margin: 2px 0 12px; color: var(--el-text-color-secondary); font-size: 12px; line-height: 1.7; }
.curl-actions { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin: -6px 0 20px; color: var(--el-text-color-secondary); font-size: 12px; }
.preview-heading { border-top: 1px solid var(--el-border-color-light); padding: 18px 0 14px; color: var(--el-text-color-primary); font-size: 13px; font-weight: 600; }
.request-tabs { margin: 0 0 18px; }
.request-tabs :deep(.el-tabs__item) { font-size: 12px; padding: 0 13px; }
.body-options { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin-bottom: 10px; }
.example-code { display: block; color: var(--el-text-color-secondary); margin-bottom: 10px; overflow-wrap: anywhere; }
.timeout-field { margin-bottom: 0; }
.condition-grid { display: grid; grid-template-columns: minmax(0, 1fr) 140px minmax(0, 1fr); gap: 12px; }
.value-field { display: flex; flex-direction: column; gap: 8px; width: 100%; }
.two-fields { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; }
.script-heading { display: flex; align-items: center; gap: 12px; margin: 4px 0 18px; font-size: 12px; }
.script-heading strong { color: var(--app-accent-text, var(--el-color-primary)); }.script-heading span, .script-help { color: var(--el-text-color-secondary); }
.script-help { font-size: 12px; line-height: 1.7; }.script-help summary { cursor: pointer; }.script-help pre { white-space: pre-wrap; }
@media (max-width: 680px) { .condition-grid, .two-fields { grid-template-columns: 1fr; } .body-options { align-items: flex-start; flex-direction: column; } }
</style>
