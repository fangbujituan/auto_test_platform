<template>
  <el-dialog
    :model-value="visible"
    :title="kind === 'case' ? '导入单接口用例' : '导入接口'"
    width="720px"
    append-to-body
    destroy-on-close
    :close-on-click-modal="!submitting"
    :close-on-press-escape="!submitting"
    :show-close="!submitting"
    @update:model-value="(val) => emit('update:visible', val)"
  >
    <div class="import-api-dialog">
      <el-input
        v-model="keyword"
        placeholder="按接口名称 / 路径 / 方法搜索"
        clearable
        size="small"
        spellcheck="false"
        @input="search"
      >
        <template #prefix><el-icon><Search /></el-icon></template>
      </el-input>

      <el-table
        ref="tableRef"
        v-loading="loading"
        :data="apiList"
        height="400"
        size="small"
        row-key="id"
        @selection-change="onSelectionChange"
      >
        <el-table-column type="selection" width="48" :reserve-selection="true" />
        <el-table-column prop="method" label="方法" width="80">
          <template #default="{ row }">
            <el-tag :type="methodTagType(row.method)" size="small">{{ row.method }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="name" label="名称" min-width="180" show-overflow-tooltip />
        <el-table-column prop="path" label="路径" min-width="220" show-overflow-tooltip />
      </el-table>

      <el-pagination v-model:current-page="page" :page-size="30" :total="total" layout="prev, pager, next, total" @current-change="loadApis" />
      <div class="footer-tip">
        已选 <span class="num">{{ selected.length }}</span> 个步骤
      </div>
    </div>

    <template #footer>
      <el-button :disabled="submitting" @click="emit('update:visible', false)">取消</el-button>
      <el-button type="primary" :loading="submitting" :disabled="selected.length === 0" @click="submit">
        导入
      </el-button>
    </template>
  </el-dialog>
</template>

<script setup>
import { ref, watch, onUnmounted } from 'vue'
import { ElMessage } from 'element-plus'
import { Search } from '@element-plus/icons-vue'
import { getAutomationSources } from '../../api/automation'

const props = defineProps({
  visible: { type: Boolean, default: false },
  projectId: { type: [Number, String], required: true },
  kind: { type: String, default: 'api' },
  submitting: { type: Boolean, default: false }
})

const emit = defineEmits(['update:visible', 'confirm'])

const loading = ref(false)
const page = ref(1)
const total = ref(0)
let generation = 0
let timer
onUnmounted(() => { clearTimeout(timer); generation += 1 })
const search = () => { clearTimeout(timer); timer = setTimeout(() => { page.value = 1; loadApis() }, 250) }
const apiList = ref([])
const selected = ref([])
const keyword = ref('')
const tableRef = ref(null)

const onSelectionChange = (rows) => {
  selected.value = rows
}

const loadApis = async () => {
  const version = ++generation
  loading.value = true
  try {
    const res = await getAutomationSources(props.projectId, { kind: props.kind, keyword: keyword.value, page: page.value, per_page: 30 })
    if (version !== generation) return
    total.value = res.total || 0
    apiList.value = res.data || res || []
  } catch (e) {
    console.error('加载接口列表失败:', e)
    ElMessage.error('加载接口列表失败')
  } finally {
    if (version === generation) loading.value = false
  }
}

watch(() => props.visible, (val) => {
  if (val) {
    keyword.value = ''
    page.value = 1
    selected.value = []
    if (tableRef.value) tableRef.value.clearSelection()
    loadApis()
  } else { generation += 1; clearTimeout(timer) }
})

const submit = () => {
  if (!selected.value.length || props.submitting) return
  emit('confirm', selected.value.map(row => ({ kind: props.kind, id: row.id })))
}

const methodTagType = (method) => {
  const m = (method || '').toUpperCase()
  return ({
    GET: 'success',
    POST: 'primary',
    PUT: 'warning',
    DELETE: 'danger',
    PATCH: 'warning'
  })[m] || 'info'
}
</script>

<style scoped>
.import-api-dialog {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.footer-tip {
  text-align: right;
  color: var(--el-text-color-secondary);
  font-size: 13px;
}
.footer-tip .num {
  color: var(--app-accent-text, var(--el-color-primary));
  font-weight: 600;
  margin: 0 4px;
}
</style>
