<template>
  <MainLayout :show-project-switcher="false">
    <main class="files-page">
      <header class="files-header">
        <div><div class="eyebrow">WORKSPACE / FILES</div><h1>文件中心</h1><p>统一管理个人与项目文件，查看使用情况和保留期限。</p></div>
        <div class="scope-controls">
          <el-select :model-value="selectedScope" :loading="projectsLoading" aria-label="文件所属空间" data-file-scope @update:model-value="changeScope">
            <el-option label="我的文件" value="personal" />
            <el-option v-for="project in projects" :key="project.id" :label="project.name" :value="String(project.id)" />
          </el-select>
          <el-button :loading="loading" :disabled="invalidScope" @click="loadScope">刷新</el-button>
        </div>
      </header>
      <el-alert v-if="projectsError" :title="projectsError" type="error" :closable="false" class="notice" />
      <el-alert v-if="invalidScope" title="项目不存在或无访问权限，请选择其他空间。" type="warning" :closable="false" />
      <template v-else>
        <el-alert v-if="error" :title="error" type="error" :closable="false" class="notice" data-file-error />
        <section class="upload-panel" aria-label="上传文件">
          <div class="upload-description"><h2>上传文件</h2><p v-if="attachmentPolicy">支持 {{ allowedText }} · 单文件不超过 {{ formatFileSize(attachmentPolicy.maxBytes) }}</p><p v-else>{{ loading ? '正在加载上传策略…' : '上传策略尚不可用' }}</p><p v-if="policy && !policy.permissions?.upload">当前空间没有上传权限，请联系项目管理员。</p></div>
          <div class="upload-controls"><input ref="fileInput" type="file" :accept="accept" :disabled="!canUpload || uploading" aria-label="选择上传文件" @change="selectUpload" /><el-button type="primary" :loading="uploading" :disabled="!selectedFile || !canUpload" data-upload-file @click="submitUpload">上传</el-button><el-button v-if="uploading" data-cancel-upload @click="cancelUpload">取消上传</el-button></div>
          <el-progress v-if="uploading" :percentage="progress" :stroke-width="6" />
          <el-alert v-if="uploadError" :title="uploadError" type="error" :closable="false" />
          <p class="retention-note">临时文件到期后不可使用，并按部署的清理任务回收；已被引用的文件不能移入回收站。</p>
        </section>
        <section class="file-list" aria-label="文件列表">
          <div class="list-toolbar"><el-radio-group :model-value="status" aria-label="文件状态" @update:model-value="changeStatus"><el-radio-button value="ready">可用文件</el-radio-button><el-radio-button value="trashed">回收站</el-radio-button></el-radio-group><span>{{ total }} 个文件</span></div>
          <el-table v-loading="loading" :data="files" empty-text="当前空间暂无文件">
            <el-table-column label="文件名" min-width="230"><template #default="{ row }"><strong class="file-name">{{ row.name }}</strong><div class="file-meta">{{ purposeLabel(row.purpose) }} · {{ row.contentType || '未知类型' }}</div></template></el-table-column>
            <el-table-column label="大小" width="110"><template #default="{ row }">{{ formatFileSize(row.size) }}</template></el-table-column>
            <el-table-column label="创建时间" width="175"><template #default="{ row }">{{ dateText(row.createdAt) }}</template></el-table-column>
            <el-table-column label="保留期限" min-width="175"><template #default="{ row }"><span>{{ status === 'trashed' ? '以回收站保留策略为准' : row.expiresAt ? dateText(row.expiresAt) : '长期保留' }}</span><div v-if="row.referenceCount" class="file-meta">{{ row.referenceCount }} 处业务引用</div></template></el-table-column>
            <el-table-column label="操作" width="175" fixed="right"><template #default="{ row }"><template v-if="status === 'ready'"><el-button link type="primary" :disabled="!!busyId" @click="download(row)">下载</el-button><el-button link type="danger" :disabled="!!busyId || row.referenceCount > 0" :title="row.referenceCount > 0 ? '文件正在被业务引用' : '移入回收站'" @click="trash(row)">删除</el-button></template><el-button v-else link type="primary" :disabled="!!busyId" @click="restore(row)">恢复</el-button></template></el-table-column>
          </el-table>
          <el-pagination v-if="total > pageSize" :current-page="page" :page-size="pageSize" :total="total" layout="prev, pager, next" @current-change="changePage" />
        </section>
      </template>
    </main>
  </MainLayout>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import MainLayout from '../components/MainLayout.vue'
