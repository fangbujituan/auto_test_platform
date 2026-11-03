<template>
  <MainLayout :show-project-switcher="false">
    <section class="evaluation-list" aria-labelledby="evaluation-title">
      <div class="list-heading">
        <h2 id="evaluation-title">{{ typeConfig.label }} 测评</h2>
        <el-button type="primary" @click="showCreate = true">新建测评</el-button>
      </div>

      <form class="search-bar" @submit.prevent="handleSearch">
        <el-input v-model="searchInput" class="search-input" maxlength="200" clearable aria-label="搜索测评名称、测评对象或对象值" placeholder="搜索测评名称、测评对象或对象值" />
        <div class="search-actions">
          <el-button type="primary" native-type="submit">搜索</el-button>
          <el-button @click="handleReset">重置</el-button>
          <el-button :loading="loading" @click="loadList()">刷新</el-button>
        </div>
      </form>

      <el-alert v-if="loadError" :title="loadError" type="error" :closable="false" show-icon />
      <div class="table-container">
        <el-table v-loading="loading" :data="evaluations" row-key="id" height="100%" class="evaluation-table">
          <el-table-column prop="name" label="测评名称" min-width="220" show-overflow-tooltip>
            <template #default="{ row }">
              <div class="evaluation-name"><span>{{ row.name }}</span><el-tag v-if="row.isDemo" type="info" size="small">演示</el-tag></div>
            </template>
          </el-table-column>
          <el-table-column prop="objectType" label="测评对象" min-width="100" show-overflow-tooltip />
          <el-table-column prop="objectValue" label="对象值" min-width="240" show-overflow-tooltip />
          <el-table-column label="执行状态" width="110">
            <template #default="{ row }"><el-tag :type="statusTypes[row.status] || 'info'" size="small">{{ evaluationStatus(row) }}</el-tag></template>
          </el-table-column>
          <el-table-column label="创建人" min-width="100" show-overflow-tooltip>
            <template #default="{ row }">{{ row.createdBy || '—' }}</template>
          </el-table-column>
          <el-table-column label="创建时间" min-width="180" show-overflow-tooltip>
            <template #default="{ row }">{{ formatDateTime(row.createdAt) }}</template>
          </el-table-column>
          <el-table-column label="操作" width="170" fixed="right">
            <template #default="{ row }">
              <el-button type="primary" link @click="viewEvaluation(row)">测评详情</el-button>
              <el-tooltip :disabled="!isActiveEvaluation(row)" content="请先取消执行，再删除测评">
                <span>
                  <el-button type="danger" link :loading="deletingId === row.id" :disabled="deletingId !== null || isActiveEvaluation(row)" @click="removeEvaluation(row)">删除</el-button>
                </span>
              </el-tooltip>
            </template>
          </el-table-column>
          <template #empty><el-empty :description="emptyDescription" :image-size="90" /></template>
        </el-table>
      </div>
      <div class="pagination-container">
        <el-config-provider :locale="zhCn">
          <el-pagination background :current-page="currentPage" :page-size="pageSize" :page-sizes="PAGE_SIZES" :total="total" layout="total, sizes, prev, pager, next" :pager-count="5" @update:current-page="handlePageChange" @update:page-size="handlePageSizeChange" />
        </el-config-provider>
      </div>
      <CreateEvaluationDialog v-model="showCreate" :type="evaluationType" @created="handleCreated" />
    </section>
  </MainLayout>
</template>

<script setup>
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import zhCn from 'element-plus/es/locale/lang/zh-cn'
import MainLayout from '../components/MainLayout.vue'
import CreateEvaluationDialog from '../components/evaluation/CreateEvaluationDialog.vue'
import { deleteEvaluation, getEvaluations } from '../api/evaluation'
import { errorMessage, evaluationStatus, evaluationTypes, formatDateTime, isActiveEvaluation, positiveInteger, queryText, statusTypes } from '../utils/evaluation'

const PAGE_SIZES = [10, 20, 50]
const route = useRoute()
const router = useRouter()
const evaluations = ref([])
const total = ref(0)
const searchInput = ref('')
const deletingId = ref(null)
const loading = ref(false)
const loadError = ref('')
const showCreate = ref(false)
const evaluationType = computed(() => route.meta.evaluationType || 'skill')
const typeConfig = computed(() => evaluationTypes[evaluationType.value])
const keyword = computed(() => queryText(route.query.keyword))
const currentPage = computed(() => positiveInteger(route.query.page, 1))
const pageSize = computed(() => {
  const size = positiveInteger(route.query.pageSize, 10)
  return PAGE_SIZES.includes(size) ? size : 10
})
const emptyDescription = computed(() => loadError.value ? '测评数据暂时不可用' : keyword.value ? '未找到匹配的测评' : `暂无 ${typeConfig.value.label} 测评`)
let controller
let timer
let requestId = 0
let disposed = false

function clearRefresh() { window.clearTimeout(timer) }
function scheduleRefresh() {
  clearRefresh()
  if (!disposed && evaluations.value.some(isActiveEvaluation)) {
    timer = window.setTimeout(() => {
      if (document.hidden) scheduleRefresh()
      else loadList(false)
    }, 3000)
  }
}

