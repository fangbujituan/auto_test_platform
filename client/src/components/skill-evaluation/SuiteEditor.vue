<template>
  <el-dialog :model-value="true" :title="suite?.id ? (suite.status === 'published' ? '从已发布用例集创建草稿' : '编辑用例集草稿') : '新建用例集'" width="900px" :close-on-click-modal="false" @close="$emit('close')">
    <el-alert v-if="error" :title="error" type="error" show-icon :closable="false" class="space" />
    <el-form label-position="top" :disabled="saving">
      <el-form-item label="用例集名称"><el-input v-model="name" maxlength="120" placeholder="例如：文件处理发布验收" /></el-form-item>
      <el-form-item label="覆盖说明（正式发布前必填）"><el-input v-model="coverage.summary" type="textarea" :rows="2" placeholder="说明核心业务、边界、反例及副作用场景的覆盖" /></el-form-item>
      <el-form-item label="判定器正反样例验证记录（正式发布前必填）"><el-input v-model="coverage.validatorValidation" type="textarea" :rows="2" placeholder="记录已知正确与错误样例及验证结论，不以模型自述代替证据" /></el-form-item>
      <div class="editor-toolbar">
        <span>{{ cases.length }} 个用例 · 断言由独立验证器检查</span>
        <div><el-button @click="mode = mode === 'form' ? 'json' : 'form'; switchMode()">{{ mode === 'form' ? '编辑 / 导入 JSON' : '返回表单' }}</el-button><el-button v-if="mode === 'form'" @click="addCase">添加用例</el-button></div>
      </div>
      <template v-if="mode === 'json'">
        <el-alert title="粘贴用例数组或包含 cases 数组的 JSON。返回表单或保存时会校验，不会丢弃未识别字段。" type="info" :closable="false" class="space" />
        <el-input v-model="source" type="textarea" :rows="18" aria-label="用例 JSON" class="code-input" />
      </template>
      <div v-else class="case-list">
        <article v-for="(item, index) in cases" :key="index" class="case-card">
          <div class="case-heading"><strong>用例 {{ index + 1 }}</strong><el-button type="danger" link :disabled="cases.length === 1" @click="removeCase(index)">移除</el-button></div>
          <div class="form-grid">
            <el-form-item label="稳定 ID"><el-input v-model="item.id" /></el-form-item>
            <el-form-item label="标题"><el-input v-model="item.title" placeholder="简述预期业务结果" /></el-form-item>
            <el-form-item label="类型"><el-select v-model="item.type" @change="value => onTypeChange(item, value)"><el-option label="业务任务" value="task" /><el-option label="自动选用 / 路由" value="routing" /></el-select></el-form-item>
            <el-form-item label="严重性"><el-select v-model="item.severity"><el-option label="普通" value="normal" /><el-option label="关键" value="critical" /></el-select></el-form-item>
          </div>
          <el-form-item label="用户任务"><el-input v-model="item.prompt" type="textarea" :rows="3" placeholder="填写真实用户任务；自动选用场景不要在提示词中点名 Skill" /></el-form-item>
          <div class="case-options"><span class="helper">套件内所有场景都计入执行覆盖</span><el-checkbox v-if="item.type === 'routing'" v-model="item.expectedTrigger">期望触发目标 Skill</el-checkbox></div>
          <el-form-item label="断言 JSON（id、type、category、expected；文件断言可含 path）">
            <el-input :model-value="assertionSources[index] ?? jsonText(item.assertions)" type="textarea" :rows="5" class="code-input" @update:model-value="value => assertionSources[index] = value" />
          </el-form-item>
          <p class="helper">业务产物使用 result，流程/禁止调用使用 behavior。可通过 JSON 模式配置后续轮次、标签和更多断言字段。</p>
        </article>
      </div>
    </el-form>
    <template #footer><el-button :disabled="saving" @click="$emit('close')">取消</el-button><el-button type="primary" :loading="saving" @click="save">保存草稿</el-button></template>
  </el-dialog>
