<template>
  <el-dialog :model-value="modelValue" title="字段与节点流程" width="min(940px, 94vw)" append-to-body :close-on-click-modal="false" :before-close="close" @closed="error = ''">
    <el-skeleton v-if="loading" :rows="7" animated />
    <template v-else>
      <el-alert v-if="error" :title="error" type="error" :closable="false" show-icon><el-button v-if="conflict" link type="primary" :disabled="saving" @click="reloadLatest">重新加载最新配置</el-button></el-alert>
      <el-form :disabled="saving || !ready" @submit.prevent>
      <el-tabs v-model="tab">
        <el-tab-pane label="自定义字段" name="fields">
          <p class="hint">字段属于当前项目。删除字段配置会隐藏字段，已保存的历史值保留。</p>
          <div v-for="(field,index) in draft.fields" :key="fieldKey(field)" class="field-row">
            <el-input v-model="field.label" aria-label="字段名称" placeholder="字段名称" maxlength="50" />
            <el-input :model-value="field.key" aria-label="字段标识" placeholder="英文标识，如 business" :disabled="lockedFields.has(field)" maxlength="40" @update:model-value="value => renameField(field,value)" />
            <el-select v-model="field.type" aria-label="字段类型" :disabled="lockedFields.has(field)"><el-option v-for="kind in kinds" :key="kind.value" :value="kind.value" :label="kind.label" /></el-select>
            <el-checkbox v-model="field.required">必填</el-checkbox>
            <el-button text type="danger" @click="removeField(index)">移除</el-button>
            <el-select v-if="field.type === 'select'" v-model="field.options" multiple filterable allow-create default-first-option aria-label="字段选项" placeholder="输入选项后按回车" class="options" />
          </div>
          <el-empty v-if="!draft.fields.length" description="尚未添加自定义字段" :image-size="64" />
          <el-button :disabled="draft.fields.length >= 30" @click="addField">添加字段</el-button>
        </el-tab-pane>
        <el-tab-pane label="节点流程" name="workflow">
          <el-switch v-model="draft.workflow.enabled" active-text="启用节点流转规则" />
          <p class="hint">启用后，需求状态只能沿下方规则流转；回退也需要配置对应方向。角色留空表示所有具有需求编辑权限的成员。历史进入时间从实际流转开始记录。</p>
          <p class="hint">节点进度表示到达该阶段时的流程百分比，回退后采用回退节点的值；不表示实际工作量或测试通过率。留空表示不适用。可按项目流程调整默认值。</p>
          <h3>节点与进入条件</h3>
          <div v-for="node in draft.workflow.nodes" :key="node.status" class="node-row">
            <span>{{ label(node.status) }}</span><el-input v-model="node.label" aria-label="节点名称" maxlength="50" />
            <label class="node-progress">进度 <input v-model.number="node.progress" type="number" min="0" max="100" step="1" :aria-label="`${label(node.status)}节点进度`" :disabled="saving || !ready" placeholder="不适用" /> %</label>
            <el-select v-model="node.required_fields" multiple clearable aria-label="节点必填字段" placeholder="进入此节点前的必填字段"><el-option v-for="field in requiredOptions" :key="field.value" :value="field.value" :label="field.label" /></el-select>
          </div>
          <h3>允许的流转</h3>
          <div v-for="(edge,index) in draft.workflow.transitions" :key="index" class="edge-row">
            <el-select v-model="edge.from" aria-label="流转起点"><el-option v-for="status in statuses" :key="status.value" :value="status.value" :label="status.label" /></el-select>
            <span>→</span><el-select v-model="edge.to" aria-label="流转终点"><el-option v-for="status in statuses" :key="status.value" :value="status.value" :label="status.label" /></el-select>
            <el-select v-model="edge.role_ids" multiple clearable aria-label="允许的角色" placeholder="所有可编辑角色"><el-option v-for="role in roles" :key="role.id" :value="role.id" :label="role.name" /></el-select>
            <el-select v-model="edge.required_fields" multiple clearable aria-label="流转必填字段" placeholder="额外必填字段"><el-option v-for="field in requiredOptions" :key="field.value" :value="field.value" :label="field.label" /></el-select>
            <el-button text type="danger" @click="draft.workflow.transitions.splice(index,1)">移除</el-button>
          </div>
          <el-button :disabled="draft.workflow.transitions.length >= 64" @click="draft.workflow.transitions.push({from:'draft',to:'pending',role_ids:[],required_fields:[]})">添加流转</el-button>
        </el-tab-pane>
      </el-tabs>
      </el-form>
    </template>
    <template #footer><el-button :disabled="saving" @click="close()">取消</el-button><el-button type="primary" :loading="saving" :disabled="loading || !ready" @click="save">保存配置</el-button></template>
  </el-dialog>