import { getProjects } from '../api/project'
import { downloadFile, getFilePolicy, getFiles, restoreFile, saveFileBlob, trashFile } from '../api/files'
import { useFileUpload } from '../composables/useFileUpload'
import { fileError, formatFileSize, isFileCanceled } from '../utils/files'
import { dateText } from '../utils/skillEvaluation'

const route = useRoute(); const router = useRouter()
const projects = ref([]); const projectsLoading = ref(true); const projectsError = ref('')
const selectedScope = computed(() => String(route.query.project_id || 'personal'))
const projectId = computed(() => selectedScope.value === 'personal' ? undefined : selectedScope.value)
const invalidScope = computed(() => !!projectId.value && !projectsLoading.value && !projects.value.some(project => String(project.id) === projectId.value))
const files = ref([]); const total = ref(0); const page = ref(1); const pageSize = 30; const status = ref('ready')
const policy = ref(null); const loading = ref(false); const error = ref(''); const busyId = ref(null)
const attachmentPolicy = computed(() => policy.value?.purposes?.attachment)
const canUpload = computed(() => policy.value?.permissions?.upload === true && !!attachmentPolicy.value)
const accept = computed(() => (attachmentPolicy.value?.extensions || []).map(extension => `.${String(extension).replace(/^\./, '')}`).join(','))
const allowedText = computed(() => accept.value.split(',').join('、') || '服务端允许的格式')
const fileInput = ref(null); const uploading = ref(false); const uploadError = ref('')
const transfer = useFileUpload('attachment', () => projectId.value, () => attachmentPolicy.value || {})
const { file: selectedFile, progress } = transfer
let disposed = false; let epoch = 0; let listRevision = 0; let uploadRevision = 0
let scopeController; let listController; let uploadController; let actionController
const current = ticket => !disposed && ticket === epoch

function resetScope() {
  epoch++; listRevision++; uploadRevision++
  scopeController?.abort(); listController?.abort(); uploadController?.abort(); actionController?.abort()
  files.value = []; total.value = 0; page.value = 1; status.value = 'ready'; policy.value = null
  error.value = ''; uploadError.value = ''; loading.value = false; uploading.value = false; busyId.value = null
  transfer.select(null); if (fileInput.value) fileInput.value.value = ''
}
function changeScope(value) { router.push({ name: 'Files', query: value === 'personal' ? {} : { project_id: value } }) }
async function loadScope() {
  resetScope()
  if (invalidScope.value || (projectId.value && projectsLoading.value) || disposed) return
  const ticket = epoch; scopeController = new AbortController(); loading.value = true
  try {
    const response = await getFilePolicy(projectId.value, scopeController.signal)
    if (!current(ticket)) return
    policy.value = response.data
    if (!policy.value?.permissions?.read) { error.value = '没有当前空间的文件读取权限，请联系管理员。'; return }
    await loadFiles()
  } catch (reason) { if (current(ticket) && !isFileCanceled(reason)) error.value = fileError(reason, '加载文件策略失败') }
  finally { if (current(ticket)) loading.value = false }
}
async function loadFiles() {
  if (!policy.value?.permissions?.read || disposed) return
  const ticket = epoch; const revision = ++listRevision; listController?.abort(); listController = new AbortController(); loading.value = true; error.value = ''
  files.value = []
  try {
    const response = await getFiles(projectId.value, { status: status.value, page: page.value, page_size: pageSize }, listController.signal)
    if (!current(ticket) || revision !== listRevision) return
    files.value = Array.isArray(response.data) ? response.data : []; total.value = response.total ?? 0
    if (!files.value.length && total.value > 0 && page.value > Math.ceil(total.value / pageSize)) { page.value = Math.ceil(total.value / pageSize); await loadFiles() }
  } catch (reason) {
    if (current(ticket) && revision === listRevision && !isFileCanceled(reason)) {
      error.value = fileError(reason); total.value = 0
      if (reason.response?.status === 403) { policy.value = null; cancelUpload(); transfer.select(null) }
    }
  } finally { if (current(ticket) && revision === listRevision) loading.value = false }
}
function changePage(value) { page.value = value; loadFiles() }
function changeStatus(value) { status.value = value; page.value = 1; loadFiles() }
function cancelUpload() { uploadRevision++; uploadController?.abort(); uploading.value = false }
function selectUpload(event) { cancelUpload(); transfer.select(event.target.files?.[0]); uploadError.value = '' }
async function submitUpload() {
  if (uploading.value || !canUpload.value) return
  const ticket = epoch; const revision = ++uploadRevision; uploadController = new AbortController(); uploading.value = true; uploadError.value = ''
  try {
    await transfer.ensureUploaded(uploadController.signal)
    if (!current(ticket) || revision !== uploadRevision) return
    transfer.select(null); if (fileInput.value) fileInput.value.value = ''
    ElMessage.success('上传成功'); page.value = 1; status.value = 'ready'; await loadFiles()
  } catch (reason) { if (current(ticket) && revision === uploadRevision && !isFileCanceled(reason)) uploadError.value = fileError(reason) }
  finally { if (current(ticket) && revision === uploadRevision) uploading.value = false }
}
async function runAction(row, action) {
  if (!row?.id || busyId.value) return
  const ticket = epoch; actionController = new AbortController(); busyId.value = row.id; error.value = ''
  try { await action(actionController.signal, ticket) }
  catch (reason) { if (current(ticket) && !isFileCanceled(reason)) error.value = fileError(reason) }
  finally { if (current(ticket)) busyId.value = null }
}
function download(row) { return runAction(row, async (signal, ticket) => { const blob = await downloadFile(row.id, signal); if (current(ticket)) saveFileBlob(blob, row.name) }) }
function trash(row) {
  if (row.referenceCount > 0) return
  return runAction(row, async (signal, ticket) => { await trashFile(row.id, signal); if (current(ticket)) { ElMessage.success('已移入回收站'); await loadFiles() } })
}
function restore(row) { return runAction(row, async (signal, ticket) => { await restoreFile(row.id, signal); if (current(ticket)) { ElMessage.success('文件已恢复'); await loadFiles() } }) }
function purposeLabel(value) { return ({ attachment: '通用附件', skill_package: 'Skill 压缩包', excel_compare: 'Excel 对比' })[value] || value }