async function loadList(showLoading = true) {
  if (disposed || route.name !== typeConfig.value.routeName) return
  clearRefresh()
  controller?.abort()
  controller = new AbortController()
  const current = ++requestId
  loading.value = showLoading
  loadError.value = ''
  try {
    const response = await getEvaluations({ type: evaluationType.value, keyword: keyword.value, page: currentPage.value, page_size: pageSize.value }, controller.signal)
    if (disposed || current !== requestId) return
    evaluations.value = response.data || []
    total.value = response.total || 0
    const maxPage = Math.max(1, Math.ceil(total.value / pageSize.value))
    if (currentPage.value > maxPage) {
      router.replace({ name: typeConfig.value.routeName, query: listQuery(keyword.value, maxPage) })
      return
    }
    scheduleRefresh()
  } catch (error) {
    if (disposed || current !== requestId || error.code === 'ERR_CANCELED') return
    loadError.value = errorMessage(error, '加载测评列表失败，请重试')
  } finally {
    if (!disposed && current === requestId) loading.value = false
  }
}

function listQuery(nextKeyword = keyword.value, page = currentPage.value, size = pageSize.value) {
  const query = { page: String(page), pageSize: String(size) }
  if (nextKeyword) query.keyword = nextKeyword
  return query
}

watch([evaluationType, keyword, currentPage, pageSize], () => {
  searchInput.value = keyword.value
  evaluations.value = []
  total.value = 0
  showCreate.value = false
  loadList()
}, { immediate: true })

function handleSearch() {
  const search = searchInput.value.trim()
  if (search === keyword.value && currentPage.value === 1) loadList()
  else router.push({ name: typeConfig.value.routeName, query: listQuery(search, 1) })
}
function handleReset() {
  searchInput.value = ''
  if (!keyword.value && currentPage.value === 1) loadList()
  else router.push({ name: typeConfig.value.routeName, query: listQuery('', 1) })
}
function handlePageChange(page) {
  if (page !== currentPage.value) router.push({ name: typeConfig.value.routeName, query: listQuery(keyword.value, page) })
}
function handlePageSizeChange(size) {
  if (PAGE_SIZES.includes(size) && size !== pageSize.value) router.push({ name: typeConfig.value.routeName, query: listQuery(keyword.value, 1, size) })
}
function viewEvaluation(evaluation) {
  router.push({ name: `${typeConfig.value.routeName}Detail`, params: { evaluationId: evaluation.id }, query: listQuery() })
}
function handleCreated(evaluation, type) {
  if (type === evaluationType.value) viewEvaluation(evaluation)
}

async function removeEvaluation(evaluation) {
  if (deletingId.value !== null || isActiveEvaluation(evaluation)) return
  deletingId.value = evaluation.id
  const type = evaluationType.value
  try {
    await ElMessageBox.confirm(`确定删除${evaluation.isDemo ? '演示测评' : '测评'}“${evaluation.name}”吗？`, evaluation.isDemo ? '删除演示数据' : '删除测评', { confirmButtonText: '删除', cancelButtonText: '取消', type: 'warning' })
    if (disposed || type !== evaluationType.value) return
    await deleteEvaluation(evaluation.id)
    if (disposed || type !== evaluationType.value) return
    ElMessage.success('测评已删除')
    await loadList()
  } catch (error) {
    if (error !== 'cancel' && error !== 'close' && !disposed) ElMessage.error(errorMessage(error, '删除失败，请重试'))
  } finally {
    if (!disposed) deletingId.value = null
  }
}

onBeforeUnmount(() => { disposed = true; requestId++; controller?.abort(); clearRefresh() })
</script>

<style scoped>
.evaluation-list { flex: 1; min-height: 0; min-width: 0; display: flex; flex-direction: column; gap: 20px; padding: 24px; color: var(--el-text-color-primary); }
.list-heading { display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-shrink: 0; }
.list-heading h2 { margin: 0; font-size: 20px; font-weight: 600; }
.search-bar { display: flex; flex-shrink: 0; flex-wrap: wrap; align-items: center; gap: 12px; }
.search-input { width: 360px; max-width: 100%; }
.search-actions { display: flex; align-items: center; }
.evaluation-list > .el-alert { flex-shrink: 0; }
.table-container { flex: 1; min-height: 180px; min-width: 0; overflow: hidden; border: 1px solid var(--el-border-color-lighter); border-radius: 4px; background: var(--el-bg-color); }
.evaluation-table { width: 100%; }
.evaluation-name { display: flex; align-items: center; gap: 8px; min-width: 0; }
.evaluation-name > span:first-child { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.evaluation-name > .el-tag { flex-shrink: 0; }
.pagination-container { display: flex; flex-shrink: 0; justify-content: flex-end; overflow-x: auto; padding-bottom: 2px; }
@media (max-width: 600px) { .evaluation-list { gap: 16px; padding: 16px; } .search-input { width: 100%; } .pagination-container { justify-content: flex-start; } }
</style>
