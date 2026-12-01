<template>
  <div class="assertion-editor">
    <div class="assertion-toolbar"><el-button size="small" @click="add">新增断言</el-button><span>所有启用的断言均通过才算验证通过；未配置断言时显示未验证。</span></div>
    <div v-for="(rule, index) in modelValue" :key="index" class="assertion-row">
      <el-switch :model-value="rule.enabled !== false" @update:model-value="patch(index, { enabled: $event })" :aria-label="`启用断言 ${index + 1}`" />
      <el-input :model-value="rule.name" placeholder="断言名称" @update:model-value="patch(index, { name: $event })" />
      <el-select :model-value="rule.type" @update:model-value="changeType(index, $event)" aria-label="检查类型">
        <el-option v-for="(label, key) in types" :key="key" :label="label" :value="key" />
        <el-option v-if="!types[rule.type]" :label="rule.type" :value="rule.type" />
      </el-select>
      <el-button link :disabled="Object.values(errors).some(Boolean)" @click="duplicate(index)">复制</el-button><el-button link type="danger" @click="remove(index)">删除</el-button>
      <div class="assertion-config">
        <template v-if="rule.type === 'status_code'"><span>期望状态码</span><el-input-number :model-value="rule.config.expected" :min="100" :max="599" @update:model-value="config(index, { expected: $event })" /></template>
        <template v-else-if="rule.type === 'response_time'"><span>响应时间 ≤</span><el-input-number :model-value="rule.config.max_ms" :min="0" @update:model-value="config(index, { max_ms: $event })" /><span>ms</span></template>
        <template v-else-if="['json_path', 'header'].includes(rule.type)">
          <el-input :model-value="rule.config[rule.type === 'header' ? 'name' : 'path']" :placeholder="rule.type === 'header' ? '响应头名称' : '$.data.id'" @update:model-value="config(index, { [rule.type === 'header' ? 'name' : 'path']: $event })" />
          <el-select :model-value="rule.config.op || 'equals'" @update:model-value="config(index, { op: $event })" aria-label="比较方式"><el-option v-for="op in operators(rule.type)" :key="op[0]" :value="op[0]" :label="op[1]" /></el-select>
        </template>
        <template v-else-if="rule.type === 'text_contains'"><el-input :model-value="rule.config.value" placeholder="期望包含的文本" @update:model-value="config(index, { value: $event })" /><el-checkbox :model-value="rule.config.negate || false" @update:model-value="config(index, { negate: $event })">不包含</el-checkbox></template>
        <template v-if="needsValue(rule)">
          <el-select :model-value="valueType(rule, index)" @update:model-value="changeValueType(index, $event)" aria-label="期望值类型"><el-option label="字符串" value="string" /><el-option label="JSON（数字 / 布尔 / 对象 / 数组 / null）" value="json" /></el-select>
          <el-input :model-value="valueText(rule, index)" placeholder="期望值，支持 {{变量名}}" @update:model-value="setValue(index, $event)" />
        </template>
        <template v-if="rule.type === 'json_subset' || !types[rule.type]"><el-input type="textarea" :model-value="configDrafts[index] ?? JSON.stringify(rule.config, null, 2)" :rows="3" aria-label="断言 JSON 配置" @update:model-value="setConfig(index, $event)" /></template>
        <span v-if="errors[index]" class="error" role="alert">{{ errors[index] }}</span>
      </div>
    </div>
    <el-empty v-if="!modelValue.length" description="尚未配置断言" :image-size="45" />
  </div>
