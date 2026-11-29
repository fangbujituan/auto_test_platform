<template>
  <el-popover v-model:visible="visible" trigger="click" :width="620" @before-enter="begin">
    <template #reference><el-button :type="modelValue ? 'primary' : 'default'" :plain="!!modelValue">高级筛选<span v-if="modelValue"> · 已设置</span></el-button></template>
    <div class="advanced-filter" @keydown.esc.stop="visible = false">
      <div class="filter-heading"><strong>组合条件</strong><el-select v-model="draft.logic" aria-label="条件关系"><el-option label="满足全部条件（且）" value="and" /><el-option label="满足任一条件（或）" value="or" /></el-select></div>
      <p>筛选只改变展示范围，不会修改缺陷内容。</p>
      <el-alert v-if="nested" title="当前视图包含复杂条件。可保留原条件，或清空后重新设置。" type="info" :closable="false" />
      <div v-for="(condition,index) in draft.conditions" v-else :key="index" class="filter-row">
        <el-select v-model="condition.field" placeholder="字段" aria-label="筛选字段" @change="condition.value = ''; condition.operator = 'eq'"><el-option v-for="field in fields" :key="field.value" :value="field.value" :label="field.label" /></el-select>
        <el-select v-model="condition.operator" aria-label="运算符"><el-option v-for="op in operators(condition.field)" :key="op.value" :value="op.value" :label="op.label" /></el-select>
        <template v-if="!['empty','not_empty'].includes(condition.operator)">
          <el-select v-if="options(condition.field).length" v-model="condition.value" filterable placeholder="选择值" aria-label="筛选值"><el-option v-for="o in options(condition.field)" :key="o.value" :value="o.value" :label="o.label" /></el-select>
          <el-input v-else v-model="condition.value" maxlength="200" placeholder="输入值" aria-label="筛选值" />
        </template><span v-else class="empty-value">无需填写值</span>
        <el-button text type="danger" aria-label="删除条件" @click="draft.conditions.splice(index,1)">移除</el-button>
      </div>
      <el-button v-if="!nested" link type="primary" :disabled="draft.conditions.length >= 20" @click="draft.conditions.push({field:'title',operator:'contains',value:''})">＋ 添加条件</el-button>
      <p v-if="error" class="filter-error" role="alert">{{ error }}</p>
      <div class="filter-footer"><el-button @click="clear">清空条件</el-button><span /><el-button @click="visible=false">取消</el-button><el-button type="primary" @click="apply">应用</el-button></div>
    </div>
  </el-popover>
</template>
<script setup>
import { ref, watch } from 'vue'
const props = defineProps({ modelValue: {type:Object,default:null}, metadata: {type:Object,default:()=>({})} })
const emit = defineEmits(['update:modelValue'])
const visible = ref(false), nested = ref(false), error = ref(''), draft = ref({logic:'and',conditions:[]})
const fields = [{value:'title',label:'名称'},{value:'status',label:'状态'},{value:'priority',label:'优先级'},
  {value:'category',label:'业务分类'},{value:'module',label:'所属模块'},{value:'environment',label:'发生环境'},
  {value:'assignee_id',label:'经办人'},{value:'reporter_id',label:'报告人'},{value:'verifier_id',label:'验证人员'},
  {value:'issue_type',label:'问题类型'},{value:'discovery_stage',label:'发现阶段'}]
const numericFields = new Set(['id','assignee_id','reporter_id','verifier_id','current_owner_id'])
const dateFields = new Set(['planned_start_date','planned_end_date'])
const timeFields = new Set(['created_at','updated_at'])
const supportedFields = new Set([...fields.map(item=>item.value),'id','severity','terminal_type','discovery_method','current_owner_id',...dateFields,...timeFields])
const emptyOperators = new Set(['empty','not_empty','is_empty','is_not_empty'])
const operators = field => [{value:'eq',label:'等于'},{value:'ne',label:'不等于'},
  ...(!['status','priority'].includes(field) && !String(field || '').endsWith('_id') ? [{value:'contains',label:'包含'},{value:'not_contains',label:'不包含'}] : []),
  {value:'empty',label:'为空'},{value:'not_empty',label:'不为空'}]