</template>

<script setup>
import { onBeforeUnmount, reactive, ref } from 'vue'
import { createSkillSuite, updateSkillSuite } from '../../api/skillEvaluation'
import { defaultCase, failureText, jsonText, parseCases } from '../../utils/skillEvaluation'
const props = defineProps({ projectId: { type: [Number, String], required: true }, suite: { type: Object, default: null } })
const emit = defineEmits(['close', 'saved'])
const name = ref(props.suite?.name || '')
const coverage = reactive({ ...(props.suite?.coverage || {}), summary: props.suite?.coverage?.summary || '', validatorValidation: props.suite?.coverage?.validatorValidation || '' })
const cases = ref(JSON.parse(JSON.stringify(props.suite?.cases?.length ? props.suite.cases : [defaultCase()])))
const assertionSources = ref({})
const mode = ref('form')
const source = ref(jsonText(cases.value))
const error = ref('')
const saving = ref(false)
let disposed = false
onBeforeUnmount(() => { disposed = true })
function syncAssertions() {
  for (const [index, value] of Object.entries(assertionSources.value)) {
    try { if (cases.value[index]) cases.value[index].assertions = JSON.parse(value) } catch { throw new Error(`用例 ${Number(index) + 1} 的断言 JSON 格式错误`) }
  }
}
function switchMode() {
  error.value = ''
  try {
    if (mode.value === 'json') { syncAssertions(); source.value = jsonText(cases.value) }
    else { cases.value = parseCases(source.value); assertionSources.value = {} }
  } catch (reason) { error.value = failureText(reason); mode.value = mode.value === 'json' ? 'form' : 'json' }
}
function addCase() {
  try {
    syncAssertions()
    const item = defaultCase(cases.value.length + 1)
    while (cases.value.some(value => value.id === item.id)) item.id += '-new'
    cases.value.push(item)
    assertionSources.value = {}
  } catch (reason) { error.value = failureText(reason) }
}
function removeCase(index) { try { syncAssertions(); cases.value.splice(index, 1); assertionSources.value = {} } catch (reason) { error.value = failureText(reason) } }
function onTypeChange(item, value) {
  if (value === 'routing') item.expectedTrigger = true
  else delete item.expectedTrigger
}
async function save() {
  if (saving.value) return
  error.value = ''
  try {
    if (!name.value.trim()) throw new Error('请填写用例集名称')
    if (mode.value === 'form') syncAssertions()
    const parsed = parseCases(mode.value === 'json' ? source.value : jsonText(cases.value))
    saving.value = true
    const data = { name: name.value.trim(), cases: parsed, coverage: { ...coverage } }
    const response = props.suite?.id && props.suite.status === 'draft'
      ? await updateSkillSuite(props.projectId, props.suite.id, { ...data, revision: props.suite.revision })
      : await createSkillSuite(props.projectId, data)
    if (!disposed) emit('saved', response.data)
  } catch (reason) { if (!disposed) error.value = failureText(reason) }
  finally { if (!disposed) saving.value = false }
}
</script>

<style scoped>
.space { margin-bottom: 16px; }.editor-toolbar, .case-heading, .case-options { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin-bottom: 12px; }.case-list { max-height: 58vh; overflow-y: auto; padding-right: 5px; }.case-card { padding: 18px; margin-bottom: 14px; border: 1px solid var(--el-border-color-lighter); border-radius: 8px; }.form-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 0 16px; }.form-grid .el-select { width: 100%; }.case-options { justify-content: flex-start; }.helper { color: var(--el-text-color-secondary); font-size: 12px; margin-bottom: 0; }.code-input :deep(textarea) { font-family: ui-monospace, monospace; font-size: 12px; }@media(max-width: 600px) { .form-grid { grid-template-columns: 1fr; }.editor-toolbar { align-items: flex-start; flex-direction: column; } }
</style>
