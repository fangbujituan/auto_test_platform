<template>
  <div class="api-detail-new">
    <nav v-if="isCase" class="case-breadcrumb" aria-label="接口用例路径">
      <ol>
        <li v-for="item in caseBreadcrumbs" :key="item.id">
          <span class="case-breadcrumb-label" :title="item.name">{{ item.name }}</span>
          <el-icon class="case-breadcrumb-separator" aria-hidden="true"><ArrowRight /></el-icon>
        </li>
        <li class="case-breadcrumb-current" aria-current="page">
          <el-icon class="case-breadcrumb-icon" aria-hidden="true"><DocumentChecked /></el-icon>
          <input
            v-if="editingCaseName"
            ref="caseNameInputRef"
            v-model="editableApi.name"
            class="case-name-editor"
            :class="{ 'is-invalid': !editableApi.name?.trim() }"
            aria-label="用例名称"
            :aria-invalid="!editableApi.name?.trim()"
            placeholder="请输入用例名称"
            title="用例名称必填，修改后按 Ctrl/⌘+S 保存"
            maxlength="200"
            required
            spellcheck="false"
            @blur="finishCaseNameEdit"
            @keydown="handleCaseNameKeydown"
          />
          <button
            v-else
            ref="caseNameButtonRef"
            type="button"
            class="case-name-button"
            aria-label="编辑用例名称"
            :title="`${editableApi.name}（点击编辑名称）`"
            @click="startCaseNameEdit"
          >{{ editableApi.name }}</button>
        </li>
      </ol>
    </nav>

    <!-- 请求行：统一容器 -->
    <div class="api-request-bar">
      <div class="url-container">
        <el-select
          v-model="editableApi.method"
          class="method-select"
          :class="`method-select-${editableApi.method.toLowerCase()}`"
          size="large"
        >
          <el-option label="GET" value="GET"><span class="method-option method-get">GET</span></el-option>
          <el-option label="POST" value="POST"><span class="method-option method-post">POST</span></el-option>
          <el-option label="PUT" value="PUT"><span class="method-option method-put">PUT</span></el-option>
          <el-option label="DELETE" value="DELETE"><span class="method-option method-delete">DELETE</span></el-option>
          <el-option label="PATCH" value="PATCH"><span class="method-option method-patch">PATCH</span></el-option>
        </el-select>
        <span class="url-divider"></span>
        <el-select
          v-if="!isAbsoluteUrl && prefixUrlOptions.length > 0 && !editableApi.base_url"
          v-model="selectedPrefixUrlId"
          class="prefix-url-select"
          :style="{ width: prefixSelectWidth }"
          placeholder="选择前置URL"
          clearable
          @change="handlePrefixUrlChange"
        >
          <template #prefix>
            <span class="prefix-url-hint">环境</span>
          </template>
          <el-option
            v-for="item in prefixUrlOptions"
            :key="item.id"
            :label="item.url"
            :value="item.id"
          >
            <div class="prefix-url-option">
              <span class="prefix-url-value">{{ item.url || '未设置前置 URL' }}</span>
              <span class="prefix-url-label">{{ item.module }} / {{ item.service }}</span>
            </div>
          </el-option>
        </el-select>
        <variable-input
          v-else-if="!isAbsoluteUrl"
          v-model="editableApi.base_url"
          placeholder="基础 URL 或 {{base_url}}"
          aria-label="基础 URL"
          class="url-segment base-url"
          spellcheck="false"
          plain
        />
        <variable-input
          v-model="editableApi.path"
          placeholder="/接口路径或 {{base_url}}/path"
          aria-label="接口路径"
          class="url-segment path-url"
          spellcheck="false"
          plain
        />
      </div>
      <button type="button" class="glass-send-btn" :class="{ 'is-loading': testing }" @click="$emit('send')" :disabled="testing || (isNew && saving)" :aria-busy="testing">
        <span class="glass-send-inner">
          <span>{{ testing ? '发送中…' : '发送' }}</span>
        </span>
      </button>
      <el-button v-if="!isCase && isNew" class="api-save-interface-btn" size="large" @click="$emit('save')" :disabled="saving">
        保存接口
      </el-button>
      <el-button v-if="!isCase && !isNew" class="api-save-btn" size="large" @click="$emit('save-as-case')" :disabled="saving">
        <span class="api-save-inner">
          <span>保存为用例</span>
        </span>
      </el-button>
    </div>

    <!-- 接口名称 + 目录 + 时间 + 状态 -->
    <div class="api-meta-line">
      <template v-if="!isCase">
        <el-input v-model="editableApi.name" placeholder="请输入接口名称" class="api-name-input" spellcheck="false" />
        <span class="meta-separator">|</span>
        <el-tree-select
          :model-value="folderId"
          @update:model-value="(val) => $emit('update:folderId', val)"
          :data="folderOptions"
          :props="{ label: 'label', children: 'children', value: 'value' }"
          placeholder="未分类"
          clearable
          check-strictly
          :render-after-expand="false"
          size="small"
          class="folder-select"
          popper-class="folder-select-popper"
        >
          <template #prefix>
            <el-icon><FolderOpened /></el-icon>
          </template>
        </el-tree-select>
      </template>
      <template v-if="apiData?.created_at">
        <span v-if="!isCase" class="meta-separator">|</span>
        <span class="meta-info"><el-icon><Clock /></el-icon>创建 <span class="meta-value">{{ apiData.created_at }}</span></span>
      </template>
      <template v-if="apiData?.updated_at">
        <span v-if="!isCase || apiData?.created_at" class="meta-separator">|</span>
        <span class="meta-info"><el-icon><RefreshRight /></el-icon>修改 <span class="meta-value">{{ apiData.updated_at }}</span></span>
      </template>
      <span v-if="!isCase || apiData?.created_at || apiData?.updated_at" class="meta-separator">|</span>
      <span
        class="status-badge"
        :class="statusConfig.class"
        @click="toggleStatus"
      >
        <span class="status-indicator"></span>
        {{ statusConfig.label }}
      </span>
      <span v-if="!isCase && isNew" class="api-draft-hint">未保存 · 发送仅用于调试，保存接口后可保存为用例</span>
    </div>

    <!-- 接口描述 -->
    <div class="api-desc-line">
      <div class="desc-toggle" @click="descExpanded = !descExpanded">
        <el-icon class="desc-arrow" :class="{ expanded: descExpanded }"><ArrowRight /></el-icon>
        <span class="desc-label">描述</span>
        <span class="desc-divider"></span>
      </div>
      <div v-if="descExpanded" class="desc-content">
        <el-input v-model="editableApi.description" placeholder="请输入接口描述" type="textarea" :rows="2" resize="none" spellcheck="false" />
      </div>
    </div>

    <p class="api-variable-hint" v-pre>URL、Params、Headers 和 Body 均可使用 <code>{{变量名}}</code> 引用环境变量；前置脚本通过 <code>ctx.variables.set("user_id", value)</code> 设置的变量也可直接引用。</p>

    <!-- 请求参数 -->
    <div class="api-params-section" :style="{ flexBasis: effectiveRequestHeight + 'px', flexGrow: 0, flexShrink: 0 }">
      <el-tabs v-model="activeRequestTab" class="request-tabs">
        <el-tab-pane label="Params" name="params">
          <key-value-editor ref="paramsEditorRef" v-model="editableApi.params" :descriptions="editableApi.field_descriptions?.params || {}" @update:descriptions="setFieldDescriptions('params', $event)" plain />
        </el-tab-pane>
        <el-tab-pane label="Headers" name="headers">
          <key-value-editor ref="headersEditorRef" v-model="editableApi.headers" :descriptions="editableApi.field_descriptions?.headers || {}" @update:descriptions="setFieldDescriptions('headers', $event)" plain />
        </el-tab-pane>
        <el-tab-pane label="Body" name="body">
          <div class="body-type-selector">
            <el-radio-group v-model="editableApi.body_type" size="small">
              <el-radio label="json">JSON</el-radio>
              <el-radio label="form">Form</el-radio>
              <el-radio label="raw">Raw</el-radio>
            </el-radio-group>
          </div>
          <p v-if="editableApi.body_type === 'json'" class="body-variable-hint" v-text="JSON_VARIABLE_HINT"></p>
          <key-value-editor v-if="editableApi.body_type === 'form'" ref="bodyFormEditorRef" v-model="editableApi.body" :descriptions="editableApi.field_descriptions?.body || {}" @update:descriptions="setFieldDescriptions('body', $event)" plain />
          <json-editor v-else ref="bodyEditorRef" v-model="editableApi.body" :mode="editableApi.body_type === 'raw' ? 'raw' : 'json'"
            :draft-state="editableApi._bodyDraftState" :placeholder="editableApi.body_type === 'raw' ? '输入原始正文，支持 {{变量名}}' : bodyJsonPlaceholder"
            @validity="setBodyValidity" @update:draft-state="setBodyDraftState" plain />
        </el-tab-pane>
        <el-tab-pane label="前置脚本" name="pre-script">
          <api-script-editor :model-value="editableApi.pre_script || {}" :project-id="projectId" phase="pre" @update:model-value="editableApi.pre_script = $event" />
        </el-tab-pane>
        <el-tab-pane label="后置脚本" name="post-script">
          <api-script-editor :model-value="editableApi.post_script || {}" phase="post" @update:model-value="editableApi.post_script = $event" />
        </el-tab-pane>
        <el-tab-pane :label="`断言 (${(editableApi.assertions || []).filter(rule => rule.enabled !== false).length})`" name="assertions">
          <api-assertions-editor :model-value="editableApi.assertions || []" :draft-state="editableApi._assertionDraftState" @update:draft-state="editableApi._assertionDraftState = $event" @update:model-value="editableApi.assertions = $event" @validity="editableApi._executionConfigValid = $event" />
        </el-tab-pane>
      </el-tabs>
    </div>

    <!-- 可拖拽分割条 -->
    <div class="resize-handle" @mousedown="onResizeStart">
      <div class="resize-handle-bar"></div>
    </div>

    <!-- 响应结果 -->
    <div class="api-response-section">
      <div class="response-header">
        <span class="response-title">响应结果</span>
        <div class="response-metrics">
          <el-tag :type="getStatusCodeType(responseData.statusCode)" effect="plain" class="status-code-tag">
            {{ responseData.statusCode > 0 ? responseData.statusCode : '无 HTTP 响应' }}
          </el-tag>
          <span class="response-duration" :title="responseTiming.label" :aria-label="`${responseTiming.label}：${responseTiming.text}`">
            <el-icon><Clock /></el-icon>
            {{ responseTiming.text }}
          </span>
        </div>
      </div>
      <div class="response-content">
        <el-tabs v-model="activeResponseTab" class="response-tabs">
          <el-tab-pane label="Body" name="body">
            <div v-if="responseData.info?.response != null || (responseData.body !== undefined && responseData.body !== null)" class="response-body">
              <response-body-viewer :text="responseBodyText" :json="isJsonResponse" />
            </div>
            <el-empty v-else description="暂无响应数据，点击发送按钮测试接口" :image-size="80" />
          </el-tab-pane>
          <el-tab-pane label="Headers" name="headers">
            <div v-if="responseData.headers" class="response-headers">
              <pre class="json-view">{{ JSON.stringify(responseData.headers, null, 2) }}</pre>
            </div>
            <el-empty v-else description="暂无响应头数据" :image-size="80" />
          </el-tab-pane>
          <el-tab-pane label="校验结果" name="assertions">
            <p class="execution-note">结果来自上次执行；修改配置后需重新发送。</p>
            <p v-if="responseData.info">{{ assertionSummary }}</p>
            <el-table v-if="responseData.info?.assertions?.length" :data="responseData.info.assertions" size="small">
              <el-table-column prop="name" label="名称" min-width="130" />
              <el-table-column prop="type" label="类型" width="110" />
              <el-table-column label="结果" width="80"><template #default="{ row }"><el-tag :type="row.error ? 'warning' : row.passed ? 'success' : 'danger'">{{ row.error ? '错误' : row.passed ? '通过' : '失败' }}</el-tag></template></el-table-column>
              <el-table-column label="期望值" min-width="120"><template #default="{ row }"><pre>{{ formatCheckValue(row.expected) }}</pre></template></el-table-column>
              <el-table-column label="实际值" min-width="120"><template #default="{ row }"><pre>{{ formatCheckValue(row.actual) }}</pre></template></el-table-column>
              <el-table-column prop="message" label="说明" min-width="160" />
            </el-table>
            <el-empty v-else description="尚无断言执行结果，不代表验证通过" :image-size="50" />
          </el-tab-pane>
          <el-tab-pane label="执行日志" name="scripts">
            <ApiScriptResults :scripts="responseData.info?.scripts || []" />
          </el-tab-pane>
          <el-tab-pane label="Info" name="info">
            <div v-if="responseData.info || responseData.requestInfo || responseData.body" class="response-info">
              <el-descriptions :column="2" border size="small">
                <el-descriptions-item label="状态码">
                  <el-tag :type="getStatusCodeType(responseData.statusCode)" size="small">{{ responseData.statusCode }}</el-tag>
                </el-descriptions-item>
                <el-descriptions-item label="耗时"><span :title="responseTiming.label">{{ responseTiming.text }}</span></el-descriptions-item>
                <el-descriptions-item label="响应大小">{{ formatSize(responseData.size) }}</el-descriptions-item>
                <el-descriptions-item label="时间">{{ responseData.timestamp || '-' }}</el-descriptions-item>
                <el-descriptions-item label="验证结论">{{ responseData.info?.verdict || '未验证' }}</el-descriptions-item>
                <el-descriptions-item label="质量门禁">{{ responseData.info?.gate || 'blocked' }}</el-descriptions-item>
                <el-descriptions-item label="报告状态">{{ responseData.info?.report_status || 'unknown' }}</el-descriptions-item>
                <el-descriptions-item label="请求方式" :span="2">
                  <el-tag :type="getMethodTagType(responseData.requestInfo?.method)" size="small">
                    {{ responseData.requestInfo?.method || '—' }}
                  </el-tag>
                </el-descriptions-item>
                <el-descriptions-item label="完整URL" :span="2">
                  <span class="info-url">{{ responseData.requestInfo?.url || '—' }}</span>
                </el-descriptions-item>
              </el-descriptions>

              <div class="info-block" v-if="responseData.requestInfo?.headers && Object.keys(responseData.requestInfo.headers).length">
                <div class="info-block-title">请求 Headers</div>
                <pre class="json-view">{{ JSON.stringify(responseData.requestInfo.headers, null, 2) }}</pre>
              </div>
              <div class="info-block" v-if="responseData.requestInfo?.params && Object.keys(responseData.requestInfo.params).length">
                <div class="info-block-title">请求参数 (Params)</div>
                <pre class="json-view">{{ JSON.stringify(responseData.requestInfo.params, null, 2) }}</pre>
              </div>
              <div class="info-block" v-if="hasRequestBody">
                <div class="info-block-title">请求体 (Body)</div>
                <pre class="json-view">{{ requestBodyText }}</pre>
              </div>
              <request-curl-block
                v-if="responseData.requestInfo?.url || responseData.requestSnapshotUnavailable"
                :command="requestCurl"
                :configured-only="!!responseData.requestInfo && !hasExecutedRequest"
                :unavailable-text="responseData.requestSnapshotUnavailable ? '未保留本次执行的完整请求快照，无法生成实际请求的 cURL。' : undefined"
              />
            </div>
            <el-empty v-else description="暂无响应信息" :image-size="80" />
          </el-tab-pane>
        </el-tabs>
      </div>
    </div>
  </div>