function options(field) {
  if (field === 'status') return props.metadata.statuses || []
  if (field === 'priority') return props.metadata.priorities || []
  if (String(field || '').endsWith('_id')) return (props.metadata.members || []).map(member=>({value:member.id ?? member.user_id,label:member.username || member.name}))
  return props.metadata.options?.[field] || []
}
function begin() {
  try { draft.value = JSON.parse(JSON.stringify(props.modelValue || {logic:'and',conditions:[]})) }
  catch { draft.value = {logic:'and',conditions:[]}; error.value = '筛选配置无法读取，请重新设置。'; return }
  nested.value = !Array.isArray(draft.value?.conditions) || draft.value.conditions.some(condition => !condition || condition.conditions || !fields.some(field=>field.value===condition.field) || !operators(condition.field).some(operator=>operator.value===condition.operator))
  error.value = ''
}
function clear() { draft.value = {logic:'and',conditions:[]}; nested.value = false; error.value = '' }
function validationError(filter) {
  let count = 0
  const invalid = message => { throw new Error(message) }
  const checkValue = (field,value) => {
    if (numericFields.has(field)) {
      if (typeof value === 'boolean' || !/^[1-9]\d*$/.test(String(value)) || Number(value)>2147483647) invalid('人员或编号条件必须选择有效的正整数。')
      return
    }
    if (typeof value !== 'string' || !value.trim() || value.length>200) invalid('请填写 1–200 字的有效筛选值。')
    const enums = {status:props.metadata.statuses,priority:props.metadata.priorities,severity:props.metadata.severities}
    if (enums[field]?.length && !enums[field].some(option=>option.value===value)) invalid('请选择有效的状态、优先级或严重程度。')
    if (dateFields.has(field)) {
      if (!/^\d{4}-\d{2}-\d{2}$/.test(value) || !Number.isFinite(Date.parse(value+'T00:00:00Z')) || new Date(value+'T00:00:00Z').toISOString().slice(0,10)!==value) invalid('日期条件必须为有效的 YYYY-MM-DD 日期。')
    }
    if (timeFields.has(field)) {
      const day = value.slice(0,10), dayTime = Date.parse(day+'T00:00:00Z')
      if (!/^\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:\d{2})?)?$/.test(value) || !Number.isFinite(Date.parse(value)) || !Number.isFinite(dayTime) || new Date(dayTime).toISOString().slice(0,10)!==day) invalid('请选择有效的日期时间。')
    }
  }
  const visit = (node,depth=0) => {
    if (++count>60 || depth>3 || !node || typeof node!=='object' || Array.isArray(node)) invalid('筛选最多支持 60 个条件和 3 层嵌套。')
    if ('conditions' in node) {
      if (Object.keys(node).some(key=>!['logic','conditions'].includes(key)) || !['and','or'].includes(node.logic) || !Array.isArray(node.conditions) || !node.conditions.length) invalid('请设置条件关系并补全每个条件组。')
      node.conditions.forEach(child=>visit(child,depth+1));return
    }
    if (Object.keys(node).some(key=>!['field','operator','op','value'].includes(key)) || !supportedFields.has(node.field)) invalid('筛选字段不受支持，请重新选择。')
    const operator = node.operator ?? node.op
    if (emptyOperators.has(operator)) return
    if (!['eq','ne','contains','not_contains','in','not_in','gte','lte'].includes(operator)) invalid('筛选运算符无效，请重新选择。')
    if (['contains','not_contains'].includes(operator) && (numericFields.has(node.field) || dateFields.has(node.field) || timeFields.has(node.field))) invalid('人员、编号和日期字段不支持文本包含。')
    if (['gte','lte'].includes(operator) && !dateFields.has(node.field) && !timeFields.has(node.field) && node.field!=='id') invalid('该字段不支持大小比较。')
    if (['in','not_in'].includes(operator)) {
      if (!Array.isArray(node.value) || !node.value.length || node.value.length>100) invalid('请选择 1–100 个筛选值。')
      node.value.forEach(value=>checkValue(node.field,value))
    } else checkValue(node.field,node.value)
  }
  try {visit(filter);return ''} catch(failure) {return failure.message}
}
function apply() {
  if (Array.isArray(draft.value?.conditions) && !draft.value.conditions.length && ['and','or'].includes(draft.value.logic) && Object.keys(draft.value).every(key=>['logic','conditions'].includes(key))) {emit('update:modelValue',null);visible.value=false;return}
  error.value = validationError(draft.value)
  if (error.value) return
  emit('update:modelValue',JSON.parse(JSON.stringify(draft.value)));visible.value=false
}
// Browser navigation can replace the current filter while the popover is open.
watch(()=>props.modelValue,()=>{visible.value=false;error.value=''})
</script>
<style scoped>
.filter-heading,.filter-row,.filter-footer{display:flex;gap:8px;align-items:center}.filter-heading{justify-content:space-between}.filter-heading .el-select{width:200px}.advanced-filter p{font-size:12px;color:var(--el-text-color-secondary)}.filter-row{margin:10px 0}.filter-row .el-select,.filter-row .el-input,.empty-value{flex:1;min-width:0}.empty-value{font-size:12px;color:var(--el-text-color-secondary)}.filter-footer{border-top:1px solid var(--el-border-color-lighter);padding-top:14px;margin-top:14px}.filter-footer span{flex:1}.advanced-filter .filter-error{color:var(--el-color-danger)}
</style>
