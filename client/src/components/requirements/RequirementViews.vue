<template>
  <div class="saved-views">
    <div class="view-controls">
      <el-select :model-value="selectedId || undefined" :loading="loading" clearable placeholder="当前查询（未保存）" aria-label="保存的需求视图" @change="selectView">
        <el-option-group v-for="section in sections" :key="section.value" :label="section.label"><el-option v-for="view in views.filter(item => item.visibility === section.value)" :key="view.id" :label="view.name" :value="view.id" /></el-option-group>
      </el-select>
      <el-tag v-if="active" :type="active.visibility === 'project' ? 'primary' : 'info'" effect="plain">{{ active.visibility === 'project' ? '项目共享' : '个人视图' }}</el-tag>
      <span v-if="active && dirty" class="draft-label" role="status">有未保存的视图修改</span>
      <el-button v-if="active?.can_edit && dirty" size="small" :loading="saving" :disabled="active.visibility === 'project' && currentConfig.scope === 'recent'" @click="saveCurrent">保存</el-button>
      <el-button size="small" @click="openSaveAs">{{ active ? '另存为' : '保存视图' }}</el-button>
      <el-button v-if="active && dirty" size="small" @click="restore">恢复</el-button>
      <el-button v-if="active?.visibility === 'project'" size="small" @click="copyLink">复制共享链接</el-button>
      <el-dropdown v-if="active?.can_edit" @command="manage"><el-button size="small">管理视图</el-button><template #dropdown><el-dropdown-menu><el-dropdown-item command="edit">名称与可见范围</el-dropdown-item><el-dropdown-item command="delete" divided>删除视图</el-dropdown-item></el-dropdown-menu></template></el-dropdown>
    </div>
    <p v-if="error" class="view-error" role="alert">{{ error }} <el-button link type="primary" @click="loadViews(false)">重新加载视图</el-button><el-button v-if="selectedId && !active" link @click="emit('apply', null)">取消视图选择</el-button></p>
    <el-dialog v-model="dialogVisible" :title="editing ? '保存视图设置' : '保存为新视图'" width="460px" append-to-body :close-on-click-modal="false" :before-close="closeDialog">
      <el-form label-position="top" @submit.prevent="saveDialog">
        <el-form-item label="视图名称" required><el-input v-model="name" maxlength="100" show-word-limit :disabled="saving" aria-label="视图名称" @keyup.enter="saveDialog" /></el-form-item>
        <el-form-item label="可见范围"><el-radio-group v-model="visibility" :disabled="saving"><el-radio value="personal">仅自己</el-radio><el-radio value="project" :disabled="!canShare || currentConfig.scope === 'recent'">项目成员</el-radio></el-radio-group></el-form-item>
      </el-form>
      <p class="view-help">保存当前范围、筛选、排序、显示设置及分组；不保存分页和滚动位置。</p>
      <p v-if="currentConfig.scope === 'recent'" class="view-help">最近浏览只可保存为个人视图，具体浏览记录仅保留在本设备。</p>
      <p v-else-if="!canShare" class="view-help">创建项目共享视图需要项目管理权限。</p>
      <el-alert v-if="dialogError" :title="dialogError" type="error" :closable="false" />
      <template #footer><el-button :disabled="saving" @click="dialogVisible = false">取消</el-button><el-button type="primary" :loading="saving" @click="saveDialog">{{ editing ? '保存' : '创建视图' }}</el-button></template>
    </el-dialog>
  </div>
</template>
<script setup>
import { useRequirementConfirm } from '../../utils/requirementConfirmation'
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { getRequirementViews, createRequirementView, updateRequirementView, deleteRequirementView } from '../../api/requirement'
import { parseRequirementId, requirementViewSignature } from '../../utils/requirementWorkbench'
const confirmRequirement = useRequirementConfirm()

