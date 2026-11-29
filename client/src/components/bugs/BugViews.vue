<template>
  <div class="saved-views">
    <el-icon><Collection /></el-icon><span class="views-label">视图</span>
    <el-select :model-value="selectedId || ''" :disabled="saving" filterable clearable placeholder="默认视图" aria-label="选择缺陷视图" @change="selectView"><el-option v-for="view in views" :key="view.id" :value="view.id" :label="`${view.name}${view.visibility === 'project' ? ' · 项目共享' : ''}`" /></el-select>
    <el-button link type="primary" :disabled="!available" @click="openSave">另存为视图</el-button>
    <el-dropdown v-if="selected" @command="command">
      <el-button text :icon="MoreFilled" aria-label="视图操作" />
      <template #dropdown>
        <el-dropdown-menu>
          <el-dropdown-item command="share">复制视图链接</el-dropdown-item>
          <el-dropdown-item v-if="editable" :disabled="!available || saving" command="update">更新当前视图</el-dropdown-item>
          <el-dropdown-item v-if="editable" :disabled="saving" command="delete" divided>删除视图</el-dropdown-item>
        </el-dropdown-menu>
      </template>
    </el-dropdown>
    <span v-if="loading" class="views-hint">加载中…</span><span v-if="error" class="views-error" role="alert">{{ error }} <el-button link @click="load">刷新视图</el-button></span>
    <el-dialog v-model="visible" title="保存缺陷视图" width="460px" :close-on-click-modal="false" :close-on-press-escape="!saving" :show-close="!saving" append-to-body>
      <el-form label-position="top"><el-form-item label="视图名称" required><el-input v-model="name" maxlength="100" show-word-limit placeholder="例如：本周待验证" :disabled="saving" @keyup.enter="save" /></el-form-item><el-form-item label="可见范围"><el-radio-group v-model="visibility" :disabled="saving"><el-radio value="personal">仅自己</el-radio><el-radio v-if="canShare" value="project">项目内共享</el-radio></el-radio-group></el-form-item></el-form>
      <p class="save-hint">保存当前范围、筛选、排序、分组、展示方式与显示列。打开视图仍需具备项目访问权限。</p><el-alert v-if="saveError" :title="saveError" type="error" :closable="false" />
      <template #footer><el-button :disabled="saving" @click="visible=false">取消</el-button><el-button type="primary" :loading="saving" @click="save">保存视图</el-button></template>
    </el-dialog>
  </div>