</template>
<script setup>
import { reactive } from 'vue'
const props = defineProps({ modelValue: { type: Array, default: () => [] }, draftState: { type: Object, default: () => ({}) } })
const emit = defineEmits(['update:modelValue', 'validity', 'update:draftState'])
const errors = reactive({ ...props.draftState.errors }), drafts = reactive({ ...props.draftState.drafts }), modes = reactive({ ...props.draftState.modes }), configDrafts = reactive({ ...props.draftState.configDrafts })
const types = { status_code: '状态码', json_path: 'JSON 字段', header: '响应头', text_contains: '响应文本', response_time: '响应耗时', json_subset: 'JSON 子结构' }
const defaults = { status_code: { expected: 200 }, json_path: { path: '$.code', op: 'equals', value: 0 }, header: { name: 'Content-Type', op: 'contains', value: 'application/json' }, text_contains: { value: '' }, response_time: { max_ms: 1000 }, json_subset: { expected: {} } }
const copy = value => JSON.parse(JSON.stringify(value))
const patch = (index, changes) => emit('update:modelValue', props.modelValue.map((rule, i) => i === index ? { ...rule, ...changes } : rule))
const config = (index, changes) => patch(index, { config: { ...props.modelValue[index].config, ...changes } })
const add = () => emit('update:modelValue', [...props.modelValue, { type: 'status_code', name: '', enabled: true, config: { expected: 200 } }])
const duplicate = index => { clearDrafts(); emit('update:modelValue', [...props.modelValue.slice(0, index + 1), copy(props.modelValue[index]), ...props.modelValue.slice(index + 1)]) }
const clearDrafts = () => { for (const state of [errors,drafts,modes,configDrafts]) for (const key of Object.keys(state)) delete state[key]; validity() }
const remove = index => {
  for (const state of [errors, drafts, modes, configDrafts]) {
    const next = Object.fromEntries(Object.entries(state).filter(([key]) => Number(key) !== index).map(([key, value]) => [Number(key) > index ? Number(key) - 1 : key, value]))
    for (const key of Object.keys(state)) delete state[key]
    Object.assign(state, next)
  }
  validity(); emit('update:modelValue', props.modelValue.filter((_, i) => i !== index))
}
const changeType = (index, type) => { delete errors[index]; delete drafts[index]; delete modes[index]; delete configDrafts[index]; validity(); patch(index, { type, config: copy(defaults[type]) }) }
const operators = type => Object.entries({ equals: '等于', not_equals: '不等于', contains: '包含', regex: '正则匹配', exists: '存在', not_exists: '不存在', ...(type === 'json_path' ? { in: '属于', gt: '大于', gte: '大于等于', lt: '小于', lte: '小于等于' } : {}) })
const needsValue = rule => ['json_path','header'].includes(rule.type) && !['exists','not_exists'].includes(rule.config.op)
const valueType = (rule, index) => modes[index] || (typeof rule.config.value === 'string' ? 'string' : 'json')
const valueText = (rule, index) => drafts[index] ?? (valueType(rule,index) === 'string' ? rule.config.value ?? '' : JSON.stringify(rule.config.value))
const validity = () => {
  emit('validity', !Object.values(errors).some(Boolean))
  emit('update:draftState', { errors: { ...errors }, drafts: { ...drafts }, modes: { ...modes }, configDrafts: { ...configDrafts } })
}
const changeValueType = (index, mode) => { modes[index] = mode; delete drafts[index]; delete errors[index]; config(index, { value: mode === 'string' ? '' : null }); validity() }
const setValue = (index, text) => {
  drafts[index] = text
  try { const value = valueType(props.modelValue[index], index) === 'string' ? text : JSON.parse(text); delete errors[index]; config(index, { value }) }
  catch { errors[index] = '请输入有效 JSON，字符串请选择字符串类型' }
  validity()
}
const setConfig = (index, text) => {
  configDrafts[index] = text
  try { const value = JSON.parse(text); if (!value || Array.isArray(value) || typeof value !== 'object') throw new Error(); delete errors[index]; patch(index, { config: value }) }
  catch { errors[index] = '配置必须是有效 JSON 对象' }
  validity()
}
</script>
<style scoped>
.assertion-editor { padding: 12px 4px; }.assertion-toolbar { display:flex; gap:12px; align-items:center; font-size:12px; color:var(--el-text-color-secondary); margin-bottom:12px; }
.assertion-row { display:grid; grid-template-columns:48px minmax(100px,1fr) minmax(120px,1fr) 40px 40px; gap:10px; padding:12px 0; border-bottom:1px solid var(--el-border-color-lighter); }
.assertion-config { grid-column:2 / -1; display:flex; flex-wrap:wrap; gap:8px; align-items:center; font-size:12px; }.assertion-config > .el-input,.assertion-config > .el-select { width:200px; }.error { color:var(--el-color-danger); width:100%; }
</style>