</template>

<script setup>
import ApiScriptResults from './ApiScriptResults.vue'
import { ref, computed, watch, nextTick, onBeforeUnmount, defineAsyncComponent } from 'vue'
import { FolderOpened, Clock, RefreshRight, ArrowRight, DocumentChecked } from '@element-plus/icons-vue'
import KeyValueEditor from './KeyValueEditor.vue'
import VariableInput from './VariableInput.vue'
import { JSON_VARIABLE_HINT } from '../utils/apiVariables'
import JsonEditor from './JsonEditor.vue'
import ApiScriptEditor from './ApiScriptEditor.vue'
import ApiAssertionsEditor from './ApiAssertionsEditor.vue'
import RequestCurlBlock from './RequestCurlBlock.vue'
import { formatResponseBody } from '../utils/responseBody'
import { buildRequestCurl } from '../utils/requestCurl'
import {
  getRequestTab, setRequestTab,
  getResponseTab, setResponseTab,
} from './_apiPanelState'

const ResponseBodyViewer = defineAsyncComponent(() => import('./ResponseBodyViewer.vue'))

// 父组件用 :key="activeTabId" 切换接口时，本组件实例会被销毁重建。
// 由 _apiPanelState 模块按 apiId 维护每个接口自己的 tab 选择：
//   - 接口首次打开 → 默认 params/body
//   - 用户切了什么 → 这个接口下次回来还是那里，互不影响其他接口
//   - 刷新页面 → 全部回到默认