watch(selectedScope, loadScope, { flush: 'sync' })
onMounted(async () => {
  try { const response = await getProjects(); if (!disposed) projects.value = response.data || [] }
  catch (reason) { if (!disposed) projectsError.value = fileError(reason, '加载项目列表失败') }
  finally { if (!disposed) { projectsLoading.value = false; loadScope() } }
})
onBeforeUnmount(() => { disposed = true; resetScope() })
</script>

<style scoped>
.files-page { flex: 1; min-height: 0; width: 100%; overflow-y: auto; max-width: 1500px; margin: 0 auto; padding: 32px; color: var(--el-text-color-primary); }
.files-header { display: flex; align-items: center; justify-content: space-between; gap: 24px; margin-bottom: 28px; }
.eyebrow { color: var(--el-text-color-secondary); font-size: 11px; letter-spacing: 1.5px; }
h1 { font-size: 26px; margin: 8px 0; }h2 { font-size: 16px; margin: 0 0 8px; }
.files-header p, .upload-description p, .retention-note { color: var(--el-text-color-secondary); font-size: 12px; line-height: 1.7; margin: 4px 0; }
.scope-controls, .upload-controls { display: flex; gap: 12px; align-items: center; }.scope-controls .el-select { width: 240px; }
.upload-panel, .file-list { background: var(--el-bg-color); border: 1px solid var(--el-border-color-lighter); border-radius: 8px; padding: 22px; margin-bottom: 20px; }
.upload-controls { margin: 16px 0; flex-wrap: wrap; }.upload-controls input { max-width: 100%; font-size: 13px; }.upload-panel .el-progress { max-width: 520px; margin: 12px 0; }
.notice { margin-bottom: 18px; }.list-toolbar { display: flex; justify-content: space-between; align-items: center; margin-bottom: 18px; }.list-toolbar>span, .file-meta { color: var(--el-text-color-secondary); font-size: 12px; }.file-meta { margin-top: 4px; }.file-name { font-weight: 500; overflow-wrap: anywhere; }.el-pagination { margin-top: 20px; justify-content: flex-end; }
@media(max-width: 760px) { .files-page { padding: 20px 16px; }.files-header { align-items: flex-start; flex-direction: column; }.scope-controls { width: 100%; }.scope-controls .el-select { flex: 1; width: auto; }.upload-panel, .file-list { padding: 16px; } }
</style>