</template>

<script setup>
import { useRequirementConfirm } from '../../utils/requirementConfirmation'
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate } from 'vue-router'
import { ElMessage } from 'element-plus'
import { getRequirementSettings, getRequirementMetadata, updateRequirementSettings } from '../../api/requirement'
import { parseRequirementId } from '../../utils/requirementWorkbench'

const confirmRequirement = useRequirementConfirm()

const props = defineProps({ modelValue: Boolean, projectId: [Number,String] })
const emit = defineEmits(['update:modelValue','saved'])
const tab = ref('fields'), loading = ref(false), saving = ref(false), ready = ref(false), error = ref('')
const statuses = ref([]), roles = ref([]), originalKeys = ref([]), version = ref(''), baseline = ref('')
const draft = ref({fields:[], workflow:{enabled:false,nodes:[],transitions:[]}})
const conflict = ref(false)
const lockedFields = new WeakSet(), uiKeys = new WeakMap()
let nextUiKey = 0
let sequence = 0, controller, disposed = false
const kinds = [{value:'text',label:'文本'},{value:'number',label:'数字'},{value:'date',label:'日期'},{value:'select',label:'单选'},{value:'boolean',label:'是 / 否'}]
const dirty = computed(() => ready.value && JSON.stringify(draft.value) !== baseline.value)
const requiredOptions = computed(() => [
  {value:'title',label:'需求名称'}, {value:'description',label:'描述'}, {value:'owner_id',label:'主要负责人'},
  {value:'planned_start_date',label:'计划开始日期'}, {value:'planned_end_date',label:'计划截止日期'},
  {value:'sprint_id',label:'冲刺'}, {value:'assignee_ids',label:'关联人'},
  ...draft.value.fields.filter(field => field.key).map(field => ({value:`custom.${field.key}`,label:field.label || field.key})),
])
const label = value => statuses.value.find(item => item.value === value)?.label || value
function fieldKey(field) { if (!uiKeys.has(field)) uiKeys.set(field, ++nextUiKey); return uiKeys.get(field) }
function renameField(field, value) {
  const previous = field.key
  field.key = value
  for (const rule of [...draft.value.workflow.nodes, ...draft.value.workflow.transitions]) {
    rule.required_fields = rule.required_fields.map(key => key === `custom.${previous}` ? `custom.${value}` : key)
  }
}
function addField() {
  const keys = new Set(draft.value.fields.map(field => field.key)); let index = 1
  while (keys.has(`field_${index}`)) index++
  draft.value.fields.push({key:`field_${index}`,label:'',type:'text',required:false,options:[]})
}
async function removeField(index) {
  if (saving.value) return
  const field = draft.value.fields[index]
  if (!field) return
  if (lockedFields.has(field)) {
    try { await confirmRequirement(`隐藏字段“${field.label}”？历史值会保留。`, '移除字段配置', {confirmButtonText:'移除',cancelButtonText:'取消'}) } catch { return }
  }
  draft.value.fields.splice(index,1)
  if (!draft.value.fields.some(item => item.key === field.key)) {
    for (const rule of [...draft.value.workflow.nodes, ...draft.value.workflow.transitions]) rule.required_fields = rule.required_fields.filter(key => key !== `custom.${field.key}`)
  }
}
async function confirmLeave() {
  if (!props.modelValue) return true
  if (saving.value) return false
  if (!dirty.value) return true
  try { await confirmRequirement('配置尚未保存，确定放弃修改？','未保存配置',{confirmButtonText:'放弃修改',cancelButtonText:'继续编辑'}); return true } catch { return false }
}
async function close(done) { if (await confirmLeave()) { emit('update:modelValue',false); if (typeof done === 'function') done() } }
async function load() {
  const requestId = ++sequence; controller?.abort(); ready.value = false; error.value = ''; conflict.value = false; loading.value = false
  const projectId = parseRequirementId(props.projectId)
  if (!props.modelValue || !projectId || disposed) return
  loading.value = true; controller = new AbortController()
  try {
    const [settings, metadata] = await Promise.all([getRequirementSettings({project_id:projectId},{signal:controller.signal,silentError:true}),getRequirementMetadata({project_id:projectId},{signal:controller.signal,silentError:true})])
    if (requestId !== sequence) return
    statuses.value = metadata.data.statuses; roles.value = settings.data.roles; version.value = settings.data.version
    const workflow = settings.data.workflow || {}
    draft.value = {fields:settings.data.fields || [],workflow:{enabled:!!workflow.enabled,nodes:statuses.value.map(status => workflow.nodes?.find(node => node.status === status.value) || {status:status.value,label:status.label,progress:settings.data.default_node_progress?.[status.value] ?? null,required_fields:[]}),transitions:workflow.transitions || []}}
    originalKeys.value = draft.value.fields.map(field => field.key); draft.value.fields.forEach(field => lockedFields.add(field)); baseline.value = JSON.stringify(draft.value); ready.value = true
  } catch (failure) { if (requestId === sequence) error.value = failure.response?.data?.message || '配置加载失败，请关闭后重试' }
  finally { if (requestId === sequence) loading.value = false }
}
async function save() {
  if (saving.value || !ready.value || !props.modelValue || disposed) return
  const projectId = parseRequirementId(props.projectId)
  if (!projectId) return
  const submitted = JSON.parse(JSON.stringify(draft.value))
  for (const node of submitted.workflow.nodes) {
    if (node.progress === '' || node.progress === undefined) node.progress = null
    if (node.progress !== null && (!Number.isInteger(node.progress) || node.progress < 0 || node.progress > 100)) {
      error.value = `${label(node.status)}节点进度须为 0–100 的整数，或留空表示不适用`
      return
    }
  }
  const requestId = sequence; saving.value = true; error.value = ''; conflict.value = false
  try {
    await updateRequirementSettings({project_id:projectId,version:version.value,...submitted},{silentError:true})
    if (requestId !== sequence || disposed) return
    baseline.value = JSON.stringify(submitted); emit('saved'); emit('update:modelValue',false); ElMessage.success('字段与节点流程已保存')
  } catch (failure) { if (requestId === sequence) { conflict.value = [409,428].includes(failure.response?.status); error.value = failure.response?.data?.message || '保存失败，修改已保留' } }
  finally { if (requestId === sequence) saving.value = false }
}
async function reloadLatest() {
  if (saving.value) return
  try { await confirmRequirement('重新加载会放弃当前配置草稿，请先保留需要的内容。', '加载最新配置', {confirmButtonText:'放弃草稿并加载',cancelButtonText:'继续编辑'}); await load() } catch { /* Keep the draft. */ }
}
function beforeUnload(event) { if (props.modelValue && (dirty.value || saving.value)) { event.preventDefault(); event.returnValue = '' } }
watch(() => [props.modelValue,props.projectId], load, {immediate:true})
onBeforeRouteLeave(confirmLeave)
onBeforeRouteUpdate(to => Number(to.params.projectId) === Number(props.projectId) ? true : confirmLeave())
window.addEventListener('beforeunload',beforeUnload)
onBeforeUnmount(() => { disposed = true; sequence++; controller?.abort(); window.removeEventListener('beforeunload',beforeUnload) })
</script>

<style scoped>
.hint{color:var(--el-text-color-regular);font-size:13px;line-height:1.7}.field-row,.node-row,.edge-row{display:grid;gap:10px;align-items:center;margin:12px 0}.field-row{grid-template-columns:1fr 1fr 110px 60px 56px}.options{grid-column:1/-1}.node-row{grid-template-columns:75px 140px 155px 1fr}.node-progress{display:flex;gap:5px;align-items:center;font-size:12px;color:var(--el-text-color-regular)}.node-progress input{min-width:0;width:68px;padding:7px 5px;border:1px solid var(--el-border-color);border-radius:4px;color:var(--el-text-color-primary);background:var(--el-bg-color)}.edge-row{grid-template-columns:110px 15px 110px 1fr 1fr 50px}h3{font-size:14px;margin:24px 0 10px}@media(max-width:700px){.field-row,.node-row,.edge-row{grid-template-columns:1fr 1fr}.field-row .options{grid-column:1/-1}}
</style>
