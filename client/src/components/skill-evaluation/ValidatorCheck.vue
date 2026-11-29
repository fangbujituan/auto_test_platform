<template>
  <el-dialog :model-value="true" :title="`验证判定器 · ${suite.name}`" width="820px" :close-on-click-modal="false" @close="$emit('close')">
    <el-alert title="使用已知正确与错误产物，实际运行当前版本的独立判定器" description="为每个用例填写 positive 和 negative 的文件、最终文本及工具事件。下面是待填写的输入结构，保存审核说明不能代替真实验证。套件修改后须重新验证。" type="info" :closable="false" class="space" />
    <el-alert v-if="error" :title="error" type="error" :closable="false" class="space" />
    <el-form label-position="top"><el-form-item label="正反样例 fixtures JSON"><el-input v-model="source" type="textarea" :rows="16" :disabled="busy" class="code-input" /></el-form-item></el-form>
    <section v-if="result"><h3>验证结果：{{ labelOf(result.status) }}</h3><pre>{{ jsonText(result) }}</pre></section>
    <template #footer><el-button @click="$emit('close')">关闭</el-button><el-button type="primary" :loading="busy" @click="validate">运行正反例验证</el-button></template>
  </el-dialog>
</template>
<script setup>
import { onBeforeUnmount, ref } from 'vue'
import { validateSkillSuite } from '../../api/skillEvaluation'
import { failureText, jsonText, labelOf } from '../../utils/skillEvaluation'
const props = defineProps({ projectId: { type: [Number, String], required: true }, suite: { type: Object, required: true } })
const emit = defineEmits(['close', 'validated'])
const source = ref(jsonText(Object.fromEntries((props.suite.cases || []).map(item => [item.id, { positive: { files: {}, finalMessage: '', tools: [] }, negative: { files: {}, finalMessage: '', tools: [] } }]))))
const error = ref(''); const busy = ref(false); const result = ref(props.suite.validation || null)
let disposed = false
onBeforeUnmount(() => { disposed = true })
async function validate() {
  if (busy.value) return
  error.value = ''; result.value = null
  try {
    let fixtures
    try { fixtures = JSON.parse(source.value) } catch { throw new Error('正反样例 JSON 格式错误') }
    if (!fixtures || Array.isArray(fixtures) || typeof fixtures !== 'object') throw new Error('fixtures 必须是以用例 ID 为键的对象')
    busy.value = true
    const response = await validateSkillSuite(props.projectId, props.suite.id, { revision: props.suite.revision, fixtures })
    if (!disposed) { result.value = response.data.validation || response.data; emit('validated', response.data) }
  } catch (reason) { if (!disposed) error.value = failureText(reason) }
  finally { if (!disposed) busy.value = false }
}
defineExpose({ source, validate })
</script>
<style scoped>
.space { margin-bottom: 16px; }.code-input :deep(textarea), pre { font: 12px/1.7 ui-monospace, monospace; }pre { max-height: 300px; overflow: auto; padding: 14px; background: var(--el-fill-color-light); white-space: pre-wrap; overflow-wrap: anywhere; }h3 { font-size: 14px; }
</style>