</template>
<script setup>
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { Collection, MoreFilled } from '@element-plus/icons-vue'
import { getBugViews, createBugView, updateBugView, deleteBugView } from '../../api/bug'
import { useRequirementConfirm } from '../../utils/requirementConfirmation'
const props = defineProps({projectId:Number,userId:Number,selectedId:Number,config:{type:Object,default:()=>({})},canShare:Boolean,available:Boolean})
const emit = defineEmits(['apply','clear'])
const route = useRoute(), router = useRouter(), confirm = useRequirementConfirm()
const views = ref([]), loading = ref(false), error = ref(''), visible = ref(false), saving = ref(false), name = ref(''), visibility = ref('personal'), saveError = ref('')
const selected = computed(() => views.value.find(view => view.id === props.selectedId))
const editable = computed(() => selected.value?.permissions?.edit ?? selected.value?.can_edit ?? (selected.value?.owner_id === props.userId))
let generation = 0, sequence = 0, disposed = false, saveConfig = null
const message = error => error.response?.data?.message || error.message || '操作失败，请重试'
const validContext = () => [props.projectId,props.userId].every(id => Number.isSafeInteger(id) && id > 0)
const active = current => !disposed && current === generation
const snapshot = value => JSON.parse(JSON.stringify(value))
async function load() {
  if (!validContext()) return false
  const current = generation, request = ++sequence
  loading.value = true; error.value = ''
  try {
    const response = await getBugViews(props.projectId, {}, {silentError:true})
    if (!active(current) || request !== sequence) return false
    const items = Array.isArray(response.data) ? response.data : response.data?.items
    if (!Array.isArray(items)) throw new Error('视图列表响应无效')
    views.value = items
    return true
  } catch (failure) { if (active(current) && request === sequence) error.value = message(failure); return false }
  finally { if (active(current) && request === sequence) loading.value = false }
}
function selectView(id) {
  if (saving.value || !validContext()) return
  const view = views.value.find(view => view.id === id)
  if (view) emit('apply', snapshot(view))
  else if (!id) emit('clear')
}
function openSave() {
  if (!props.available || saving.value || !validContext()) return
  saveConfig = snapshot(props.config)
  name.value = ''; visibility.value = 'personal'; saveError.value = ''; visible.value = true
}
async function save() {
  if (saving.value || !visible.value || !props.available || !validContext()) return false
  if (!name.value.trim() || Array.from(name.value.trim()).length > 100) { saveError.value = '请输入 1–100 字的视图名称'; return false }
  if (!['personal','project'].includes(visibility.value) || (visibility.value === 'project' && !props.canShare)) { saveError.value = '当前权限不能创建项目共享视图'; return false }
  const current = generation, project = props.projectId, selection = props.selectedId, configKey = JSON.stringify(props.config)
  const payload = { name:name.value.trim(), visibility:visibility.value, config:snapshot(saveConfig || props.config) }
  saving.value = true; saveError.value = ''
  try {
    const response = await createBugView(project, payload, {silentError:true})
    if (!active(current)) return false
    if (!response.data?.id) throw new Error('保存结果无效，请刷新视图列表确认')
    visible.value = false
    views.value = [response.data, ...views.value.filter(view => view.id !== response.data.id)]
    await load()
    if (!active(current) || props.selectedId !== selection || JSON.stringify(props.config) !== configKey) return true
    emit('apply', snapshot(response.data))
    ElMessage.success('视图已保存')
    return true
  } catch (failure) { if (active(current)) saveError.value = message(failure); return false }
  finally { if (active(current)) saving.value = false }
}
async function command(action) {
  const view = selected.value
  if (!view || saving.value || !validContext() || !['share','update','delete'].includes(action)) return
  if (action !== 'share' && (!editable.value || (action === 'update' && !props.available))) return
  const current = generation, project = props.projectId, selection = view.id, config = snapshot(props.config)
  const stillSelected = () => active(current) && props.selectedId === selection
  try {
    if (action === 'share') {
      const url = router.resolve({path:route.path,query:{projectName:route.query.projectName,view_id:String(view.id)}}).href
      await navigator.clipboard.writeText(new URL(url,window.location.origin).href)
      if (stillSelected()) ElMessage.success('视图链接已复制')
      return
    }
    await confirm(action === 'delete' ? `删除视图「${view.name}」？缺陷记录会保留。` : `用当前条件更新「${view.name}」？`, '管理缺陷视图', {confirmButtonText:action === 'delete' ? '删除' : '更新',cancelButtonText:'取消',type:'warning'})
    if (!stillSelected() || !editable.value || (action === 'update' && !props.available)) return
    saving.value = true
    if (action === 'delete') {
      await deleteBugView(project,view.id,view.revision,{silentError:true})
      if (!active(current)) return
      views.value = views.value.filter(item => item.id !== view.id)
      if (stillSelected()) emit('clear')
    } else {
      const response = await updateBugView(project,view.id,{revision:view.revision,config},{silentError:true})
      if (!active(current)) return
      if (stillSelected() && JSON.stringify(props.config) === JSON.stringify(config)) emit('apply',snapshot(response.data))
    }
    if (active(current)) await load()
  } catch (failure) { if (failure !== 'cancel' && failure !== 'close' && active(current)) error.value = message(failure) }
  finally { if (active(current)) saving.value = false }
}
watch(() => [props.projectId,props.userId], () => {
  generation++; sequence++; views.value = []; error.value = ''; visible.value = false; saving.value = false; loading.value = false; saveError.value = ''; saveConfig = null
  load()
}, {immediate:true,flush:'sync'})
onBeforeUnmount(() => { disposed = true; generation++; sequence++ })
defineExpose({load,views})
</script>
<style scoped>
.saved-views{display:flex;align-items:center;gap:10px;padding:14px 22px;border-bottom:1px solid var(--el-border-color-lighter);flex-wrap:wrap;min-height:32px}.saved-views>.el-icon{color:var(--el-text-color-secondary)}.views-label{font-size:13px;color:var(--el-text-color-secondary)}.saved-views>.el-select{width:220px}.views-hint,.save-hint{color:var(--el-text-color-secondary);font-size:12px;line-height:1.7}.views-error{font-size:12px;color:var(--el-color-danger)}
</style>