const props = defineProps({
  projectId: { type: [Number, String], default: null },
  editableApi: { type: Object, required: true },
  responseData: { type: Object, required: true },
  testing: { type: Boolean, default: false },
  saving: { type: Boolean, default: false },
  isCase: { type: Boolean, default: false },
  isNew: { type: Boolean, default: false },
  caseBreadcrumbs: { type: Array, default: () => [] },
  folderId: { type: [Number, String], default: null },
  folderOptions: { type: Array, default: () => [] },
  apiData: { type: Object, default: null },
  prefixUrls: { type: Array, default: () => [] }
})

defineEmits(['send', 'save', 'save-as-case', 'update:folderId'])

const setFieldDescriptions = (group, descriptions) => {
  props.editableApi.field_descriptions = { ...props.editableApi.field_descriptions, [group]: descriptions }
}

const formatCheckValue = value => value === undefined ? '—' : JSON.stringify(value, null, 2)
const assertionSummary = computed(() => {
  const items = props.responseData.info?.assertions || []
  const passed = items.filter(item => item.passed).length
  const errors = items.filter(item => item.error).length
  return `通过 ${passed} · 失败 ${items.length - passed - errors} · 错误 ${errors}`
})
const editingCaseName = ref(false)
const caseNameInputRef = ref(null)
const caseNameButtonRef = ref(null)
let caseNameBeforeEdit = ''

