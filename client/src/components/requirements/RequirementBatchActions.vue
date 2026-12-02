<template>
  <div v-if="rows.length" class="batch-bar" role="status"><strong>已选 {{ rows.length }} 条</strong><span>仅当前页</span><el-button size="small" type="primary" @click="open">批量修改</el-button><el-button size="small" @click="emit('clear')">取消选择</el-button></div>
  <el-dialog v-model="visible" :title="step === 'result' ? '批量修改结果' : step === 'preview' ? '确认批量修改' : '批量修改需求'" width="660px" append-to-body :close-on-click-modal="false" :close-on-press-escape="!saving" :show-close="!saving" :before-close="close">
    <template v-if="step === 'edit'">
      <p class="batch-hint">将修改当前页选中的 {{ targets.length }} 条需求。仅勾选的字段会发生变化。</p>
      <div class="change-field"><el-checkbox v-model="enabled.priority">优先级</el-checkbox><el-select v-model="draft.priority" :disabled="!enabled.priority" aria-label="批量优先级"><el-option v-for="option in priorities" :key="option.value" :value="option.value" :label="option.label" /></el-select></div>
      <div class="change-field"><el-checkbox v-model="enabled.sprint_id">冲刺</el-checkbox><el-select v-model="draft.sprint_id" :disabled="!enabled.sprint_id" clearable filterable placeholder="未关联" aria-label="批量冲刺"><el-option v-for="option in sprints" :key="option.id" :value="option.id" :label="option.name" /></el-select></div>
      <div class="change-field"><el-checkbox v-model="enabled.owner_id">主要负责人</el-checkbox><el-select v-model="draft.owner_id" :disabled="!enabled.owner_id" clearable filterable placeholder="未设置" aria-label="批量主要负责人"><el-option v-for="option in members" :key="option.user_id" :value="option.user_id" :label="option.username" /></el-select></div>
      <div class="change-field"><el-checkbox v-model="enabled.planned_start_date">计划开始日期</el-checkbox><el-date-picker v-model="draft.planned_start_date" :disabled="!enabled.planned_start_date" value-format="YYYY-MM-DD" placeholder="清空日期" aria-label="批量计划开始日期" /></div>
      <div class="change-field"><el-checkbox v-model="enabled.planned_end_date">计划结束日期</el-checkbox><el-date-picker v-model="draft.planned_end_date" :disabled="!enabled.planned_end_date" value-format="YYYY-MM-DD" placeholder="清空日期" aria-label="批量计划结束日期" /></div>
      <div v-for="field in multiFields" :key="field.key" class="multi-change"><el-checkbox v-model="enabled[field.key]">{{ field.label }}</el-checkbox><el-radio-group v-model="draft[field.key].mode" :disabled="!enabled[field.key]" size="small" :aria-label="`${field.label}修改方式`"><el-radio-button value="add">添加</el-radio-button><el-radio-button value="remove">移除</el-radio-button><el-radio-button value="replace">替换全部</el-radio-button></el-radio-group><el-select v-model="draft[field.key].values" :disabled="!enabled[field.key]" multiple filterable clearable :placeholder="draft[field.key].mode === 'replace' ? '留空将清空全部关联' : '选择对象'" :aria-label="`批量${field.label}`"><el-option v-for="option in options(field.key)" :key="option.id" :value="option.id" :label="option.label" /></el-select></div>
    </template>
    <template v-else-if="step === 'preview'">
      <p class="batch-hint">确认对以下 {{ targets.length }} 条需求执行修改：</p>
      <ul class="change-summary"><li v-for="line in summary" :key="line">{{ line }}</li></ul>
      <el-alert v-if="retrying" title="已重新取得失败项的最新版本，请核对当前值后确认重试。" type="warning" :closable="false" />
      <div class="target-list"><div v-for="row in targets" :key="row.id"><strong>{{ row.req_number || `#${row.id}` }} · {{ row.title || '需求' }}</strong><small v-if="retrying">当前：{{ currentValues(row) }}</small></div></div>
    </template>
    <template v-else>
      <div class="batch-counts"><strong>{{ results.filter(item => item.success).length }} 条成功</strong><strong>{{ failures.length }} 条失败</strong></div>
      <div class="result-list"><div v-for="item in results" :key="item.id" :class="{failed:!item.success}"><span>{{ names[item.id] || `#${item.id}` }}</span><span>{{ item.success ? '已更新' : item.message || '更新失败' }}</span></div></div>
      <p v-if="failures.length" class="batch-hint">成功项不会重复修改。重试前会刷新失败项，并展示最新值供确认。</p>
    </template>
    <el-alert v-if="error" :title="error" type="error" :closable="false" show-icon />
    <template #footer>
      <el-button :disabled="saving" @click="visible = false">{{ step === 'result' ? '关闭' : '取消' }}</el-button>
      <el-button v-if="step === 'preview' && !retrying" :disabled="saving" @click="step = 'edit'">返回修改</el-button>
      <el-button v-if="step === 'edit'" type="primary" @click="preview">预览修改</el-button>
      <el-button v-if="step === 'preview'" type="primary" :loading="saving" @click="submit">确认修改 {{ targets.length }} 条</el-button>
      <el-button v-if="step === 'result' && failures.length" type="primary" :loading="saving" @click="prepareRetry">仅重试失败的 {{ failures.length }} 条</el-button>
    </template>
  </el-dialog>