const props = defineProps({ projectId: Number, userId: Number, selectedId: Number, currentConfig: {type:Object,required:true}, canShare:Boolean })
const emit = defineEmits(['apply'])
const sections = [{value:'personal',label:'我的视图'},{value:'project',label:'项目共享视图'}]
const views = ref([]), loading = ref(false), saving = ref(false), error = ref(''), dialogError = ref(''), dialogVisible = ref(false), editing = ref(false), name = ref(''), visibility = ref('personal')
const active = computed(() => views.value.find(view => view.id === props.selectedId))
const dirty = computed(() => active.value && requirementViewSignature(props.currentConfig) !== requirementViewSignature(active.value.config))
let sequence = 0, disposed = false, appliedId = null
const isActive = () => !disposed && parseRequirementId(props.projectId) && parseRequirementId(props.userId)
async function loadViews(restoreSelected = true) {
  if (!isActive()) return
  const current = ++sequence; loading.value = true; error.value = ''
  try {
    const response = await getRequirementViews({project_id:props.projectId},{silentError:true})
    if (current !== sequence || !isActive()) return
    views.value = response.data.items || response.data || []
    if (props.selectedId && !active.value) error.value = '所选视图不存在或你没有查看权限。'
    else if (restoreSelected && active.value && appliedId !== active.value.id) { appliedId = active.value.id; emit('apply', active.value, {initial:true}) }
  } catch (failure) { if (current === sequence) error.value = failure.response?.data?.message || '视图加载失败，请重试。' }
  finally { if (current === sequence) loading.value = false }
}
function selectView(id) { appliedId = id || null; emit('apply', views.value.find(view => view.id === id) || null) }
function restore() { if (active.value) emit('apply', active.value) }
function openSaveAs() { editing.value = false; name.value = active.value ? `${active.value.name} 副本`.slice(0,100) : ''; visibility.value = 'personal'; dialogError.value = ''; dialogVisible.value = true }
function closeDialog(done) { if (!saving.value) done() }
async function persist(payload, existing = null) {
  if (!isActive() || saving.value) return false
  const current = sequence; saving.value = true; error.value = ''; dialogError.value = ''
  try {
    payload = JSON.parse(JSON.stringify(payload))
    const response = existing ? await updateRequirementView(existing.id,{...payload,version:existing.version},{silentError:true}) : await createRequirementView({...payload,project_id:props.projectId},{silentError:true})
    if (!isActive() || current !== sequence) return false
    const item = response.data
    views.value = [...views.value.filter(view => view.id !== item.id),item]
    appliedId = item.id; dialogVisible.value = false; emit('apply',item); ElMessage.success('视图已保存'); return true
  } catch (failure) { if (current === sequence) { const message = failure.response?.status === 409 ? '视图已被其他成员修改。请重新加载并核对后保存；当前草案已保留。' : failure.response?.data?.message || '保存失败，当前配置已保留。'; error.value = message; dialogError.value = message }; return false }
  finally { if (current === sequence) saving.value = false }
}
function saveCurrent() { if (active.value?.can_edit) return persist({name:active.value.name,visibility:active.value.visibility,config:props.currentConfig},active.value) }
function saveDialog() {
  if (!name.value.trim()) { dialogError.value = '请输入视图名称'; return }
  if (visibility.value === 'project' && (!props.canShare || props.currentConfig.scope === 'recent')) { dialogError.value = '当前视图不能保存为项目共享视图'; return }
  return persist({name:name.value.trim(),visibility:visibility.value,config:props.currentConfig},editing.value ? active.value : null)
}
async function manage(command) {
  if (!active.value?.can_edit || saving.value) return
  if (command === 'edit') { editing.value = true; name.value = active.value.name; visibility.value = active.value.visibility; dialogError.value = ''; dialogVisible.value = true; return }
  const item = active.value, current = sequence
  try { await confirmRequirement(`删除视图「${item.name}」？需求数据不会删除。`,'删除视图',{confirmButtonText:'删除',cancelButtonText:'取消'}); if (!isActive() || current !== sequence) return; await deleteRequirementView(item.id,{project_id:props.projectId,version:item.version},{silentError:true}); if (current !== sequence) return; views.value = views.value.filter(view => view.id !== item.id); appliedId = null; emit('apply',null) } catch (failure) { if (failure?.response && current === sequence) error.value = failure.response.data?.message || '删除视图失败' }
}
async function copyLink() {
  const link = new URL(`/projects/${props.projectId}/requirements`,window.location.origin); link.searchParams.set('view',active.value.id)
  try { await navigator.clipboard.writeText(link.href); ElMessage.success('共享链接已复制') } catch { error.value = '复制失败，请使用浏览器地址栏分享当前视图。' }
}
watch(() => [props.projectId,props.userId], () => { sequence++; views.value = []; appliedId = null; dialogVisible.value = false; saving.value = false; loadViews() },{immediate:true})
watch(() => props.selectedId, id => { if (id && id !== appliedId && active.value) { appliedId = id; emit('apply',active.value,{initial:true}) } })
onBeforeUnmount(() => { disposed = true; sequence++ })
</script>
<style scoped>
.saved-views{padding:12px 20px;border-bottom:1px solid var(--el-border-color-light)}.view-controls{display:flex;align-items:center;gap:8px;flex-wrap:wrap}.view-controls>.el-select{width:240px}.draft-label{font-size:12px;color:var(--el-color-warning)}.view-error{margin:8px 0 0;color:var(--el-color-danger);font-size:12px}.view-help{font-size:12px;color:var(--el-text-color-regular);line-height:1.7;margin:0 0 12px}.view-controls .el-button{margin:0}
</style>