const startCaseNameEdit = async () => {
  caseNameBeforeEdit = props.editableApi.name
  editingCaseName.value = true
  await nextTick()
  caseNameInputRef.value?.focus()
  caseNameInputRef.value?.select()
}

const finishCaseNameEdit = () => {
  const name = props.editableApi.name?.trim()
  if (!name) return
  props.editableApi.name = name
  editingCaseName.value = false
}

const handleCaseNameKeydown = async (event) => {
  if (event.isComposing) return
  const isSaveShortcut = (event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 's'
  if (event.key === 'Escape') {
    event.preventDefault()
    props.editableApi.name = caseNameBeforeEdit
    editingCaseName.value = false
  } else if (isSaveShortcut || (event.key === 'Enter' && !event.ctrlKey && !event.metaKey)) {
    if (!isSaveShortcut) event.preventDefault()
    finishCaseNameEdit()
  } else {
    return
  }
  // 保存快捷键继续冒泡，由页面统一调用用例更新接口。
  if (!editingCaseName.value) {
    await nextTick()
    caseNameButtonRef.value?.focus()
  }
}

const isAbsoluteUrl = computed(() => /^https?:\/\//i.test((props.editableApi.path || '').trim()))

// 前置 URL 下拉选项
const prefixUrlOptions = computed(() => {
  return props.prefixUrls || []
})

// 当前选中的前置 URL ID（从 apiData 回显持久化的绑定）
const selectedPrefixUrlId = ref(null)

// 初始化时回显已绑定的前置 URL
watch(() => props.apiData, (apiData) => {
  if (apiData && apiData.prefix_url_id) {
    selectedPrefixUrlId.value = apiData.prefix_url_id
  } else {
    selectedPrefixUrlId.value = null
  }
}, { immediate: true })

// 选中的前置 URL 对象
const selectedPrefixUrl = computed(() => {
  if (!selectedPrefixUrlId.value) return null
  return prefixUrlOptions.value.find(p => p.id === selectedPrefixUrlId.value) || null
})

// 根据选中的 URL 文本长度自适应宽度
const prefixSelectWidth = computed(() => {
  const url = selectedPrefixUrl.value?.url || ''
  if (!url) return '160px'
  // 每个字符约 8px，加上 padding 和图标空间
  const charWidth = Math.max(url.length * 7.5, 100)
  return Math.min(charWidth + 80, 400) + 'px'
})

const handlePrefixUrlChange = (id) => {
  selectedPrefixUrlId.value = id
  // 同步到 editableApi 以便保存时能拿到
  props.editableApi.prefix_url_id = id || null
}

// 当前接口的标识：组件被销毁重建时随 props 切换；优先用 DB id，新建未保存的没记忆
const apiKey = computed(() => props.apiData?.id == null ? null : `${props.isCase ? 'case' : 'api'}:${props.apiData.id}`)

const activeRequestTab = ref(getRequestTab(apiKey.value))
const activeResponseTab = ref(getResponseTab(apiKey.value))
const descExpanded = ref(false)
const paramsEditorRef = ref(null)
const headersEditorRef = ref(null)
const bodyFormEditorRef = ref(null)
const bodyEditorRef = ref(null)
const bodyJsonPlaceholder = '{"id": "{{user_id}}"}'
const setBodyValidity = valid => {
  if (valid) delete props.editableApi._requestBodyValid
  else props.editableApi._requestBodyValid = false
}
const setBodyDraftState = state => {
  if (state) props.editableApi._bodyDraftState = state
  else delete props.editableApi._bodyDraftState
}
watch(() => props.editableApi.body_type, type => {
  if (type === 'form') { setBodyValidity(true); setBodyDraftState(null) }
})

// 用户切换 tab 时同步到模块级映射，下次该接口被重新打开时取得到
watch(activeRequestTab, (val) => setRequestTab(apiKey.value, val))
watch(activeResponseTab, (val) => setResponseTab(apiKey.value, val))

// ── 可拖拽分割 ──
const requestHeight = ref(280)
const effectiveRequestHeight = computed(() => activeRequestTab.value === 'pre-script'
  ? Math.max(requestHeight.value, 560)
  : activeRequestTab.value === 'post-script' ? Math.max(requestHeight.value, 420) : requestHeight.value)
const MIN_REQUEST_HEIGHT = 120
const MIN_RESPONSE_HEIGHT = 120
let startY = 0
let startHeight = 0

const onResizeStart = (e) => {
  e.preventDefault()
  startY = e.clientY
  startHeight = effectiveRequestHeight.value
  document.addEventListener('mousemove', onResizeMove)
  document.addEventListener('mouseup', onResizeEnd)
  document.body.style.cursor = 'row-resize'
  document.body.style.userSelect = 'none'
}

const onResizeMove = (e) => {
  const delta = e.clientY - startY
  const container = document.querySelector('.api-detail-new')
  if (!container) return
  const maxHeight = container.clientHeight - MIN_RESPONSE_HEIGHT - 200 // 留出顶部固定区域
  const newHeight = Math.max(MIN_REQUEST_HEIGHT, Math.min(startHeight + delta, maxHeight))
  requestHeight.value = newHeight
}

const onResizeEnd = () => {
  document.removeEventListener('mousemove', onResizeMove)
  document.removeEventListener('mouseup', onResizeEnd)
  document.body.style.cursor = ''
  document.body.style.userSelect = ''
}

onBeforeUnmount(() => {
  document.removeEventListener('mousemove', onResizeMove)
  document.removeEventListener('mouseup', onResizeEnd)
})

// 状态配置
const STATUS_MAP = {
  1: { label: '启用', class: 'status-enabled' },
  0: { label: '禁用', class: 'status-disabled' }
}

const statusConfig = computed(() => {
  return STATUS_MAP[props.editableApi.status] || STATUS_MAP[1]
})

const toggleStatus = () => {
  props.editableApi.status = props.editableApi.status === 1 ? 0 : 1
}

const getStatusCodeType = (code) => {
  if (code >= 200 && code < 300) return 'success'
  if (code >= 300 && code < 400) return 'info'
  if (code >= 400 && code < 500) return 'warning'
  if (code >= 500) return 'danger'
  return 'info'
}

const formatDurationMs = (ms) => ms < 1000 ? `${Math.round(ms)} ms` : `${(ms / 1000).toFixed(2)} s`
const isDuration = (value) => typeof value === 'number' && Number.isFinite(value) && value >= 0
const responseTiming = computed(() => {
  const elapsedMs = props.responseData.info?.response?.elapsed_ms
  if (isDuration(elapsedMs)) return { text: formatDurationMs(elapsedMs), label: 'HTTP 响应耗时' }
  const seconds = props.responseData.info?.duration
  if (isDuration(seconds)) return { text: formatDurationMs(seconds * 1000), label: '请求执行耗时' }
  const fallback = props.responseData.duration
  return {
    text: isDuration(fallback) ? formatDurationMs(fallback * 1000) : (fallback || '—'),
    label: '总等待耗时'
  }
})

const getMethodTagType = (method) => {
  const map = { GET: 'success', POST: 'primary', PUT: 'warning', DELETE: 'danger', PATCH: 'info' }
  return map[method] || 'info'
}

const formatSize = (bytes) => {
  if (!bytes || bytes === 0) return '0 B'
  const k = 1024
  const sizes = ['B', 'KB', 'MB', 'GB']
  const i = Math.floor(Math.log(bytes) / Math.log(k))
  return Math.round(bytes / Math.pow(k, i) * 100) / 100 + ' ' + sizes[i]
}

const responseBodyText = computed(() => formatResponseBody(props.responseData.bodyRaw ?? props.responseData.body))
const hasRequestBody = computed(() => {
  const request = props.responseData.requestInfo
  return !!request && request.body_provided !== false
    && (request.body_provided === true || request.body_bytes != null || request.body != null)
})
const requestBodyText = computed(() => formatResponseBody(props.responseData.requestInfo?.body_bytes ?? props.responseData.requestInfo?.body))
const hasExecutedRequest = computed(() => props.responseData.info?.request_snapshot_available === true || Boolean(props.responseData.info?.request))
const requestCurl = computed(() => buildRequestCurl(props.responseData.requestInfo, {
  urlIncludesParams: props.responseData.requestInfo?.url_includes_params ?? hasExecutedRequest.value,
}))
const isJsonResponse = computed(() => {
  try {
    JSON.parse(responseBodyText.value)
    return true
  } catch {
    return false
  }
})

const resetEditors = () => {
  if (paramsEditorRef.value) paramsEditorRef.value.resetInitialization()
  if (headersEditorRef.value) headersEditorRef.value.resetInitialization()
  if (bodyFormEditorRef.value) bodyFormEditorRef.value.resetInitialization()
}

const flushEditors = () => props.editableApi.body_type === 'form' || bodyEditorRef.value?.flush?.() !== false
defineExpose({ resetEditors, flushEditors })
</script>

<style scoped>
.api-detail-new {
  flex: 1;
  display: flex;
  flex-direction: column;
  overflow: hidden;
  padding: 16px;
  font-family: var(--api-font-ui, -apple-system, BlinkMacSystemFont, 'Segoe UI', 'PingFang SC', 'Microsoft YaHei', sans-serif);
  font-size: 14px;
  font-weight: 400;
  line-height: 22px;
}
.api-variable-hint, .body-variable-hint { flex-shrink: 0; margin: 4px 0 10px; color: var(--el-text-color-secondary); font-size: 12px; line-height: 1.6; }
.api-variable-hint code { color: var(--el-text-color-regular); }

.api-request-bar {
  display: flex;
  gap: 8px;
  align-items: center;
  flex-shrink: 0;
}

.case-breadcrumb {
  flex-shrink: 0;
  min-width: 0;
  margin: -4px 0 10px;
  overflow-x: auto;
}

.case-breadcrumb ol {
  display: flex;
  align-items: center;
  min-height: 28px;
  margin: 0;
  padding: 0;
  list-style: none;
}

.case-breadcrumb li {
  display: inline-flex;
  align-items: center;
  flex: 0 0 auto;
  min-width: 0;
  gap: 6px;
  color: var(--el-text-color-secondary);
  font-size: 13px;
  white-space: nowrap;
}

.case-breadcrumb-label {
  max-width: 200px;
  overflow: hidden;
  text-overflow: ellipsis;
}

.case-breadcrumb-separator {
  margin-right: 6px;
  font-size: 11px;
  color: var(--el-text-color-placeholder);
}

.case-breadcrumb-icon {
  font-size: 14px;
}

.case-name-button,
.case-name-editor {
  box-sizing: border-box;
  height: 26px;
  margin: 0;
  padding: 0 5px;
  border: 1px solid transparent;
  border-radius: 3px;
  background: transparent;
  color: var(--el-text-color-primary);
  font: inherit;
  line-height: 24px;
}

.case-name-button {
  max-width: min(420px, 45vw);
  overflow: hidden;
  text-overflow: ellipsis;
  cursor: text;
  text-align: left;
}

.case-name-button:hover {
  background: var(--el-fill-color-light);
}

.case-name-button:focus-visible {
  outline: 1px solid var(--el-color-primary);
}

.case-name-editor {
  width: clamp(140px, 30vw, 400px);
  border-color: var(--el-color-primary);
  background: var(--el-bg-color);
  outline: none;
}

.case-name-editor.is-invalid {
  border-color: var(--el-color-danger);
}

.url-container {
  display: flex;
  align-items: center;
  background: var(--el-bg-color);
  border: 1px solid var(--el-border-color);
  border-radius: 6px;
  height: 40px;
  flex: 1;
  min-width: 0;
  overflow: hidden;
  transition: border-color 0.2s;
}

.url-container:focus-within {
  border-color: var(--el-color-primary);
}

.method-select {
  width: 110px;
  flex-shrink: 0;
}

:deep(.method-select .el-input__wrapper) {
  box-shadow: none !important;
  background: transparent !important;
  border: none !important;
  border-radius: 0;
  padding-left: 12px;
}

/* Select v2 uses its own wrapper; only the request row has an outer border. */
.method-select :deep(.el-select__wrapper),
.prefix-url-select :deep(.el-select__wrapper) {
  box-shadow: none;
  background: transparent;
  border-radius: 0;
  min-height: 38px;
  font-family: inherit;
  font-size: 14px;
  font-weight: 400;
}

.url-divider {
  width: 1px;
  height: 20px;
  background: var(--el-border-color);
  flex-shrink: 0;
}

.url-segment {
  border: none;
  outline: none;
  background: transparent;
  height: 100%;
  font-size: 13px;
  color: var(--el-text-color-primary);
  padding: 0 10px;
  font-family: var(--el-font-family, system-ui, sans-serif);
  letter-spacing: 0;
}

.url-segment::placeholder {
  color: var(--el-text-color-placeholder);
}

.base-url {
  width: 200px;
  min-width: 80px;
  flex-shrink: 1;
  border-right: 1px solid var(--el-border-color-lighter);
}

/* 前置 URL 下拉选择器 */
.prefix-url-select {
  flex-shrink: 0;
  border-right: 1px solid var(--el-border-color-lighter);
  min-width: 140px;
  max-width: 400px;
}

:deep(.prefix-url-select .el-input__wrapper) {
  box-shadow: none !important;
  background: transparent !important;
  border: none !important;
  border-radius: 0;
  height: 100%;
}

:deep(.prefix-url-select .el-input__inner) {
  font-family: var(--api-font-mono, 'SFMono-Regular', Menlo, Consolas, monospace);
  font-size: 13px;
  color: var(--app-accent-text, var(--el-color-primary));
}

.prefix-url-select :deep(.el-select__selected-item) {
  font-family: var(--api-font-mono, 'SFMono-Regular', Menlo, Consolas, monospace);
  font-size: 13px;
  font-weight: 400;
}

:deep(.prefix-url-select .el-select__suffix) {
  margin-right: 4px;
}

.prefix-url-hint {
  font-size: 12px;
  color: var(--el-text-color-secondary);
  white-space: nowrap;
}

.prefix-url-option {
  display: flex;
  justify-content: space-between;
  align-items: center;
  width: 100%;
  gap: 16px;
}

.prefix-url-value {
  font-family: var(--api-font-mono, 'SFMono-Regular', Menlo, Consolas, monospace);
  font-size: 13px;
  color: var(--el-text-color-primary);
}

.prefix-url-label {
  font-size: 12px;
  color: var(--el-text-color-secondary);
  white-space: nowrap;
  flex-shrink: 0;
}

.path-url {
  flex: 1;
  min-width: 0;
}

.api-meta-line {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-shrink: 0;
  flex-wrap: wrap;
  padding: 10px 0 4px;
}

.api-name-input { width: auto; min-width: 120px; max-width: 260px; }

.folder-select {
  width: auto;
  min-width: 160px;
  flex-shrink: 0;
}

.folder-select :deep(.el-select__wrapper) {
  box-shadow: none;
  background: transparent;
  padding: 0 4px;
  font-family: inherit;
  font-size: 14px;
  font-weight: 400;
}

.folder-select :deep(.el-select__wrapper:hover) {
  background: var(--el-fill-color-light);
}

.folder-select :deep(.el-select__wrapper.is-focused) {
  box-shadow: 0 0 0 1px var(--el-color-primary) inset;
}

/* 目录选择器：彻底去掉边框和背景框 */
:deep(.folder-select .el-input__wrapper) {
  box-shadow: none !important;
  background: transparent !important;
  border: none !important;
  outline: none !important;
  padding: 0 2px;
}

:deep(.folder-select .el-input__wrapper:hover) {
  background: transparent !important;
}

:deep(.folder-select .el-input__inner) {
  font-size: 14px;
  color: var(--el-text-color-regular);
}

:deep(.folder-select .el-input__prefix .el-icon) {
  color: var(--app-accent-text, var(--el-color-primary));
}

/* 接口名：去掉下划线，纯文本风格 */
:deep(.api-name-input .el-input__wrapper) {
  box-shadow: none !important;
  background: transparent;
  padding-left: 0;
  border-radius: 0;
}

:deep(.api-name-input .el-input__wrapper:hover) {
  background: var(--el-fill-color-light);
  border-radius: 4px;
}

:deep(.api-name-input .el-input__wrapper.is-focus) {
  background: var(--el-fill-color-light);
  border-radius: 4px;
}

:deep(.api-name-input .el-input__inner) {
  font-size: 18px;
  font-weight: 700;
  color: var(--el-text-color-primary);
}

.meta-separator {
  color: var(--el-border-color);
  font-size: 14px;
  user-select: none;
}

.meta-info {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  font-size: 12px;
  color: var(--el-text-color-secondary);
  white-space: nowrap;
}

.meta-info .el-icon {
  font-size: 12px;
  color: var(--el-text-color-secondary);
}

.api-draft-hint {
  color: var(--el-text-color-secondary);
  font-size: 12px;
  line-height: 1.5;
}

.meta-value {
  color: var(--el-text-color-secondary);
  font-weight: 400;
}

/* 状态标识 */
.status-badge {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-size: 12px;
  padding: 2px 6px;
  border-radius: 4px;
  cursor: pointer;
  transition: all 0.2s;
  user-select: none;
  white-space: nowrap;
}

.status-badge .status-indicator {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  flex-shrink: 0;
}

.status-badge.status-enabled {
  color: var(--el-color-success);
  background: transparent;
}

.status-badge.status-enabled .status-indicator {
  background: var(--el-color-success);
}

.status-badge.status-enabled:hover {
  background: var(--el-color-success-light-9);
}

.status-badge.status-disabled {
  color: var(--el-color-danger);
  background: transparent;
}

.status-badge.status-disabled .status-indicator {
  background: var(--el-color-danger);
}

.status-badge.status-disabled:hover {
  background: var(--el-color-danger-light-9);
}

.api-desc-line { flex-shrink: 0; }

.desc-toggle {
  display: flex;
  align-items: center;
  gap: 6px;
  cursor: pointer;
  user-select: none;
  height: 28px;
}

.desc-arrow {
  font-size: 12px;
  color: var(--el-text-color-secondary);
  transition: transform 0.2s;
  flex-shrink: 0;
}

.desc-arrow.expanded {
  transform: rotate(90deg);
}

.desc-label {
  font-size: 12px;
  color: var(--el-text-color-secondary);
  flex-shrink: 0;
  white-space: nowrap;
}

.desc-divider {
  display: none;
}

.desc-content {
  margin-top: 8px;
}

.method-option { font-size: 14px; font-weight: 400; }
.method-get { color: var(--el-color-success); }
.method-post { color: #409eff; }
.method-put { color: #e6a23c; }
.method-delete { color: var(--el-color-danger); }
.method-patch { color: var(--el-text-color-secondary); }

:deep(.method-select .el-input__inner),
:deep(.method-select .el-select__selected-item),
:deep(.method-select .el-select__placeholder) { font-weight: 400 !important; }

:deep(.method-select-get .el-input__inner),
:deep(.method-select-get .el-select__selected-item),
:deep(.method-select-get .el-select__placeholder) { color: var(--el-color-success) !important; }

:deep(.method-select-post .el-input__inner),
:deep(.method-select-post .el-select__selected-item),
:deep(.method-select-post .el-select__placeholder) { color: #409eff !important; }

:deep(.method-select-put .el-input__inner),
:deep(.method-select-put .el-select__selected-item),
:deep(.method-select-put .el-select__placeholder) { color: #e6a23c !important; }

:deep(.method-select-delete .el-input__inner),
:deep(.method-select-delete .el-select__selected-item),
:deep(.method-select-delete .el-select__placeholder) { color: var(--el-color-danger) !important; }

:deep(.method-select-patch .el-input__inner),
:deep(.method-select-patch .el-select__selected-item),
:deep(.method-select-patch .el-select__placeholder) { color: var(--el-text-color-secondary) !important; }

.api-params-section {
  min-height: 120px; display: flex; flex-direction: column;
  overflow: hidden;
}

.request-tabs {
  flex: 1; display: flex; flex-direction: column; overflow: hidden;
}
.request-tabs :deep(.el-tabs__header) { margin: 0; flex-shrink: 0; }
.request-tabs :deep(.el-tabs__content) { flex: 1; overflow: auto; padding: 10px 0 0; display: flex; flex-direction: column; }
.request-tabs :deep(.el-tab-pane) { flex: 1; display: flex; flex-direction: column; min-height: 0; }

.body-type-selector { margin-bottom: 12px; flex-shrink: 0; }

.body-type-selector :deep(.el-radio__label) { font-size: 14px; font-weight: 400; }

.request-tabs :deep(.el-tabs__item),
.response-tabs :deep(.el-tabs__item) {
  font-size: 14px;
  font-weight: 400;
  color: var(--el-text-color-regular);
}

.request-tabs :deep(.el-tabs__item.is-active),
.response-tabs :deep(.el-tabs__item.is-active) {
  color: var(--app-accent-text, var(--el-color-primary));
  font-weight: 500;
}

.request-tabs :deep(.el-tabs__item.is-disabled) { color: var(--el-text-color-placeholder); }
.request-tabs :deep(.el-tabs__nav-wrap::after),
.response-tabs :deep(.el-tabs__nav-wrap::after) { height: 1px; }

/* 可拖拽分割条 */
.resize-handle {
  flex-shrink: 0;
  height: 12px;
  margin: 4px -16px;
  display: flex;
  align-items: center;
  justify-content: center;
  cursor: row-resize;
  user-select: none;
  position: relative;
  z-index: 1;
}

.resize-handle:hover .resize-handle-bar,
.resize-handle:active .resize-handle-bar {
  background: var(--el-border-color-darker);
}

.resize-handle-bar {
  width: 100%;
  height: 4px;
  background: var(--el-border-color);
  transition: background-color 0.2s;
}

.api-response-section {
  flex: 1; min-height: 0; display: flex; flex-direction: column;
  overflow: hidden;
}

.response-header {
  display: flex; justify-content: space-between; align-items: center;
  padding: 8px 0 0;
}
.response-title { font-size: 14px; font-weight: 500; color: var(--el-text-color-primary); }
.response-metrics { display: flex; align-items: center; gap: 12px; }
.status-code-tag {
  height: 24px; padding: 0 8px; border-radius: 4px;
  font-size: 12px; font-weight: 400;
  border: 1px solid var(--el-tag-border-color); background: transparent;
}
.response-duration {
  display: inline-flex; align-items: center; gap: 4px;
  font-size: 12px; color: var(--el-text-color-secondary); font-variant-numeric: tabular-nums;
}

.response-content {
  flex: 1; min-height: 0; display: flex; flex-direction: column; overflow: hidden;
}
.response-tabs {
  flex: 1; display: flex; flex-direction: column; overflow: hidden;
}
.response-tabs :deep(.el-tabs__header) { margin: 0; }
.response-tabs :deep(.el-tabs__content) { flex: 1; overflow: auto; padding: 10px 0 0; display: flex; flex-direction: column; }
.response-tabs :deep(.el-tab-pane) { flex: 1; display: flex; flex-direction: column; min-height: 0; }

.response-body {
  flex: 1;
  display: flex;
  flex-direction: column;
  min-height: 0;
}

.response-headers {
  flex: 1;
  display: flex;
  flex-direction: column;
  min-height: 0;
}

.json-view {
  background: transparent; padding: 8px 0;
  font-family: var(--api-font-mono, 'SFMono-Regular', Menlo, Consolas, monospace); font-size: 13px; line-height: 20px;
  color: var(--el-text-color-primary); flex: 1; overflow: auto; margin: 0;
  white-space: pre-wrap; word-break: break-all;
}

.info-url {
  font-family: var(--api-font-mono, 'SFMono-Regular', Menlo, Consolas, monospace);
  font-size: 13px;
  color: var(--el-text-color-primary);
  word-break: break-all;
}

.info-block {
  margin-top: 12px;
}

.info-block-title {
  font-size: 14px;
  font-weight: 500;
  color: var(--el-text-color-regular);
  margin-bottom: 6px;
}

/* Apple Glassmorphism Send Button */
.glass-send-btn {
  position: relative;
  height: 40px;
  padding: 0 22px;
  border: none;
  border-radius: 12px;
  cursor: pointer;
  outline: none;
  flex-shrink: 0;
  /* 玻璃底色 */
  background: linear-gradient(135deg, var(--el-color-primary), var(--app-primary-hover, var(--el-color-primary)));
  backdrop-filter: blur(16px) saturate(180%);
  -webkit-backdrop-filter: blur(16px) saturate(180%);
  /* 内发光边框 */
  box-shadow:
    inset 0 1px 1px rgba(255, 255, 255, 0.45),
    inset 0 -1px 1px rgba(0, 0, 0, 0.08),
    0 2px 8px color-mix(in srgb, var(--el-color-primary) 30%, transparent),
    0 0 0 0.5px rgba(255, 255, 255, 0.25);
  transition: all 0.3s cubic-bezier(0.25, 0.46, 0.45, 0.94);
  overflow: hidden;
}

.glass-send-btn:focus-visible {
  outline: 2px solid var(--el-color-primary);
  outline-offset: 3px;
}

/* 顶部高光条 */
.glass-send-btn::before {
  content: '';
  position: absolute;
  top: 0;
  left: 10%;
  right: 10%;
  height: 1px;
  background: linear-gradient(90deg, transparent, rgba(255, 255, 255, 0.7), transparent);
  border-radius: 50%;
}

/* 边缘光泽不覆盖按钮文字，保留主题前景与背景的对比度。 */
.glass-send-btn::after {
  content: '';
  position: absolute;
  top: 0;
  left: 0;
  right: 0;
  height: 4px;
  background: linear-gradient(180deg, rgba(255, 255, 255, 0.22) 0%, rgba(255, 255, 255, 0.04) 100%);
  border-radius: 12px 12px 0 0;
  pointer-events: none;
}

.glass-send-inner {
  position: relative;
  z-index: 1;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 14px;
  font-weight: 600;
  color: var(--app-primary-contrast, #fff);
  letter-spacing: 0.3px;
  text-shadow: 0 1px 2px rgba(0, 0, 0, 0.15);
}

/* Hover */
.glass-send-btn:hover {
  background: linear-gradient(135deg, var(--app-primary-hover, var(--el-color-primary)), var(--app-primary-active, var(--el-color-primary)));
  box-shadow:
    inset 0 1px 1px rgba(255, 255, 255, 0.50),
    inset 0 -1px 1px rgba(0, 0, 0, 0.08),
    0 4px 16px color-mix(in srgb, var(--el-color-primary) 40%, transparent),
    0 0 0 0.5px rgba(255, 255, 255, 0.30);
  transform: translateY(-0.5px);
}

/* Active / Press */
.glass-send-btn:active {
  background: var(--app-primary-active, var(--el-color-primary));
  box-shadow:
    inset 0 2px 4px rgba(0, 0, 0, 0.15),
    inset 0 -1px 1px rgba(255, 255, 255, 0.10),
    0 1px 4px color-mix(in srgb, var(--el-color-primary) 25%, transparent);
  transform: translateY(0.5px) scale(0.98);
}

/* Loading */
.glass-send-btn.is-loading {
  pointer-events: none;
  opacity: 0.78;
}

/* Disabled */
.glass-send-btn:disabled:not(.is-loading) {
  opacity: 0.5;
  cursor: not-allowed;
}
/* Match the original send button shape without changing save colors. */
.api-save-btn,
.api-save-interface-btn {
  height: 40px;
  padding: 0 22px;
  border-radius: 12px;
  flex-shrink: 0;
}

.api-save-inner {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 14px;
  font-weight: 600;
  letter-spacing: 0.3px;
}

.api-save-btn :deep(.el-icon + span) {
  margin-left: 0;
}

</style>

<style scoped>
.execution-note { color: var(--el-text-color-secondary); font-size:12px; }
.script-result { padding:12px; border-bottom:1px solid var(--el-border-color-lighter); font-size:12px; }
.script-result pre { white-space:pre-wrap; overflow-wrap:anywhere; }
.script-error { color:var(--el-color-danger); }
</style>