</template>
<script setup>
import { computed, onBeforeUnmount, reactive, ref, watch } from 'vue'
import { batchUpdateRequirements, getRequirement } from '../../api/requirement'
const props = defineProps({ projectId:Number, userId:Number, contextKey:String, rows:{type:Array,default:()=>[]}, priorities:{type:Array,default:()=>[]}, sprints:{type:Array,default:()=>[]}, tags:{type:Array,default:()=>[]}, members:{type:Array,default:()=>[]} })
const emit = defineEmits(['clear','completed'])
const visible = ref(false), step = ref('edit'), saving = ref(false), error = ref(''), targets = ref([]), results = ref([]), retrying = ref(false), names = ref({})
const enabled = reactive({}), draft = reactive({})
const changes = reactive({})
const multiFields = [{key:'assignee_ids',label:'关联人'},{key:'tag_ids',label:'标签'}]
let generation = 0, disposed = false, requestId = '', jobContext = '', jobProject = null
function replaceChanges(value) { for (const key of Object.keys(changes)) delete changes[key]; Object.assign(changes,value) }
const failures = computed(() => results.value.filter(item => !item.success))
const options = key => key === 'tag_ids' ? props.tags.map(item => ({id:item.id,label:item.name})) : props.members.map(item => ({id:item.user_id,label:item.username}))
function label(key,value) { if (value == null || value === '') return '未设置'; return key === 'priority' ? props.priorities.find(item => item.value === value)?.label || value : key === 'sprint_id' ? props.sprints.find(item => item.id === value)?.name || `#${value}` : key === 'owner_id' ? props.members.find(item => item.user_id === value)?.username || `#${value}` : value }
const fieldNames = {priority:'优先级',sprint_id:'冲刺',owner_id:'主要负责人',planned_start_date:'计划开始日期',planned_end_date:'计划结束日期'}
const summary = computed(() => Object.entries(changes).map(([key,value]) => {
  if (!multiFields.some(field => field.key === key)) return `${fieldNames[key]}设为：${label(key,value)}`
  const name = multiFields.find(field => field.key === key).label
  const selected = value.values.map(id => options(key).find(item => item.id === id)?.label || `#${id}`).join('、')
  return `${name}${{add:'添加',remove:'移除',replace:'替换为'}[value.mode]}：${selected || '清空全部关联'}`
}))
function currentValues(row) { return Object.keys(changes).map(key => {
  if (key === 'tag_ids') return `标签：${row.tags?.map(item => item.name).join('、') || '无'}`
  if (key === 'assignee_ids') return `关联人：${row.assignees?.map(item => item.username).join('、') || '无'}`
  return `${fieldNames[key]}：${label(key,row[key])}`
}).join('；') }
function open() {
  if (!props.rows.length || saving.value) return
  generation++; targets.value = props.rows.map(row => ({...row})); names.value = Object.fromEntries(targets.value.map(row => [row.id,row.title])); results.value = []; error.value = ''; retrying.value = false
  for (const key of Object.keys(enabled)) delete enabled[key]
  Object.assign(draft,{priority:'medium',sprint_id:null,owner_id:null,planned_start_date:null,planned_end_date:null,assignee_ids:{mode:'add',values:[]},tag_ids:{mode:'add',values:[]}})
  replaceChanges({}); jobProject = props.projectId; jobContext = props.contextKey; requestId = globalThis.crypto?.randomUUID?.() || `batch-${Date.now()}-${Math.random().toString(36).slice(2)}`
  step.value = 'edit'; visible.value = true
}
function preview() {
  replaceChanges(Object.fromEntries(Object.keys(enabled).filter(key => enabled[key]).map(key => [key,multiFields.some(field => field.key === key) ? {...draft[key],values:[...draft[key].values]} : draft[key] || null])))
  error.value = ''
  if (!Object.keys(changes).length) { error.value = '请至少选择一个要修改的字段'; return }
  if (multiFields.some(({key}) => changes[key] && changes[key].mode !== 'replace' && !changes[key].values.length)) { error.value = '添加或移除关联时至少选择一个对象'; return }
  if (changes.planned_start_date && changes.planned_end_date && changes.planned_start_date > changes.planned_end_date) { error.value = '计划结束日期不能早于开始日期'; return }
  step.value = 'preview'
}
async function submit() {
  if (saving.value || disposed || !visible.value || props.projectId !== jobProject || props.contextKey !== jobContext) return
  const current = generation; saving.value = true; error.value = ''
  try {
    const response = await batchUpdateRequirements({project_id:jobProject,client_request_id:requestId,items:targets.value.map(row => ({id:row.id,version:row.version})),changes:JSON.parse(JSON.stringify(changes))},{silentError:true})
    if (disposed || current !== generation) return
    const incoming = response.data.items || []
    const updated = new Map(results.value.map(item => [item.id,item])); incoming.forEach(item => updated.set(item.id,item)); results.value = [...updated.values()]
    step.value = 'result'; emit('completed',{projectId:jobProject,contextKey:jobContext,results:incoming}); emit('clear')
  } catch (failure) { if (current === generation) error.value = failure.response?.data?.message || '暂未确认提交结果，输入已保留，可安全重试。' }
  finally { if (current === generation) saving.value = false }
}
async function prepareRetry() {
  if (saving.value || disposed || props.contextKey !== jobContext) return
  const current = generation; saving.value = true; error.value = ''
  const latest = await Promise.allSettled(failures.value.map(item => getRequirement(item.id,{params:{project_id:jobProject},silentError:true})))
  if (disposed || current !== generation) return
  const failed = failures.value
  targets.value = latest.flatMap((result,index) => {
    if (result.status === 'fulfilled') return [result.value.data]
    const item = results.value.find(value => value.id === failed[index].id); if (item) item.message = result.reason.response?.data?.message || '无法取得最新内容，暂不能重试'
    return []
  })
  saving.value = false
  if (!targets.value.length) { error.value = '失败项当前均不可修改，请处理权限或对象问题后重试。'; return }
  retrying.value = true; step.value = 'preview'
}
function close(done) { if (!saving.value) done() }
watch(() => [props.projectId,props.userId,props.contextKey], () => { generation++; visible.value = false; saving.value = false; results.value = []; targets.value = [] })
onBeforeUnmount(() => { disposed = true; generation++ })
</script>
<style scoped>
.batch-bar{display:flex;align-items:center;gap:12px;padding:10px 16px;background:var(--el-color-primary-light-9);border-bottom:1px solid var(--el-color-primary-light-7);font-size:13px}.batch-bar>span{color:var(--el-text-color-regular)}.batch-bar .el-button{margin:0}.batch-hint{margin:0 0 16px;font-size:13px;color:var(--el-text-color-regular);line-height:1.7}.change-field{display:grid;grid-template-columns:150px 1fr;gap:12px;align-items:center;margin-bottom:16px}.change-field>.el-select,.change-field :deep(.el-date-editor){width:100%}.multi-change{display:grid;gap:10px;padding:14px 0;border-top:1px solid var(--el-border-color-light)}.change-summary{padding-left:22px;line-height:1.9;font-size:14px;margin:0 0 16px}.target-list,.result-list{max-height:280px;overflow:auto;border:1px solid var(--el-border-color-light);border-radius:6px;margin:16px 0}.target-list>div{padding:10px 12px;border-bottom:1px solid var(--el-fill-color);font-size:13px}.target-list small{display:block;margin-top:5px;color:var(--el-text-color-regular);line-height:1.6}.batch-counts{display:flex;gap:24px;font-size:16px}.result-list>div{display:flex;justify-content:space-between;gap:16px;padding:10px 12px;border-bottom:1px solid var(--el-fill-color);font-size:13px}.result-list .failed{color:var(--el-color-danger)}
</style>
