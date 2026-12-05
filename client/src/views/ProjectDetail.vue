<template>
  <main-layout>
    <div class="project-detail-layout">
      <!-- 左侧功能模块栏 -->
      <project-sidebar
        active-module="api"
        :project-id="projectId"
        :project-name="projectName"
        @stay="loadTree(); loadCategories()"
      />

      <div ref="apiWorkspaceRef" class="api-workspace">
      <!-- 中间接口列表栏 -->
      <div id="api-directory" class="middle-panel" :style="{ width: `${directoryWidth}px` }">
        <div class="panel-header">
          <el-input
            v-model="searchKeyword"
            placeholder="搜索接口"
            clearable
            size="small"
            spellcheck="false"
            @keyup.enter="handleSearch"
          >
            <template #prefix>
              <el-icon><Search /></el-icon>
            </template>
          </el-input>
          
          <div class="header-actions">
            <el-dropdown @command="handleAddAction" trigger="click" placement="bottom-start">
              <el-button type="primary" size="small" class="add-btn">
                <el-icon><Plus /></el-icon>
              </el-button>
              <template #dropdown>
                <el-dropdown-menu>
                  <el-dropdown-item command="folder">
                    <el-icon><Folder /></el-icon>
                    新建目录
                  </el-dropdown-item>
                  <el-dropdown-item command="api">
                    <el-icon><Connection /></el-icon>
                    新建接口
                  </el-dropdown-item>
                  <el-dropdown-item command="importCurl" divided>
                    <el-icon><Upload /></el-icon>
                    导入cURL
                  </el-dropdown-item>
                  <el-dropdown-item command="batchImport">
                    <el-icon><Upload /></el-icon>
                    批量导入
                  </el-dropdown-item>
                </el-dropdown-menu>
              </template>
            </el-dropdown>
          </div>
        </div>

        <div
          class="tree-container"
          v-loading="loading || savingFolderOrder"
          :element-loading-text="savingFolderOrder ? '正在保存拖动结果' : ''"
          :aria-busy="loading || savingFolderOrder"
          @drop.capture="captureTreeDrop"
        >
          <el-tree
            ref="treeRef"
            :data="treeData"
            :props="treeProps"
            node-key="_node_key"
            :expand-on-click-node="true"
            :highlight-current="true"
            :indent="16"
            :draggable="!loading && !savingFolderOrder && !savingApi && !savingCase"
            :allow-drag="allowFolderDrag"
            :allow-drop="allowFolderDrop"
            @node-drag-start="handleFolderDragStart"
            @node-drag-end="handleFolderDragEnd"
            @node-drop="handleFolderDrop"
            @node-click="handleNodeClick"
            @node-contextmenu="handleNodeContextMenu"
          >
            <template #default="{ node, data }">
              <div
                class="tree-node"
                :class="{ 'is-sortable': isDraggableResource(data) }"
                :title="dragHint(data)"
              >
                <div class="node-content">
                  <!-- 目录图标 -->
                  <el-icon v-if="data.type === 'folder'" class="node-icon folder-icon">
                    <Folder v-if="!node.expanded" />
                    <FolderOpened v-else />
                  </el-icon>
                  
                  <!-- 接口标签 -->
                  <el-tag
                    v-else-if="data.type === 'api'"
                    :type="getMethodType(data.method)"
                    size="small"
                    class="method-tag"
                  >
                    {{ data.method }}
                  </el-tag>
                  
                  <!-- 接口用例 -->
                  <el-icon v-else-if="data.type === 'api_case' || data.type === 'case'" class="node-icon case-icon">
                    <DocumentChecked />
                  </el-icon>
                  
                  <!-- 节点名称 -->
                  <span class="node-label" :title="data.description || data.name">
                    {{ data.name }}
                  </span>
                  
                  <!-- 节点统计信息 -->
                  <span v-if="data.type === 'folder' && data.children && data.children.length > 0" class="node-count">
                    ({{ getNodeStats(data) }})
                  </span>
                </div>
                
                <!-- 操作按钮 -->
                <div class="node-actions" @click.stop>
                  <!-- 目录操作 -->
                  <el-dropdown
                    v-if="data.type === 'folder' && !data.is_virtual"
                    @command="(cmd) => handleFolderAction(cmd, data)"
                    trigger="click"
                  >
                    <el-icon class="action-icon"><MoreFilled /></el-icon>
                    <template #dropdown>
                      <el-dropdown-menu>
                        <el-dropdown-item command="addFolder">
                          <el-icon><FolderAdd /></el-icon>
                          新建子目录
                        </el-dropdown-item>
                        <el-dropdown-item command="addApi">
                          <el-icon><DocumentAdd /></el-icon>
                          新建接口
                        </el-dropdown-item>
                        <el-dropdown-item command="rename">
                          <el-icon><Edit /></el-icon>
                          重命名
                        </el-dropdown-item>
                        <el-dropdown-item command="move">
                          <el-icon><Rank /></el-icon>
                          移动到
                        </el-dropdown-item>
                        <el-dropdown-item command="delete" divided>
                          <el-icon><Delete /></el-icon>
                          删除
                        </el-dropdown-item>
                      </el-dropdown-menu>
                    </template>
                  </el-dropdown>
                  
                  <!-- 接口操作 -->
                  <el-dropdown
                    v-else-if="data.type === 'api'"
                    @command="(cmd) => handleApiAction(cmd, data)"
                    trigger="click"
                  >
                    <el-icon class="action-icon"><MoreFilled /></el-icon>
                    <template #dropdown>
                      <el-dropdown-menu>
                        <el-dropdown-item command="copy">
                          <el-icon><DocumentCopy /></el-icon>
                          复制
                        </el-dropdown-item>
                        <el-dropdown-item command="delete" divided>
                          <el-icon><Delete /></el-icon>
                          删除
                        </el-dropdown-item>
                      </el-dropdown-menu>
                    </template>
                  </el-dropdown>
                  <el-dropdown
                    v-else-if="data.type === 'api_case'"
                    @command="() => deleteApiCaseConfirm(data)"
                    trigger="click"
                  >
                    <el-icon class="action-icon"><MoreFilled /></el-icon>
                    <template #dropdown>
                      <el-dropdown-menu>
                        <el-dropdown-item command="delete">
                          <el-icon><Delete /></el-icon>
                          删除用例
                        </el-dropdown-item>
                      </el-dropdown-menu>
                    </template>
                  </el-dropdown>
                </div>
              </div>
            </template>
          </el-tree>
          
          <el-empty v-if="!loading && treeData.length === 0" description="暂无数据" :image-size="80" />
        </div>
      </div>

      <div
        class="directory-resizer"
        :class="{ 'is-resizing': resizingDirectory }"
        role="separator"
        tabindex="0"
        aria-label="调整接口目录宽度"
        aria-orientation="vertical"
        aria-controls="api-directory"
        :aria-valuemin="directoryMinWidth"
        :aria-valuemax="directoryMaxWidth"
        :aria-valuenow="directoryWidth"
        :aria-valuetext="`${directoryWidth} 像素`"
        title="拖动调整目录宽度，双击恢复默认"
        @pointerdown="startDirectoryResize"
        @pointermove="moveDirectoryResize"
        @pointerup="stopDirectoryResize"
        @pointercancel="stopDirectoryResize"
        @lostpointercapture="stopDirectoryResize"
        @keydown="handleDirectoryResizeKey"
        @dblclick="resetDirectoryWidth"
      ></div>

      <!-- 右侧详情栏 -->
      <div class="right-panel">
        <!-- Tab 栏 -->
        <api-tabs
          :tabs="openTabs"
          :active-tab-id="activeTabId"
          :environments="environmentList"
          :current-env-id="currentEnvId"
          @select="switchTab"
          @close="closeTab"
          @close-others="closeOtherTabs"
          @close-left="closeLeftTabs"
          @close-right="closeRightTabs"
          @close-all="closeAllTabs"
          @switch-env="handleSwitchEnv"
          @open-env-manager="envManagerVisible = true"
        />

        <div v-if="resourceLoading" v-loading="true" class="empty-state" role="status">正在打开资源…</div>
        <div v-else-if="resourceError" class="empty-state" role="alert">
          <el-empty :description="resourceError" :image-size="120">
            <el-button @click="retryRouteResource">重试</el-button>
          </el-empty>
        </div>
        <div v-else-if="!activeTab" class="empty-state">
          <el-empty description="请选择一个接口查看详情" :image-size="120" />
        </div>

        <api-detail-panel
          v-else-if="activeTab"
          :key="activeTabId"
          ref="detailPanelRef"
          :project-id="projectId"
          :editable-api="activeTab.editableApi"
          :response-data="activeTab.responseData"
          :testing="testingApi"
          :saving="savingApi || savingCase || savingFolderOrder"
          :folder-id="activeTab.folderId"
          :folder-options="folderTreeOptions"
          :api-data="activeTab.apiData"
          :is-case="activeTab.type === 'api_case'"
          :is-new="activeTab.isNew"
          :case-breadcrumbs="caseBreadcrumbs"
          :prefix-urls="currentEnvPrefixUrls"
          @send="sendRequest"
          @save="saveApiChanges"
          @save-as-case="showSaveAsCase"
          @update:folder-id="(val) => { activeTab.folderId = val }"
        />
      </div>
      </div>

      <el-dialog
        v-model="saveCaseDialogVisible"
        title="保存为用例"
        width="480px"
        :close-on-click-modal="false"
        :close-on-press-escape="!savingCase"
        :show-close="!savingCase"
      >
        <el-form label-width="90px" @submit.prevent="confirmSaveAsCase">
          <el-form-item label="用例名称" required :error="saveCaseNameError">
            <el-input v-model="saveCaseName" placeholder="请输入用例名称" maxlength="200" show-word-limit autofocus @input="saveCaseNameError = ''" />
          </el-form-item>
          <el-form-item>
            <el-checkbox v-model="saveCaseResponse">保存响应</el-checkbox>
            <div v-if="!canSaveCaseResponse" class="save-case-hint">当前没有响应，保存后响应为空。</div>
          </el-form-item>
        </el-form>
        <template #footer>
          <el-button :disabled="savingCase" @click="saveCaseDialogVisible = false">取消</el-button>
          <el-button type="primary" :loading="savingCase" @click="confirmSaveAsCase">保存</el-button>
        </template>
      </el-dialog>

      <!-- 测试结果对话框 -->
      <el-dialog
        v-model="testResultDialogVisible"
        title="测试结果"
        width="900px"
        :close-on-click-modal="false"
      >
        <div v-if="testResult" class="test-result">
          <!-- 基本信息 -->
          <div class="result-header">
            <el-tag :type="testResult.success ? 'success' : 'danger'" size="large">
              {{ testResult.success ? '成功' : '失败' }}
            </el-tag>
            <span class="duration">耗时: {{ testResult.duration }}s</span>
            <span class="timestamp">{{ testResult.timestamp }}</span>
          </div>

          <!-- 请求信息 -->
          <el-divider content-position="left">请求信息</el-divider>
          <el-descriptions :column="2" border size="small">
            <el-descriptions-item label="请求方法">
              <el-tag :type="getMethodType(testResult.request.method)" size="small">
                {{ testResult.request.method }}
              </el-tag>
            </el-descriptions-item>
            <el-descriptions-item label="请求URL">
              {{ testResult.request.url }}
            </el-descriptions-item>
          </el-descriptions>
          
          <el-tabs type="border-card" style="margin-top: 15px;">
            <el-tab-pane label="Headers">
              <pre class="json-view">{{ JSON.stringify(testResult.request.headers, null, 2) }}</pre>
            </el-tab-pane>
            <el-tab-pane label="Params">
              <pre class="json-view">{{ JSON.stringify(testResult.request.params, null, 2) }}</pre>
            </el-tab-pane>
            <el-tab-pane label="Body">
              <pre class="json-view">{{ JSON.stringify(testResult.request.body, null, 2) }}</pre>
            </el-tab-pane>
          </el-tabs>

          <!-- 响应信息 -->
          <el-divider content-position="left">响应信息</el-divider>
          <div v-if="testResult.response">
            <el-descriptions :column="3" border size="small">
              <el-descriptions-item label="状态码">
                <el-tag :type="getStatusCodeType(testResult.response.status_code)" size="small">
                  {{ testResult.response.status_code }} {{ testResult.response.status_text }}
                </el-tag>
              </el-descriptions-item>
              <el-descriptions-item label="响应大小">
                {{ formatSize(testResult.response.size) }}
              </el-descriptions-item>
              <el-descriptions-item label="编码">
                {{ testResult.response.encoding || '-' }}
              </el-descriptions-item>
            </el-descriptions>
            
            <el-tabs type="border-card" style="margin-top: 15px;">
              <el-tab-pane label="Response Body">
                <pre class="json-view">{{ formatResponseBody(testResult.response.body) }}</pre>
              </el-tab-pane>
              <el-tab-pane label="Response Headers">
                <pre class="json-view">{{ JSON.stringify(testResult.response.headers, null, 2) }}</pre>
              </el-tab-pane>
            </el-tabs>
          </div>

          <!-- 错误信息 -->
          <div v-if="testResult.error">
            <el-alert
              :title="testResult.error.type"
              type="error"
              :description="testResult.error.message"
              show-icon
              :closable="false"
            />
          </div>

          <!-- 验证结果 -->
          <div v-if="testResult.validation">
            <el-divider content-position="left">验证结果</el-divider>
            <el-alert
              :title="testResult.validation.passed ? '验证通过' : '验证失败'"
              :type="testResult.validation.passed ? 'success' : 'error'"
              show-icon
              :closable="false"
            >
              <ul v-if="testResult.validation.failures && testResult.validation.failures.length > 0">
                <li v-for="(failure, index) in testResult.validation.failures" :key="index">
                  {{ failure }}
                </li>
              </ul>
            </el-alert>
          </div>
        </div>
        
        <template #footer>
          <el-button @click="testResultDialogVisible = false">关闭</el-button>
          <el-button type="primary" @click="retestApi">重新测试</el-button>
        </template>
      </el-dialog>

      <!-- 导入接口对话框 -->
      <import-api-dialog
        v-model="importDialogVisible"
        :project-id="projectId"
        @parsed="handleCurlParsed"
      />

      <!-- 批量导入对话框 -->
      <BatchImportDialog
        v-model="batchImportVisible"
        :project-id="projectId"
        @success="loadTree"
      />

      <!-- 创建/编辑目录对话框 -->
      <el-dialog
        v-model="folderDialogVisible"
        :title="folderDialogTitle"
        width="500px"
        destroy-on-close
      >
        <el-form
          ref="folderFormRef"
          :model="folderForm"
          :rules="{ name: [{ required: true, message: '请输入目录名称', trigger: 'blur' }] }"
          label-width="80px"
        >
          <el-form-item label="目录名称" prop="name">
            <el-input v-model="folderForm.name" placeholder="请输入目录名称" />
          </el-form-item>
          <el-form-item label="目录描述">
            <el-input
              v-model="folderForm.description"
              type="textarea"
              :rows="3"
              placeholder="请输入目录描述"
            />
          </el-form-item>
        </el-form>
        <template #footer>
          <el-button @click="folderDialogVisible = false">取消</el-button>
          <el-button type="primary" @click="submitFolderForm" :loading="submitting">
            确定
          </el-button>
        </template>
      </el-dialog>

      <!-- 移动目录对话框 -->
      <el-dialog
        v-model="moveFolderDialogVisible"
        title="移动目录"
        width="500px"
        destroy-on-close
      >
        <p style="margin-bottom: 12px;">将「{{ movingFolder?.name }}」移动到：</p>
        <el-tree-select
          v-model="moveTargetParentId"
          :data="moveFolderOptions"
          :props="{ children: 'children', label: 'name', value: 'id' }"
          placeholder="选择目标父目录（不选则移到根级）"
          check-strictly
          clearable
          :render-after-expand="false"
          style="width: 100%;"
        />
        <template #footer>
          <el-button @click="moveFolderDialogVisible = false">取消</el-button>
          <el-button type="primary" @click="submitMoveFolder" :loading="submitting">确定</el-button>
        </template>
      </el-dialog>

      <!-- 创建/编辑接口对话框已移除，新建接口直接在右侧详情面板编辑 -->

      <!-- 新建接口保存时选择目录对话框 -->
      <el-dialog
        v-model="saveFolderDialogVisible"
        title="选择保存目录"
        width="500px"
        :close-on-click-modal="!savingApi"
        :close-on-press-escape="!savingApi"
        :show-close="!savingApi"
      >
        <el-form label-width="80px">
          <el-form-item label="目录">
            <el-tree-select
              v-model="selectedSaveFolderId"
              :data="folderTreeOptions"
              :props="{ label: 'label', children: 'children', value: 'value' }"
              placeholder="选择目录（不选则保存到根目录）"
              clearable
              check-strictly
              :render-after-expand="false"
              style="width: 100%"
            />
          </el-form-item>
        </el-form>
        <template #footer>
          <el-button :disabled="savingApi" @click="saveFolderDialogVisible = false">取消</el-button>
          <el-button type="primary" @click="confirmSaveFolder" :loading="savingApi">
            确认
          </el-button>
        </template>
      </el-dialog>
      <!-- 环境变量管理面板（旧组件保留兼容） -->
      <env-variable-panel
        v-model:visible="envPanelVisible"
        :project-id="projectId"
      />
      <!-- 环境管理弹窗（新组件） -->
      <environment-manager
        v-model:visible="envManagerVisible"
        :project-id="projectId"
        :current-env-id="currentEnvId"
        @env-changed="loadEnvironmentList"
      />
    </div>
  </main-layout>
</template>

<script setup>
import { ref, onMounted, onUnmounted, computed, watch, nextTick } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  FolderOpened,
  Folder,
  FolderAdd,
  Connection,
  VideoPlay,
  DocumentChecked,
  DocumentAdd,
  DocumentCopy,
  Search,
  Plus,
  MoreFilled,
  Refresh,
  Upload,
  Download,
  Edit,
  Delete,
  MagicStick,
  Warning,
  Rank
} from '@element-plus/icons-vue'
import { getFolderTree, createFolder, updateFolder, moveTreeNode, deleteFolder, initProjectFolders } from '../api/folder'
import { getApis, createApi, updateApi, deleteApi as deleteApiRequest, getApiCategories, testApi as testApiRequest,
  getApiCase, createApiCase, updateApiCase, deleteApiCase, testApiCase, testApiDraft } from '../api/api'
import { getApiRequestTargetNotice } from '../utils/apiRequestTarget'
import { parseVariableJson } from '../utils/apiVariables'
import { apiCaseRequest, apiCasePayload, apiCaseRequestChanges, rebaseApiCaseAfterSave, apiFieldDescriptions, apiCaseValueEqual,
  apiResourceKey, findApiResource, cloneApiValue } from '../utils/apiCase'
import { useApiDirectoryResize } from '../composables/useApiDirectoryResize'
import MainLayout from '../components/MainLayout.vue'
import ProjectSidebar from '../components/ProjectSidebar.vue'
import ImportApiDialog from '../components/ImportApiDialog.vue'
import BatchImportDialog from '../components/BatchImportDialog.vue'
import ApiTabs from '../components/ApiTabs.vue'
import ApiDetailPanel from '../components/ApiDetailPanel.vue'
import EnvVariablePanel from '../components/EnvVariablePanel.vue'
import EnvironmentManager from '../components/EnvironmentManager.vue'
import { getEnvironments, getPrefixUrls } from '../api/envVariable'
import { getProjectContext } from '../api/project'

const route = useRoute()
const router = useRouter()

const projectId = computed(() => parseInt(route.params.projectId))
const projectName = computed(() => route.query.projectName || '项目详情')

const apiWorkspaceRef = ref(null)
const {
  width: directoryWidth, minWidth: directoryMinWidth, maxWidth: directoryMaxWidth,
  resizing: resizingDirectory, start: startDirectoryResize, move: moveDirectoryResize,
  stop: stopDirectoryResize, reset: resetDirectoryWidth, keydown: handleDirectoryResizeKey,
} = useApiDirectoryResize(apiWorkspaceRef)

const loading = ref(false)
const treeData = ref([])
const treeRef = ref(null)
const savingFolderOrder = ref(false)
let folderDragSnapshot = null
let treeDragPreview = null
let treeDragPreviewFrame = null
let treeLoadVersion = 0
let treeReloadPending = false
const treeProps = {
  children: 'children',
  label: 'name',
  isLeaf: (data) => data.type === 'api_case' || data.type === 'case' || (data.type === 'api' && !data.children?.length)
}

const apis = ref([])
const categories = ref([])
const searchKeyword = ref('')
const filterCategory = ref('')
const filterStatus = ref(null)
const currentFolder = ref(null)
const folderDialogVisible = ref(false)
const folderDialogTitle = ref('新建目录')
const submitting = ref(false)
const folderFormRef = ref(null)
const detailPanelRef = ref(null)

const folderForm = ref({
  id: null,
  name: '',
  description: '',
  parent_id: null
})

// 移动目录相关状态
const moveFolderDialogVisible = ref(false)
const movingFolder = ref(null)
const moveTargetParentId = ref(null)
const moveFolderOptions = ref([])

// 测试结果相关状态
const testResultDialogVisible = ref(false)
const testResult = ref(null)
const testingApi = ref(false)
const savingApi = ref(false)
const savingCase = ref(false)
const saveCaseDialogVisible = ref(false)
const saveCaseName = ref('')
const saveCaseNameError = ref('')
const saveCaseResponse = ref(true)
const saveCaseSourceTabId = ref(null)
const saveCaseSourceTab = computed(() => openTabs.value.find(tab => tab.id === saveCaseSourceTabId.value))
const canSaveCaseResponse = computed(() => saveCaseSourceTab.value?.responseData?.responseSnapshot != null)

// ===== Tab 管理 =====
const openTabs = ref([])
const activeTabId = ref('')
let tabIdCounter = 0

const activeTab = computed(() => openTabs.value.find(t => t.id === activeTabId.value) || null)
const resourceLoading = ref(false)
const resourceError = ref('')
const treeReady = ref(false)
let nodeSelectionVersion = 0
let pendingTabNavigation = null
let disposed = false

// Only saved resource identifiers belong in shareable URLs; request drafts stay in their tabs.
const syncResourceRoute = async (replace = false) => {
  if (disposed) return
  const query = { ...route.query }
  delete query.api_id
  delete query.case_id
  const tab = activeTab.value
  if (tab && !tab.isNew && tab.rawId) {
    query.api_id = String(tab.type === 'api_case' ? tab.apiId : tab.rawId)
    if (tab.type === 'api_case') query.case_id = String(tab.rawId)
  }
  const location = { path: route.path, query, hash: route.hash }
  const fullPath = router.resolve(location).fullPath
  // Even a navigation back to the current URL must cancel an older pending push.
  if (fullPath === route.fullPath && !pendingTabNavigation) return
  const navigation = { fullPath, tabId: activeTabId.value }
  pendingTabNavigation = navigation
  try {
    await router[replace ? 'replace' : 'push'](location)
  } finally {
    if (pendingTabNavigation === navigation) pendingTabNavigation = null
  }
}

const activateTab = (id, syncRoute = true) => {
  if (disposed) return
  nodeSelectionVersion++
  activeTabId.value = id
  currentFolder.value = null
  resourceLoading.value = false
  resourceError.value = ''
  if (syncRoute) void syncResourceRoute()
}

const caseBreadcrumbs = computed(() => {
  if (activeTab.value?.type !== 'api_case') return []
  const apiId = activeTab.value.apiId
  const findSourcePath = (nodes, ancestors = []) => {
    for (const node of nodes) {
      const crumb = { id: node._node_key || apiResourceKey(node.type, node.raw_id ?? node.id), name: node.name, type: node.type }
      if (node.type === 'api' && String(node.raw_id ?? node.id) === String(apiId)) return [...ancestors, crumb]
      if (node.type === 'folder') {
        const path = findSourcePath(node.children || [], [...ancestors, crumb])
        if (path) return path
      }
    }
    return null
  }
  return findSourcePath(treeData.value) || []
})

// 创建空的 editableApi 数据
const createEmptyApi = () => ({
  ...apiCaseRequest(),
  name: '',
  method: 'GET',
  base_url: '',
  path: '',
  description: '',
  field_descriptions: apiFieldDescriptions(),
  headers: {},
  params: {},
  body: {},
  body_type: 'json',
  prefix_url_id: null,
  status: 1
})

// 创建空的 responseData
const createEmptyResponse = () => ({
  statusCode: 0,
  body: null,
  headers: null,
  info: null,
  duration: null,
  size: null,
  timestamp: null,
  requestInfo: null,
  requestSnapshotUnavailable: false,
  responseSnapshot: null
})

// 从 response_example 还原 responseData（仅还原响应 body）
const buildResponseFromExample = (example) => {
  if (example === undefined || example === null) return createEmptyResponse()
  return {
    ...createEmptyResponse(),
    body: cloneApiValue(example),
    responseSnapshot: { body: cloneApiValue(example), headers: null, status_code: 0 },
  }
}

const buildResponseFromSnapshot = (snapshot) => snapshot == null ? createEmptyResponse() : ({
  ...createEmptyResponse(),
  statusCode: snapshot.status_code ?? 0,
  body: cloneApiValue(snapshot.body),
  bodyRaw: snapshot.body_raw ?? null,
  headers: cloneApiValue(snapshot.headers),
  size: snapshot.size ?? null,
  info: { response: cloneApiValue(snapshot) },
  responseSnapshot: cloneApiValue(snapshot),
})

// 检查 tab 是否被修改
const checkTabModified = (tab) => {
  if (tab.isNew) return true
  if (tab.unsavedResponse != null) return true
  if (!tab._snapshot) return false
  if (tab.folderId !== tab._snapshotFolderId) return true
  if (tab.editableApi._bodyDraftState || tab.editableApi._requestBodyValid === false) return true
  return !apiCaseValueEqual(tab.editableApi, tab._snapshot)
}

// 打开一个已有接口的 tab
const openApiTab = (apiData, syncRoute = true) => {
  // 已有 tab 则切过去
  const type = apiData.type === 'api_case' ? 'api_case' : 'api'
  const rawId = apiData.raw_id ?? apiData.id
  const existing = openTabs.value.find(t => !t.isNew && t.type === type && t.rawId === rawId)
  if (existing) {
    activateTab(existing.id, syncRoute)
    return
  }
  const id = `tab_${++tabIdCounter}`
  const snapshot = {
    ...apiCaseRequest(type === 'api_case' ? apiData.request : apiData),
    name: apiData.name || '',
    description: apiData.description || '',
    field_descriptions: apiFieldDescriptions(apiData.field_descriptions),
    status: apiData.status !== undefined ? apiData.status : 1
  }
  openTabs.value.push({
    id,
    type,
    rawId,
    apiId: type === 'api_case' ? apiData.api_id : rawId,
    folderId: apiData.folder_id,
    name: apiData.name || '未命名接口',
    method: snapshot.method,
    isNew: false,
    modified: false,
    saving: false,
    editableApi: JSON.parse(JSON.stringify(snapshot)),
    _snapshot: snapshot,
    _snapshotFolderId: apiData.folder_id,
    unsavedResponse: null,
    responseData: type === 'api_case' ? buildResponseFromSnapshot(apiData.response_snapshot) : buildResponseFromExample(apiData.response_example),
    apiData // 保留原始数据引用
  })
  activateTab(id, syncRoute)
}

// 打开一个新建接口的 tab
const openNewTab = (folderId = null, editableOverride = null) => {
  const id = `tab_${++tabIdCounter}`
  openTabs.value.push({
    id,
    type: 'api',
    draftId: crypto.randomUUID(),
    rawId: null,
    folderId,
    name: editableOverride?.name || '新建接口',
    method: editableOverride?.method || 'GET',
    isNew: true,
    modified: true,
    saving: false,
    editableApi: { ...createEmptyApi(), ...editableOverride },
    _snapshot: null,
    _snapshotFolderId: null,
    unsavedResponse: null,
    responseData: createEmptyResponse(),
    apiData: null
  })
  activateTab(id)
}

const switchTab = (tabId) => {
  activateTab(tabId)
  // 同步中间栏树选中状态
  const tab = openTabs.value.find(t => t.id === tabId)
  if (tab && tab.rawId && treeRef.value) {
    const node = findNodeById(treeData.value, tab.rawId, tab.type)
    if (node) {
      treeRef.value.setCurrentKey(node._node_key)
    }
  }
}

// 请求配置和新收到的 HTTP 响应都参与未保存状态。
watch(
  () => openTabs.value.map(t => ({ editableApi: t.editableApi, folderId: t.folderId, unsavedResponse: t.unsavedResponse })),
  () => {
    for (const tab of openTabs.value) {
      tab.modified = checkTabModified(tab)
    }
  },
  { deep: true }
)

const closeTab = (tabId) => {
  const idx = openTabs.value.findIndex(t => t.id === tabId)
  if (idx === -1) return
  openTabs.value.splice(idx, 1)
  if (activeTabId.value === tabId) {
    // 激活相邻 tab
    if (openTabs.value.length > 0) {
      activateTab(openTabs.value[Math.min(idx, openTabs.value.length - 1)].id)
    } else {
      activateTab('')
    }
  }
}

const closeOtherTabs = (tabId) => {
  openTabs.value = openTabs.value.filter(t => t.id === tabId)
  activateTab(tabId)
}

const closeLeftTabs = (index) => {
  openTabs.value = openTabs.value.slice(index)
  if (!openTabs.value.find(t => t.id === activeTabId.value)) {
    activateTab(openTabs.value[0]?.id || '')
  }
}

const closeRightTabs = (index) => {
  openTabs.value = openTabs.value.slice(0, index + 1)
  if (!openTabs.value.find(t => t.id === activeTabId.value)) {
    activateTab(openTabs.value[openTabs.value.length - 1]?.id || '')
  }
}

const closeAllTabs = () => {
  openTabs.value = []
  activateTab('')
}

// 导入对话框
const importDialogVisible = ref(false)
const batchImportVisible = ref(false)

// 环境变量面板
const envPanelVisible = ref(false)

// 环境管理弹窗
const envManagerVisible = ref(false)
const environmentList = ref([])
const currentEnvId = ref(null)
const environmentReady = ref(false)
let environmentSelectionVersion = 0

async function loadProjectEnvironment() {
  const requestedProject = projectId.value
  const selectionVersion = environmentSelectionVersion
  try {
    const [environments, configuration] = await Promise.all([
      getEnvironments(requestedProject), getProjectContext(requestedProject),
    ])
    if (disposed || requestedProject !== projectId.value) return
    environmentList.value = environments.data || []
    if (selectionVersion === environmentSelectionVersion) {
      const defaultId = configuration.data?.default_environment_id
      currentEnvId.value = environmentList.value.some(env => env.id === defaultId) ? defaultId : null
      environmentReady.value = true
      await loadCurrentEnvPrefixUrls()
    }
  } catch (error) {
    if (!disposed && requestedProject === projectId.value) {
      ElMessage.error('项目执行配置加载失败，请刷新页面后重试')
    }
  }
}

async function loadEnvironmentList() {
  try {
    const res = await getEnvironments(projectId.value)
    environmentList.value = res.data || []
    if (currentEnvId.value != null && !environmentList.value.some(env => env.id === currentEnvId.value)) {
      handleSwitchEnv(null)
    }
  } catch (e) {
    console.error('加载环境列表失败:', e)
  }
}

function handleSwitchEnv(envId) {
  environmentSelectionVersion += 1
  environmentReady.value = true
  currentEnvId.value = envId || null
  loadCurrentEnvPrefixUrls()
}

// 当前环境的前置 URL 列表（用于在接口详情页回显）
const currentEnvPrefixUrls = ref([])

async function loadCurrentEnvPrefixUrls() {
  if (!currentEnvId.value) {
    currentEnvPrefixUrls.value = []
    return
  }
  try {
    const res = await getPrefixUrls(projectId.value, currentEnvId.value)
    currentEnvPrefixUrls.value = res.data || []
  } catch (e) {
    currentEnvPrefixUrls.value = []
  }
}

// 页面关闭/刷新时，如果有未保存修改的页签则提醒
const handleBeforeUnload = (e) => {
  if (openTabs.value.some(t => t.modified)) {
    e.preventDefault()
    e.returnValue = ''
  }
}

onMounted(() => {
  loadTree()
  loadCategories()
  loadProjectEnvironment()
  
  // 添加 Ctrl+S 快捷键保存
  window.addEventListener('keydown', handleKeyDown)
  window.addEventListener('beforeunload', handleBeforeUnload)
})

// 快捷键处理
const handleKeyDown = (event) => {
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 's') {
    event.preventDefault()
    if (saveCaseDialogVisible.value) {
      confirmSaveAsCase()
      return
    }
    if (saveFolderDialogVisible.value) {
      return
    }
    if (activeTab.value) {
      saveApiChanges()
    }
  }
  if ((event.ctrlKey || event.metaKey) && event.key === 'Enter') {
    event.preventDefault()
    if (activeTab.value) {
      sendRequest()
    }
  }
}

// 组件卸载时清理事件监听
onUnmounted(() => {
  disposed = true
  clearTreeDragPreview()
  nodeSelectionVersion++
  window.removeEventListener('keydown', handleKeyDown)
  window.removeEventListener('beforeunload', handleBeforeUnload)
})

// 加载目录树
const loadTree = async () => {
  // A refresh begun while sorting must read the committed order, not the old one.
  if (savingFolderOrder.value) {
    treeReloadPending = true
    return false
  }
  const version = ++treeLoadVersion
  const requestedProject = projectId.value
  const viewState = captureTreeViewState()
  loading.value = true
  try {
    const res = await getFolderTree(requestedProject)
    if (disposed || version !== treeLoadVersion || requestedProject !== projectId.value) return false
    const initialLoad = !treeReady.value
    treeData.value = injectNodeKeys(res.data || [])
    treeReady.value = true
    await nextTick()
    restoreTreeViewState(viewState)
    if (initialLoad && (route.query.api_id !== undefined || route.query.case_id !== undefined)) void restoreRouteResource()
    if (activeTab.value?.rawId) revealTreeResource(activeTab.value.rawId, activeTab.value.type)
    return true
  } catch (error) {
    if (disposed || version !== treeLoadVersion || requestedProject !== projectId.value) return false
    console.error('加载目录树失败:', error)
    ElMessage.error('加载目录树失败')
    if (!treeReady.value && (route.query.api_id !== undefined || route.query.case_id !== undefined)) {
      resourceLoading.value = false
      resourceError.value = '目录加载失败，暂时无法打开链接中的资源，请重试'
    }
    return false
  } finally {
    if (version === treeLoadVersion) loading.value = false
  }
}

const captureTreeViewState = () => {
  const expandedKeys = []
  const visit = nodes => nodes.forEach(data => {
    if (treeRef.value?.getNode(data._node_key)?.expanded) expandedKeys.push(data._node_key)
    visit(data.children || [])
  })
  visit(treeData.value)
  return { expandedKeys, currentKey: treeRef.value?.getCurrentKey?.() }
}

const restoreTreeViewState = ({ expandedKeys, currentKey }) => {
  if (disposed) return
  expandedKeys.forEach(key => treeRef.value?.getNode(key)?.expand())
  if (currentKey && treeRef.value?.getNode(currentKey)) treeRef.value.setCurrentKey(currentKey)
}

const isSortableFolder = data => data?.type === 'folder' && !data.is_virtual && Number.isInteger(data.raw_id) && data.raw_id > 0
const isDraggableResource = data => isSortableFolder(data)
  || (['api', 'api_case'].includes(data?.type) && Number.isInteger(data.raw_id) && data.raw_id > 0)
const dragHint = data => !isDraggableResource(data) ? undefined : ({
  folder: '拖动到目录前后可排序，放在目录上可移入',
  api: '拖动到目录可移动接口，拖到接口前后可排序',
  api_case: '仅支持在所属接口内拖动排序',
}[data.type])
const allowFolderDrag = node => !loading.value && !savingFolderOrder.value && !savingApi.value && !savingCase.value
  && isDraggableResource(node?.data)
const dropPosition = type => ({ prev: 'before', next: 'after', before: 'before', after: 'after', inner: 'inner' }[type])
const sameResource = (left, right) => left?.type === right?.type && left?.raw_id === right?.raw_id
const containsResource = (parent, target) => sameResource(parent, target)
  || (parent.children || []).some(child => containsResource(child, target))

// Use resource identity and ownership, not ElTree's temporary parent pointers.
const dropIntent = (source, target, type) => {
  const position = dropPosition(type)
  if (!position || !isDraggableResource(source) || !target || sameResource(source, target)) return null
  const targetFolder = isSortableFolder(target)
  const uncategorized = target.type === 'folder' && target.is_virtual && target.raw_id === 0
  if (source.type === 'folder') {
    if (!targetFolder || containsResource(source, target)) return null
  } else if (source.type === 'api') {
    if (position === 'inner' ? !(targetFolder || uncategorized) : target.type !== 'api') return null
  } else {
    // Crossing the owning API is deliberately a no-op, even when released on a folder.
    if (!Number.isInteger(source.api_id) || source.api_id <= 0) return null
    if (position === 'inner' ? !(target.type === 'api' && source.api_id === target.raw_id)
      : !(target.type === 'api_case' && source.api_id === target.api_id)) return null
  }
  return { kind: source.type, id: source.raw_id, target_kind: target.type,
    target_id: uncategorized ? null : target.raw_id, position }
}
const allowFolderDrop = (draggingNode, dropNode, type) => allowFolderDrag(draggingNode)
  && !!dropIntent(draggingNode.data, dropNode?.data, type)

const treeEntry = (nodes, identity, parent = null) => {
  for (const data of nodes) {
    if (sameResource(data, identity)) return { data, parent, siblings: nodes }
    const found = treeEntry(data.children || [], identity, data)
    if (found) return found
  }
  return null
}
const dropPlan = (snapshot, draggingNode, dropNode, type) => {
  const source = treeEntry(snapshot.tree, draggingNode.data)
  const target = treeEntry(snapshot.tree, dropNode?.data)
  const payload = source && target && dropIntent(source.data, target.data, type)
  if (!payload) return null
  const destination = payload.position === 'inner' ? target.data : target.parent
  const siblings = (payload.position === 'inner' ? target.data.children || [] : target.siblings)
    .filter(data => data.type === source.data.type && !data.is_virtual)
  const before = siblings.map(data => data.raw_id)
  const after = before.filter(id => id !== source.data.raw_id)
  const index = payload.position === 'inner' ? after.length
    : after.indexOf(target.data.raw_id) + (payload.position === 'after' ? 1 : 0)
  after.splice(index, 0, source.data.raw_id)
  return { payload, source: source.data, destination,
    unchanged: source.parent === destination && before.length === after.length && before.every((id, i) => id === after[i]) }
}
const restoreDragSnapshot = async snapshot => {
  treeData.value = snapshot.tree
  await nextTick()
  restoreTreeViewState(snapshot.view)
}
const clearTreeDragPreview = () => {
  if (treeDragPreviewFrame !== null) cancelAnimationFrame(treeDragPreviewFrame)
  treeDragPreviewFrame = null
  treeDragPreview?.remove()
  treeDragPreview = null
}
const setTreeDragPreview = event => {
  if (!event?.dataTransfer?.setDragImage) return
  const row = event.target?.closest?.('.el-tree-node')?.querySelector(':scope > .el-tree-node__content .node-content')
  if (!row) return
  const bounds = row.getBoundingClientRect()
  const preview = row.cloneNode(true)
  preview.classList.add('tree-drag-preview')
  preview.setAttribute('aria-hidden', 'true')
  preview.removeAttribute('title')
  preview.querySelectorAll('[title]').forEach(element => element.removeAttribute('title'))
  Object.assign(preview.style, {
    width: `${Math.min(bounds.width, 240)}px`,
    left: `${bounds.left}px`, top: `${bounds.top}px`,
    fontFamily: getComputedStyle(row).fontFamily,
  })
  document.body.appendChild(preview)
  treeDragPreview = preview
  // Capture only this translucent row, never an expanded folder's whole subtree.
  event.dataTransfer.setDragImage(preview, 12, -10)
  // Keep it rendered for the native snapshot, then remove it before the next paint.
  treeDragPreviewFrame = requestAnimationFrame(clearTreeDragPreview)
}
const handleFolderDragStart = (node, event) => {
  clearTreeDragPreview()
  folderDragSnapshot = allowFolderDrag(node) ? {
    projectId: projectId.value,
    tree: cloneApiValue(treeData.value),
    view: captureTreeViewState(),
    droppedOn: null,
  } : null
  if (folderDragSnapshot) setTreeDragPreview(event)
}
const captureTreeDrop = event => {
  if (!folderDragSnapshot) return
  folderDragSnapshot.droppedOn = event.target?.closest?.('.el-tree-node')?.getAttribute('data-key') ?? null
}
const handleFolderDragEnd = (_draggingNode, dropNode, type) => {
  clearTreeDragPreview()
  // Element Plus emits drag-end before node-drop, after mutating its tree.
  const snapshot = folderDragSnapshot
  if (!snapshot) return
  if (!dropNode || !dropPosition(type)) folderDragSnapshot = null
  else if (snapshot.droppedOn !== dropNode.data._node_key) {
    // Dragend also fires outside the tree or after Escape. ElTree retains the
    // last hovered target, so only an actual drop on that row may change data.
    folderDragSnapshot = null
    void restoreDragSnapshot(snapshot)
  }
}
const updateMovedMetadata = plan => {
  const row = findApiResource(treeData.value, plan.source.raw_id, plan.source.type)
  const folderId = plan.destination?.is_virtual ? null : plan.destination?.raw_id ?? null
  if (row && plan.source.type === 'folder') row.parent_id = folderId
  if (plan.source.type !== 'api') return
  if (row) row.folder_id = folderId
  for (const tab of openTabs.value) {
    if (tab.isNew || tab.apiId !== plan.source.raw_id) continue
    // Moving an API only changes its location; unsaved request/response edits stay intact.
    tab.folderId = folderId
    tab._snapshotFolderId = folderId
    if (tab.apiData) tab.apiData = { ...tab.apiData, folder_id: folderId }
    tab.modified = checkTabModified(tab)
  }
}
const handleFolderDrop = async (draggingNode, dropNode, type) => {
  const snapshot = folderDragSnapshot
  folderDragSnapshot = null
  if (!snapshot || savingFolderOrder.value || disposed || snapshot.projectId !== projectId.value) return
  const plan = dropPlan(snapshot, draggingNode, dropNode, type)
  if (!plan || plan.unchanged) {
    await restoreDragSnapshot(snapshot)
    return
  }

  savingFolderOrder.value = true
  ++treeLoadVersion
  if (plan.payload.position === 'inner' && dropNode.data._node_key) snapshot.view.expandedKeys.push(dropNode.data._node_key)
  await nextTick()
  restoreTreeViewState(snapshot.view)
  try {
    const response = await moveTreeNode(snapshot.projectId, plan.payload)
    if (disposed || snapshot.projectId !== projectId.value) return
    if (response.data?.changed === false) await restoreDragSnapshot(snapshot)
    else updateMovedMetadata(plan)
    savingFolderOrder.value = false
    treeReloadPending = false
    const reloaded = await loadTree()
    if (disposed) return
    if (reloaded) {
      restoreTreeViewState(snapshot.view)
      if (response.data?.changed !== false) ElMessage.success('拖动结果已保存')
    } else ElMessage.warning('拖动结果已保存，目录刷新失败，请刷新重试')
  } catch (error) {
    if (disposed || snapshot.projectId !== projectId.value) return
    await restoreDragSnapshot(snapshot)
    if ([404, 409].includes(error.response?.status)) {
      savingFolderOrder.value = false
      treeReloadPending = false
      const reloaded = await loadTree()
      if (!disposed) ElMessage.warning(reloaded ? '目录内容已发生变化，已刷新，请重新拖动' : '目录内容已发生变化，请刷新后重新拖动')
    } else ElMessage.error('拖动保存失败，已恢复原位置，请重试')
  } finally {
    savingFolderOrder.value = false
    if (treeReloadPending && !disposed && snapshot.projectId === projectId.value) {
      treeReloadPending = false
      await loadTree()
    }
  }
}

// 加载接口列表
const loadApis = async () => {
  loading.value = true
  try {
    const params = {}
    if (searchKeyword.value) params.keyword = searchKeyword.value
    if (filterCategory.value) params.category = filterCategory.value
    if (filterStatus.value !== null) params.status = filterStatus.value
    
    const res = await getApis(projectId.value, params)
    apis.value = res.data || []
  } catch (error) {
    console.error('加载接口失败:', error)
  } finally {
    loading.value = false
  }
}

// 加载分类列表
const loadCategories = async () => {
  try {
    const res = await getApiCategories(projectId.value)
    categories.value = res.data || []
  } catch (error) {
    console.error('加载分类失败:', error)
  }
}

// 搜索
const handleSearch = () => {
  loadApis()
}

// HTTP方法类型
const getMethodType = (method) => {
  const typeMap = {
    GET: 'success',
    POST: 'primary',
    PUT: 'warning',
    DELETE: 'danger',
    PATCH: 'info'
  }
  return typeMap[method] || 'info'
}

// 树节点点击
const handleNodeClick = async (data) => {
  const selection = data.type === 'folder' ? nodeSelectionVersion : ++nodeSelectionVersion
  if (data.type === 'api') {
    openApiTab(data)
    currentFolder.value = null
  } else if (data.type === 'api_case') {
    currentFolder.value = null
    const existing = openTabs.value.find(tab => tab.type === 'api_case' && tab.rawId === data.raw_id)
    if (existing) {
      switchTab(existing.id)
      return
    }
    try {
      const response = await getApiCase(projectId.value, data.api_id, data.raw_id)
      if (selection !== nodeSelectionVersion) return
      openApiTab({ ...data, ...response.data, id: data.id, type: 'api_case', raw_id: data.raw_id })
    } catch (error) {
      if (selection !== nodeSelectionVersion || disposed) return
      console.error('加载接口用例失败:', error)
      ElMessage.error('加载接口用例失败，请重试')
    }
  } else if (data.type === 'folder') {
    currentFolder.value = data
  }
}

// 点击整行时由 el-tree 自动 toggle 展开（expand-on-click-node="true"），
// 这里不再手动处理展开逻辑，仅保留业务点击。

// 给树上每个节点注入跨类型唯一的 key（type_rawId）
// 因为 folder/api/case 各自的 raw_id 来自不同表，仅用 raw_id 会撞 → setCurrentKey 等会跳错节点
const injectNodeKeys = (nodes) => {
  for (const n of nodes) {
    n._node_key = apiResourceKey(n.type, n.raw_id ?? n.id)
    if (n.children && n.children.length) injectNodeKeys(n.children)
  }
  return nodes
}

// 获取节点统计信息
const getNodeStats = (node) => {
  if (!node.children || node.children.length === 0) return '0'
  
  let folderCount = 0
  let apiCount = 0
  let caseCount = 0
  
  const countChildren = (children) => {
    for (const child of children) {
      if (child.type === 'folder') {
        folderCount++
        if (child.children) {
          countChildren(child.children)
        }
      } else if (child.type === 'api') {
        apiCount++
        if (child.children) {
          countChildren(child.children)
        }
      } else if (child.type === 'case' || child.type === 'api_case') {
        caseCount++
      }
    }
  }
  
  countChildren(node.children)
  
  const parts = []
  if (folderCount > 0) parts.push(`${folderCount}目录`)
  if (apiCount > 0) parts.push(`${apiCount}接口`)
  if (caseCount > 0) parts.push(`${caseCount}用例`)
  
  return parts.join(', ') || '0'
}

// 接口操作
const handleApiAction = (command, api) => {
  switch (command) {
    case 'copy':
      copyApi(api)
      break
    case 'delete':
      deleteApiConfirm(api)
      break
  }
}

// 复制接口：复制所有字段并打开新 tab
const copyApi = (api) => {
  const copiedApi = {
    name: (api.name || '') + ' copy',
    method: api.method || 'GET',
    base_url: api.base_url || '',
    path: api.path || '',
    description: api.description || '',
    field_descriptions: apiFieldDescriptions(api.field_descriptions),
    headers: JSON.parse(JSON.stringify(api.headers || {})),
    params: JSON.parse(JSON.stringify(api.params || {})),
    body: JSON.parse(JSON.stringify(api.body || {})),
    body_type: api.body_type || 'json',
    status: api.status !== undefined ? api.status : 1
  }
  openNewTab(api.folder_id || null, copiedApi)
}

// 删除接口确认
const deleteApiConfirm = (api) => {
  ElMessageBox.confirm(
    `确定要删除接口"${api.name}"吗？`,
    '删除确认',
    {
      confirmButtonText: '确定',
      cancelButtonText: '取消',
      type: 'warning'
    }
  ).then(async () => {
    try {
      await deleteApiRequest(projectId.value, api.raw_id)
      ElMessage.success('删除成功')
      // 关闭对应的 tab
      for (const tab of [...openTabs.value]) {
        if ((tab.type === 'api' && tab.rawId === api.raw_id) ||
            (tab.type === 'api_case' && tab.apiId === api.raw_id)) closeTab(tab.id)
      }
      await loadTree()
    } catch (error) {
      console.error('删除失败:', error)
    }
  }).catch(() => {})
}

const deleteApiCaseConfirm = async (apiCase) => {
  try {
    await ElMessageBox.confirm(`确定要删除用例"${apiCase.name}"吗？`, '删除用例', {
      confirmButtonText: '删除', cancelButtonText: '取消', type: 'warning'
    })
    const caseId = apiCase.raw_id ?? apiCase.id
    await deleteApiCase(projectId.value, apiCase.api_id, caseId)
    for (const tab of [...openTabs.value]) {
      if (tab.type === 'api_case' && tab.rawId === caseId) closeTab(tab.id)
    }
    ElMessage.success('用例已删除')
    await loadTree()
  } catch (error) {
    if (error !== 'cancel' && error !== 'close') console.error('删除接口用例失败:', error)
  }
}

// 树节点右键菜单
const handleNodeContextMenu = (event, data) => {
  event.preventDefault()
  // 可以在这里实现右键菜单
}

// 添加操作
const handleAddAction = (command) => {
  if (command === 'folder') {
    showCreateFolderDialog()
  } else if (command === 'api') {
    showCreateDialog()
  } else if (command === 'importCurl') {
    importDialogVisible.value = true
  } else if (command === 'batchImport') {
    batchImportVisible.value = true
  }
}

// cURL解析成功后，在右侧面板打开编辑（不立即调用后端）
const handleCurlParsed = (parsed) => {
  const editableOverride = {
    name: parsed.name || '',
    method: parsed.method || 'GET',
    base_url: parsed.base_url || '',
    path: parsed.path || '',
    description: '',
    headers: parsed.headers || {},
    params: parsed.params || {},
    body: Object.prototype.hasOwnProperty.call(parsed, 'body') ? parsed.body : {},
    body_type: parsed.body_type || 'json',
    status: 1
  }
  openNewTab(currentFolder.value?.raw_id ?? null, editableOverride)
  ElMessage.success('cURL 已导入，可直接发送调试，点击“保存接口”或按 Ctrl/⌘+S 保存')
}

// 目录操作
const handleFolderAction = (command, folder) => {
  switch (command) {
    case 'addFolder':
      showCreateFolderDialog(folder.raw_id)
      break
    case 'addApi':
      showCreateDialog(folder.raw_id)
      break
    case 'rename':
      renameFolderDialog(folder)
      break
    case 'move':
      showMoveFolderDialog(folder)
      break
    case 'delete':
      deleteFolderConfirm(folder)
      break
  }
}

// 初始化目录
const initFolders = async () => {
  try {
    await ElMessageBox.confirm(
      '这将为项目创建默认目录结构，并智能分配现有接口到相应目录。确定继续吗？',
      '初始化目录',
      {
        confirmButtonText: '确定',
        cancelButtonText: '取消',
        type: 'info'
      }
    )
    
    loading.value = true
    const res = await initProjectFolders(projectId.value)
    ElMessage.success(res.message || '初始化成功')
    loadTree()
  } catch (error) {
    if (error !== 'cancel') {
      console.error('初始化失败:', error)
    }
  } finally {
    loading.value = false
  }
}

// 显示创建目录对话框
const showCreateFolderDialog = (parentId = null) => {
  folderDialogTitle.value = parentId ? '新建子目录' : '新建目录'
  folderForm.value = {
    id: null,
    name: '',
    description: '',
    parent_id: parentId
  }
  folderDialogVisible.value = true
  nextTick(() => {
    folderFormRef.value?.clearValidate()
  })
}

// 重命名目录
const renameFolderDialog = (folder) => {
  folderDialogTitle.value = '重命名目录'
  folderForm.value = {
    id: folder.raw_id,
    name: folder.name,
    description: folder.description,
    parent_id: folder.parent_id
  }
  folderDialogVisible.value = true
}

// 移动目录
const showMoveFolderDialog = (folder) => {
  movingFolder.value = folder
  moveTargetParentId.value = folder.parent_id || null
  // 构建可选目录列表，排除自身及其子目录
  const folderId = folder.raw_id || folder.id
  const filterSelfAndChildren = (nodes) => {
    return nodes
      .filter(n => n.type === 'folder' && (n.raw_id || n.id) !== folderId)
      .map(n => ({
        id: n.raw_id || n.id,
        name: n.name,
        children: n.children ? filterSelfAndChildren(n.children) : []
      }))
  }
  moveFolderOptions.value = filterSelfAndChildren(treeData.value)
  moveFolderDialogVisible.value = true
}

const submitMoveFolder = async () => {
  if (!movingFolder.value) return
  const folderId = movingFolder.value.raw_id || movingFolder.value.id
  submitting.value = true
  try {
    await updateFolder(projectId.value, folderId, { parent_id: moveTargetParentId.value })
    ElMessage.success('移动成功')
    moveFolderDialogVisible.value = false
    loadTree()
  } catch (error) {
    console.error('移动失败:', error)
    ElMessage.error('移动失败')
  } finally {
    submitting.value = false
  }
}

// 提交目录表单
const submitFolderForm = async () => {
  if (!folderFormRef.value) return
  
  await folderFormRef.value.validate(async (valid) => {
    if (!valid) return
    
    submitting.value = true
    try {
      if (folderForm.value.id) {
        await updateFolder(projectId.value, folderForm.value.id, folderForm.value)
        ElMessage.success('更新成功')
      } else {
        await createFolder(projectId.value, folderForm.value)
        ElMessage.success('创建成功')
      }
      folderDialogVisible.value = false
      loadTree()
    } catch (error) {
      console.error('操作失败:', error)
    } finally {
      submitting.value = false
    }
  })
}

// 删除目录确认
const deleteFolderConfirm = (folder) => {
  ElMessageBox.confirm(
    `确定要删除目录"${folder.name}"吗？`,
    '删除确认',
    {
      confirmButtonText: '确定',
      cancelButtonText: '取消',
      type: 'warning'
    }
  ).then(async () => {
    try {
      await deleteFolder(projectId.value, folder.raw_id)
      ElMessage.success('删除成功')
      loadTree()
    } catch (error) {
      console.error('删除失败:', error)
    }
  }).catch(() => {})
}

// 选择接口
const selectApi = (api) => {
  openApiTab(api)
}

// 标记当前是否为新建模式（未保存到后端的新接口）
const isNewApi = computed(() => activeTab.value?.isNew || false)

// 新建接口：打开新 tab
const showCreateDialog = (folderId = null) => {
  openNewTab(folderId)
}

// 提交表单（已移除弹窗，新建和编辑都在右侧面板通过 saveApiChanges 完成）

// 删除当前接口
const deleteCurrentApi = () => {
  if (!activeTab.value || activeTab.value.isNew) return
  const tab = activeTab.value
  const data = { ...tab.apiData, raw_id: tab.rawId, name: tab.editableApi.name, api_id: tab.apiId }
  return tab.type === 'api_case' ? deleteApiCaseConfirm(data) : deleteApiConfirm(data)
}

const validateExecutionEditor = tab => {
  if (!environmentReady.value) {
    ElMessage.warning('请等待项目执行配置加载完成；加载失败时请刷新重试')
    return false
  }

  // Clicks and shortcuts share this gate; never submit a stale valid Body while
  // the editor contains a pending or invalid draft.
  if (tab?.id === activeTabId.value) detailPanelRef.value?.flushEditors?.()
  const draft = tab?.editableApi?._bodyDraftState
  if (draft && draft.mode === tab.editableApi.body_type && apiCaseValueEqual(draft.baseline, tab.editableApi.body)) {
    try {
      tab.editableApi.body = draft.mode === 'raw' ? draft.text : parseVariableJson(draft.text)
      delete tab.editableApi._bodyDraftState
      delete tab.editableApi._requestBodyValid
    } catch { tab.editableApi._requestBodyValid = false }
  }
  if (tab?.editableApi?._requestBodyValid === false) {
    ElMessage.warning('请先修正请求体的 JSON 格式；值中可直接使用 {{user_id}} 变量引用')
    return false
  }
  if (tab?.editableApi?._executionConfigValid === false) {
    ElMessage.warning('请先修正断言配置中的 JSON 格式错误')
    return false
  }
  return true
}

const sendTabRequest = (tab, editableApi = tab.editableApi, environmentId = currentEnvId.value) => {
  const environment_id = environmentId ?? null
  const options = { includeRequestSnapshot: true }
  if (tab.isNew) {
    return testApiDraft(projectId.value, { ...apiCaseRequest(editableApi), environment_id },
      { ...options, draftId: tab.draftId })
  }
  return tab.type === 'api_case'
    ? testApiCase(projectId.value, tab.apiId, tab.rawId, {
      request: apiCaseRequestChanges(editableApi, tab._snapshot), environment_id,
    }, options)
    : testApiRequest(projectId.value, tab.rawId, { ...apiCaseRequest(editableApi), environment_id }, options)
}

// 测试接口
const testApi = async () => {
  if (testingApi.value) return
  if (!validateExecutionEditor(activeTab.value)) return
  if (!activeTab.value || activeTab.value.isNew) {
    ElMessage.warning('请先保存接口')
    return
  }
  
  const tab = activeTab.value
  const targetNotice = tab.type === 'api_case' ? null : getApiRequestTargetNotice(tab.editableApi, currentEnvId.value)
  if (targetNotice) {
    ElMessage.info(targetNotice)
    return
  }

  testingApi.value = true
  try {
    const res = await sendTabRequest(tab)
    
    if (res.data?.execution_status === 'not_executed') {
      ElMessage.warning(res.data.error?.message || '未发送：请检查接口请求配置')
      return
    }

    testResult.value = res.data
    testResultDialogVisible.value = true
  } catch (error) {
    console.error('测试失败:', error)
    ElMessage.error('测试失败: ' + (error.message || '未知错误'))
  } finally {
    testingApi.value = false
  }
}

// 新增：发送请求（使用可编辑的数据）
const sendRequest = async () => {
  if (!validateExecutionEditor(activeTab.value)) return
  if (testingApi.value || (activeTab.value?.isNew && savingApi.value) || savingCase.value || saveCaseDialogVisible.value || saveFolderDialogVisible.value) return
  if (!activeTab.value) {
    ElMessage.warning('请先选择一个接口')
    return
  }
  
  const tab = activeTab.value
  const submittedEditable = cloneApiValue(tab.editableApi)
  const environmentId = currentEnvId.value
  const targetNotice = tab.type === 'api_case' ? null : getApiRequestTargetNotice(submittedEditable, environmentId)
  if (targetNotice) {
    ElMessage.info(targetNotice)
    return
  }

  testingApi.value = true
  const startTime = Date.now()
  
  try {
    if (disposed || !openTabs.value.includes(tab)) return
    const res = await sendTabRequest(tab, submittedEditable, environmentId)
    
    if (res.data?.execution_status === 'not_executed') {
      ElMessage.warning(res.data.error?.message || '未发送：请检查接口请求配置')
      return
    }

    const duration = ((Date.now() - startTime) / 1000).toFixed(2) + 's'
    // Only the transport can supply resolved variables, auth and exact body
    // bytes. Never reconstruct this request from a draft or stored redaction.
    const requestInfo = res.data?.request_snapshot_available === true
      ? cloneApiValue(res.data.request_snapshot) : null
    const requestSnapshotUnavailable = requestInfo == null
    
    if (res.data && res.data.response) {
      tab.unsavedResponse = cloneApiValue(res.data.response)
      tab.responseData = {
        responseSnapshot: cloneApiValue(res.data.response),
        statusCode: res.data.response.status_code ?? 0,
        body: res.data.response.body,
        bodyRaw: res.data.response.body_raw || null,
        headers: res.data.response.headers,
        info: res.data,
        duration,
        size: res.data.response.size,
        timestamp: new Date().toLocaleString(),
        requestInfo,
        requestSnapshotUnavailable,
      }
    } else if (res.data && (res.data.error || res.data.scripts?.length)) {
      // 请求发出但连接失败等错误
      tab.unsavedResponse = null
      tab.responseData = {
        responseSnapshot: null,
        statusCode: 0,
        body: res.data.error?.message || '前置检查未通过，请查看校验结果',
        headers: null,
        info: res.data,
        duration: (res.data.duration || 0) + 's',
        size: 0,
        timestamp: new Date().toLocaleString(),
        requestInfo,
        requestSnapshotUnavailable,
        error: res.data.error
      }
      if (res.data.error) ElMessage.error(res.data.error.type + ': ' + res.data.error.message)
      else ElMessage.warning('前置检查未通过，请查看校验结果')
    } else {
      throw new Error('响应数据格式错误')
    }
  } catch (error) {
    console.error('请求失败:', error)
    tab.unsavedResponse = null
    tab.responseData = {
      responseSnapshot: null,
      statusCode: error.response?.status || 500,
      body: error.message || '请求失败',
      headers: null,
      info: null,
      duration: ((Date.now() - startTime) / 1000).toFixed(2) + 's',
      size: null,
      timestamp: new Date().toLocaleString(),
      requestInfo: null,
      requestSnapshotUnavailable: true,
    }
    ElMessage.error('请求失败: ' + (error.message || '未知错误'))
  } finally {
    testingApi.value = false
  }
}

// 新增：选择目录对话框（用于新建接口保存时选择目录）
const saveFolderDialogVisible = ref(false)
const selectedSaveFolderId = ref(null)
const saveFolderSourceTabId = ref(null)

// 获取树形目录列表（用于 el-tree-select 层级展示）
const folderTreeOptions = computed(() => {
  const buildOptions = (nodes) => {
    const result = []
    for (const node of nodes) {
      if (node.type === 'folder') {
        const option = {
          value: node.raw_id,
          label: node.name,
          children: node.children ? buildOptions(node.children) : []
        }
        result.push(option)
      }
    }
    return result
  }
  return buildOptions(treeData.value)
})

// 新增：保存接口修改
const saveApiChanges = async () => {
  if (savingApi.value || savingCase.value || savingFolderOrder.value) return
  if (!validateExecutionEditor(activeTab.value)) return
  if (!activeTab.value) {
    ElMessage.warning('请先选择一个接口')
    return
  }
  
  const tab = activeTab.value
  if (!tab.editableApi.name || !tab.editableApi.name.trim()) {
    ElMessage.warning(tab.type === 'api_case' ? '请输入用例名称' : '请输入接口名称')
    return
  }
  
  if (tab.type === 'api_case') {
    await doUpdateApiCase(tab)
  } else if (tab.isNew) {
    selectedSaveFolderId.value = tab.folderId ?? null
    saveFolderSourceTabId.value = tab.id
    saveFolderDialogVisible.value = true
  } else {
    await doUpdateApi()
  }
}

// 确认选择目录后创建接口
const confirmSaveFolder = async () => {
  if (!saveFolderDialogVisible.value) return
  const tab = openTabs.value.find(tab => tab.id === saveFolderSourceTabId.value)
  if (!tab) {
    ElMessage.warning('待保存接口已关闭，请重新打开后保存')
    return
  }
  if (await doCreateApi(tab, selectedSaveFolderId.value)) saveFolderDialogVisible.value = false
}

// 执行创建接口
const doCreateApi = async (tab, folderId = tab?.folderId) => {
  if (!validateExecutionEditor(tab)) return false
  if (disposed || savingApi.value || !tab?.isNew) return false
  if (!tab.editableApi.name?.trim()) {
    ElMessage.warning('请输入接口名称')
    return false
  }
  const savedEditable = cloneApiValue(tab.editableApi)
  const originalFolderId = tab.folderId
  const savedFolderId = folderId ?? null
  const savedResponse = tab.unsavedResponse
  savingApi.value = true
  tab.saving = true
  try {
    const newApiData = {
      ...apiCaseRequest(savedEditable),
      name: savedEditable.name,
      description: savedEditable.description,
      field_descriptions: apiFieldDescriptions(savedEditable.field_descriptions),
      status: savedEditable.status,
      ...(savedResponse != null ? { response_example: cloneApiValue(savedResponse.body) } : {}),
      category: '',
      folder_id: savedFolderId
    }
    
    const res = await createApi(projectId.value, newApiData)
    if (!res.data?.id) throw new Error('未获取到已保存的接口 ID')
    ElMessage.success('保存成功')
    
    // 更新 tab 状态：从新建变为已有
    tab.isNew = false
    tab.rawId = res.data?.id
    tab.apiId = tab.rawId
    tab.name = tab.editableApi.name
    tab.method = tab.editableApi.method
    tab.apiData = { ...newApiData, ...res.data, type: 'api', raw_id: tab.rawId }
    if (tab.folderId === originalFolderId) tab.folderId = savedFolderId
    if (tab.unsavedResponse === savedResponse) tab.unsavedResponse = null
    tab._snapshot = savedEditable
    tab._snapshotFolderId = savedFolderId
    tab.modified = checkTabModified(tab)
    if (!disposed && activeTabId.value === tab.id) await syncResourceRoute(true)
    
    await loadTree()
    
    // 更新 tab 的 apiData 引用
    if (tab.rawId) {
      const newNode = findNodeById(treeData.value, tab.rawId, tab.type)
      if (newNode) {
        tab.apiData = newNode
      }
    }
    
    // Only submitted values are saved; retain any edits made while creation was in flight.
    await nextTick()
    tab.modified = checkTabModified(tab)
    return true
  } catch (error) {
    console.error('保存失败:', error)
    ElMessage.error('保存接口失败，请重试')
    return false
  } finally {
    tab.saving = false
    savingApi.value = false
  }
}

// 执行更新接口
const doUpdateApi = async () => {
  if (!validateExecutionEditor(activeTab.value)) return
  savingApi.value = true
  const tab = activeTab.value
  tab.saving = true
  const savedEditable = cloneApiValue(tab.editableApi)
  const savedFolderId = tab.folderId
  const savedResponse = tab.unsavedResponse
  try {
    const updateData = {
      ...apiCaseRequest(savedEditable),
      name: savedEditable.name,
      description: savedEditable.description,
      field_descriptions: apiFieldDescriptions(savedEditable.field_descriptions),
      method: savedEditable.method,
      path: savedEditable.path || '',
      base_url: savedEditable.base_url || '',
      headers: savedEditable.headers,
      params: savedEditable.params,
      body: savedEditable.body,
      body_type: savedEditable.body_type,
      assertions: savedEditable.assertions,
      pre_script: savedEditable.pre_script,
      post_script: savedEditable.post_script,
      ...(savedResponse != null ? { response_example: cloneApiValue(savedResponse.body) } : {}),
      prefix_url_id: savedEditable.prefix_url_id || null,
      status: savedEditable.status,
      category: tab.apiData?.category || '',
      folder_id: savedFolderId
    }
    
    await updateApi(projectId.value, tab.rawId, updateData)
    // A newer response may have arrived while this save was in flight.
    if (tab.unsavedResponse === savedResponse) tab.unsavedResponse = null
    ElMessage.success('保存成功')
    
    // 更新 tab 显示信息
    tab.name = tab.editableApi.name
    tab.method = tab.editableApi.method
    
    // 重置编辑器
    if (activeTabId.value === tab.id && detailPanelRef.value) {
      detailPanelRef.value.resetEditors()
    }
    
    await loadTree()
    
    // 更新 apiData 引用
    if (tab.rawId) {
      const updatedNode = findNodeById(treeData.value, tab.rawId, tab.type)
      if (updatedNode) {
        tab.apiData = updatedNode
      }
    }
    
    // Keep edits made during saving dirty; only the submitted values were persisted.
    await nextTick()
    tab._snapshot = savedEditable
    tab._snapshotFolderId = savedFolderId
    tab.modified = checkTabModified(tab)
  } catch (error) {
    console.error('保存失败:', error)
  } finally {
    tab.saving = false
    savingApi.value = false
  }
}

// 辅助函数：在树中查找节点
const findNodeById = findApiResource

const revealTreeResource = (id, type = 'api') => {
  const key = apiResourceKey(type, id)
  const node = treeRef.value?.getNode?.(key)
  for (let parent = node?.parent; parent; parent = parent.parent) parent.expand?.()
  if (type === 'api') node?.expand?.()
  treeRef.value?.setCurrentKey(key)
}

const parseResourceId = value => typeof value === 'string' && /^[1-9]\d*$/.test(value)
  && Number.isSafeInteger(Number(value)) ? Number(value) : null

const restoreRouteResource = async () => {
  if (disposed) return
  // A tab action already activated its resource. In particular, keep an unsaved tab
  // when that action removes the previous resource's URL parameters.
  if (pendingTabNavigation?.fullPath === route.fullPath && pendingTabNavigation.tabId === activeTabId.value) return
  const selection = ++nodeSelectionVersion
  saveFolderDialogVisible.value = false
  // Keep drafts in openTabs, but do not let shortcuts act on the previous resource
  // while a shared link is loading or cannot be opened.
  activeTabId.value = ''
  currentFolder.value = null
  const hasApi = route.query.api_id !== undefined
  const hasCase = route.query.case_id !== undefined
  resourceError.value = ''
  resourceLoading.value = false
  if (!hasApi && !hasCase) {
    treeRef.value?.setCurrentKey(null)
    return
  }
  const apiId = parseResourceId(route.query.api_id)
  const caseId = hasCase ? parseResourceId(route.query.case_id) : null
  if (!apiId || (hasCase && !caseId)) {
    resourceError.value = '资源链接无效，请检查接口和用例 ID'
    treeRef.value?.setCurrentKey(null)
    return
  }
  if (!treeReady.value) {
    resourceLoading.value = true
    return
  }
  const type = hasCase ? 'api_case' : 'api'
  const id = caseId || apiId
  const api = findNodeById(treeData.value, apiId, 'api')
  const node = hasCase ? findNodeById(api?.children || [], caseId, 'api_case') : api
  if (!node || (hasCase && Number(node.api_id) !== apiId)) {
    resourceError.value = '链接中的接口或用例不存在，可能已删除或无权访问'
    treeRef.value?.setCurrentKey(null)
    return
  }
  const existing = openTabs.value.find(tab => !tab.isNew && tab.type === type && tab.rawId === id)
  resourceLoading.value = true
  try {
    if (existing) {
      activateTab(existing.id, false)
    } else {
      const data = hasCase ? (await getApiCase(projectId.value, apiId, caseId)).data : node
      if (selection !== nodeSelectionVersion || disposed) return
      openApiTab({ ...node, ...data, id: node.id, type, raw_id: id }, false)
    }
    await nextTick()
    if (!disposed && activeTab.value?.type === type && activeTab.value?.rawId === id) revealTreeResource(id, type)
  } catch (error) {
    if (selection !== nodeSelectionVersion || disposed) return
    resourceLoading.value = false
    resourceError.value = '资源加载失败，请检查访问权限或稍后重试'
    treeRef.value?.setCurrentKey(null)
  }
}

const retryRouteResource = async () => {
  const wasReady = treeReady.value
  if (await loadTree()) {
    // The first successful tree load restores the initial URL itself.
    if (wasReady) await restoreRouteResource()
  }
}

const showSaveAsCase = () => {
  if (savingApi.value || savingCase.value) return
  const tab = activeTab.value
  if (!tab || tab.type === 'api_case' || tab.isNew || !tab.rawId) return
  if (!validateExecutionEditor(tab)) return
  saveCaseSourceTabId.value = tab.id
  saveCaseName.value = `${tab.editableApi.name || '接口'}用例`.slice(0, 200)
  saveCaseNameError.value = ''
  saveCaseResponse.value = true
  saveCaseDialogVisible.value = true
}

const confirmSaveAsCase = async () => {
  if (savingCase.value || savingApi.value) return
  const name = saveCaseName.value.trim()
  if (!name || name.length > 200) {
    saveCaseNameError.value = !name ? '请输入用例名称' : '用例名称不能超过 200 个字符'
    return
  }
  const tab = saveCaseSourceTab.value
  if (tab?.type === 'api_case' || tab?.isNew) return
  if (!tab) {
    ElMessage.warning('源接口已关闭，请重新打开后保存为用例')
    return
  }
  if (!validateExecutionEditor(tab)) return
  const payload = apiCasePayload(tab, name, saveCaseResponse.value)
  savingCase.value = true
  try {
    if (disposed || !openTabs.value.includes(tab)) return
    const response = await createApiCase(projectId.value, tab.rawId, payload)
    const created = response.data
    saveCaseDialogVisible.value = false
    await loadTree()
    const node = findNodeById(treeData.value, created.id, 'api_case') || {
      ...created, type: 'api_case', id: apiResourceKey('api_case', created.id), raw_id: created.id,
    }
    openApiTab(node)
    await nextTick()
    revealTreeResource(created.id, 'api_case')
    ElMessage.success('用例已保存')
  } catch (error) {
    console.error('保存接口用例失败:', error)
  } finally {
    savingCase.value = false
  }
}

const doUpdateApiCase = async (tab) => {
  if (!validateExecutionEditor(tab)) return
  const savedEditable = cloneApiValue(tab.editableApi)
  const savedResponse = tab.unsavedResponse
  const payload = {
    name: savedEditable.name.trim(), description: savedEditable.description || '',
    field_descriptions: apiFieldDescriptions(savedEditable.field_descriptions),
    status: savedEditable.status ?? 1, request: apiCaseRequestChanges(savedEditable, tab._snapshot),
    ...(savedResponse != null ? { save_response: true, response: cloneApiValue(savedResponse) } : {}),
  }
  savingApi.value = true
  tab.saving = true
  try {
    const response = await updateApiCase(projectId.value, tab.apiId, tab.rawId, payload)
    if (tab.unsavedResponse === savedResponse) tab.unsavedResponse = null
    const rebased = rebaseApiCaseAfterSave(tab.editableApi, savedEditable, response.data)
    if (activeTabId.value === tab.id) detailPanelRef.value?.resetEditors?.()
    tab.editableApi = rebased.editable
    tab.name = tab.editableApi.name
    tab.method = tab.editableApi.method
    tab.apiData = { ...response.data, type: 'api_case', raw_id: tab.rawId, id: apiResourceKey('api_case', tab.rawId) }
    if (response.data.folder_id !== undefined) tab.folderId = response.data.folder_id
    tab._snapshot = rebased.snapshot
    tab._snapshotFolderId = tab.folderId
    tab.modified = checkTabModified(tab)
    await loadTree()
    ElMessage.success('用例已保存')
  } catch (error) {
    console.error('更新接口用例失败:', error)
  } finally {
    tab.saving = false
    savingApi.value = false
  }
}

// 重新测试
const retestApi = async () => {
  testResultDialogVisible.value = false
  await testApi()
}

// 获取状态码类型
const getStatusCodeType = (statusCode) => {
  if (statusCode >= 200 && statusCode < 300) {
    return 'success'
  } else if (statusCode >= 300 && statusCode < 400) {
    return 'info'
  } else if (statusCode >= 400 && statusCode < 500) {
    return 'warning'
  } else if (statusCode >= 500) {
    return 'danger'
  }
  return 'info'
}

// 格式化文件大小
const formatSize = (bytes) => {
  if (!bytes || bytes === 0) return '0 B'
  const k = 1024
  const sizes = ['B', 'KB', 'MB', 'GB']
  const i = Math.floor(Math.log(bytes) / Math.log(k))
  return Math.round(bytes / Math.pow(k, i) * 100) / 100 + ' ' + sizes[i]
}

// 格式化响应体
const formatResponseBody = (body) => {
  if (typeof body === 'string') {
    try {
      return JSON.stringify(JSON.parse(body), null, 2)
    } catch {
      return body
    }
  } else if (typeof body === 'object') {
    return JSON.stringify(body, null, 2)
  }
  return String(body)
}

watch(() => [route.query.api_id, route.query.case_id], restoreRouteResource, { immediate: true })
</script>

<style scoped>
.save-case-hint {
  width: 100%;
  color: var(--el-text-color-secondary);
  font-size: 12px;
  line-height: 1.5;
}

.project-detail-layout {
  --api-font-ui: -apple-system, BlinkMacSystemFont, 'Segoe UI', 'PingFang SC', 'Microsoft YaHei', sans-serif;
  --api-font-mono: 'SFMono-Regular', Menlo, Consolas, monospace;
  display: flex;
  flex: 1;
  min-height: 0;
  overflow-x: auto;
  overflow-y: hidden;
  background: var(--el-bg-color-page);
  font-family: var(--api-font-ui);
  font-size: 14px;
  font-weight: 400;
}

.api-workspace {
  display: flex;
  flex: 1;
  /* At very narrow viewport widths, scroll instead of violating the 240px/50% limits. */
  min-width: 480px;
  min-height: 0;
}

/* 中间栏 */
.middle-panel {
  flex-shrink: 0;
  min-width: 240px;
  max-width: 50%;
  box-sizing: border-box;
  background: var(--el-bg-color);
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

.directory-resizer {
  position: relative;
  flex: 0 0 8px;
  cursor: col-resize;
  touch-action: none;
  user-select: none;
  background: transparent;
  outline: none;
}

.directory-resizer::after {
  content: '';
  position: absolute;
  top: 0;
  bottom: 0;
  left: 3px;
  width: 1px;
  background: var(--el-border-color-light);
  transition: background-color 0.15s;
}

.directory-resizer:hover::after,
.directory-resizer:focus-visible::after,
.directory-resizer.is-resizing::after {
  background: var(--el-color-primary);
}

.panel-header {
  height: 40px;
  padding: 0 8px;
  border-bottom: 1px solid var(--el-border-color-light);
  display: flex;
  align-items: center;
  gap: 8px;
  flex-shrink: 0;
  box-sizing: border-box;
}

/* 搜索框对齐 28px，和 api-tabs 内部元素同高 */
.panel-header :deep(.el-input__wrapper) {
  height: 28px;
  padding: 0 8px;
}

.panel-header :deep(.el-input__inner) {
  height: 28px;
  line-height: 28px;
}

.header-actions {
  display: flex;
  gap: 4px;
}

.header-actions .add-btn {
  width: 28px;
  height: 28px;
  padding: 0;
  border-radius: 6px;
  font-weight: bold;
  font-size: 16px;
}

.filter-bar {
  padding: 8px 12px;
  border-bottom: 1px solid var(--el-border-color-light);
  display: flex;
  gap: 8px;
}

.tree-container {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 4px 0;
  scrollbar-width: thin;
  scrollbar-color: var(--el-border-color-darker) transparent;
}

/* Keep the scrollbar narrow even when the system expands overlay scrollbars on hover. */
@supports selector(::-webkit-scrollbar) {
  .tree-container {
    scrollbar-width: auto;
    scrollbar-color: auto;
  }

  .tree-container::-webkit-scrollbar {
    width: 6px;
    height: 6px;
  }

  .tree-container::-webkit-scrollbar-track {
    background: transparent;
  }

  .tree-container::-webkit-scrollbar-thumb {
    border-radius: 3px;
    background-color: var(--el-border-color-darker);
  }

  .tree-container::-webkit-scrollbar-thumb:hover {
    background-color: var(--el-text-color-placeholder);
  }
}

.tree-node.is-sortable {
  cursor: grab;
}

.tree-node.is-sortable:active {
  cursor: grabbing;
}

.tree-drag-preview {
  position: fixed;
  z-index: 10000;
  height: 32px;
  margin: 0;
  background: transparent;
  opacity: 0.35;
  pointer-events: none;
}

.tree-container :deep(.el-tree-node.is-drop-inner > .el-tree-node__content) {
  outline: 1px solid var(--el-color-primary);
  outline-offset: -1px;
  background-color: var(--el-color-primary-light-9);
}

.tree-node {
  flex: 1;
  min-width: 0;
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding-right: 8px;
}

.node-content {
  display: flex;
  align-items: center;
  gap: 8px;
  flex: 1;
  min-width: 0;
  overflow: hidden;
}

.node-icon {
  flex-shrink: 0;
  color: var(--el-text-color-secondary);
  font-size: 14px;
}

.folder-icon {
  color: var(--el-text-color-secondary);
}

.case-icon {
  color: var(--el-text-color-secondary);
}

.method-tag {
  flex-shrink: 0;
  height: auto;
  padding: 0;
  border: 0;
  border-radius: 0;
  background: transparent;
  font-family: var(--api-font-mono);
  font-size: 12px;
  font-weight: 400;
  line-height: 20px;
}

.node-label {
  min-width: 0;
  font-size: 14px;
  font-weight: 400;
  color: var(--el-text-color-primary);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  flex: 1;
}

.node-count {
  font-size: 12px;
  font-weight: 400;
  color: var(--el-text-color-secondary);
  margin-left: 8px;
  flex-shrink: 0;
}

.node-actions {
  opacity: 0;
  transition: opacity 0.15s;
}

.tree-node:hover .node-actions,
.tree-node:focus-within .node-actions {
  opacity: 1;
}

.action-icon {
  cursor: pointer;
  color: var(--el-text-color-secondary);
  font-size: 14px;
}

.action-icon:hover {
  color: var(--el-text-color-regular);
}

.tree-container :deep(.el-tree-node__content) {
  height: 32px;
  padding: 0 8px;
  border-radius: 0;
}

.tree-container :deep(.el-tree-node__content:hover) {
  background-color: var(--el-fill-color-light);
}

.tree-container :deep(.el-tree-node.is-current > .el-tree-node__content) {
  background-color: var(--el-color-primary-light-9);
}

.tree-container :deep(.el-tree-node__expand-icon:not(.is-leaf)) {
  color: var(--el-text-color-secondary);
}

/* 缩进交回 el-tree 默认（indent=16，inline padding-left 加在 .el-tree-node__content 上）。
   不用 .el-tree-node__children 的 padding-left 做缩进，避免深层级的整行被父容器
   挤窄，hover 阴影才能在所有层级保持等宽。 */
:deep(.el-tree-node__children) {
  padding-left: 0;
}

.api-list {
  flex: 1;
  overflow-y: auto;
  padding: 8px;
}

.api-item {
  padding: 12px;
  margin-bottom: 8px;
  background: var(--el-fill-color-light);
  border-radius: 4px;
  cursor: pointer;
  transition: all 0.3s;
  border: 1px solid transparent;
}

.api-item:hover {
  background: var(--el-color-primary-light-9);
  border-color: var(--el-color-primary-light-7);
}

.api-item.active {
  background: var(--el-color-primary-light-9);
  border-color: var(--el-color-primary);
}

.api-item-header {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 6px;
}

.method-tag {
  flex-shrink: 0;
}

.api-name {
  font-size: 14px;
  font-weight: 500;
  color: var(--el-text-color-primary);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.api-path {
  font-size: 12px;
  color: var(--el-text-color-secondary);
  margin-bottom: 6px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.api-meta {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 12px;
}

.category {
  color: var(--el-text-color-regular);
  background: var(--el-border-color-light);
  padding: 2px 8px;
  border-radius: 3px;
}

/* 右侧栏 */
.right-panel {
  flex: 1;
  min-width: 0;
  min-height: 0;
  background: var(--el-bg-color);
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

.empty-state {
  flex: 1;
  display: flex;
  align-items: center;
  justify-content: center;
}

/* 新的接口详情布局 - 已移至 ApiDetailPanel.vue */

.api-detail {
  flex: 1;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

.detail-header {
  padding: 16px 20px;
  border-bottom: 1px solid var(--el-border-color-light);
  display: flex;
  justify-content: space-between;
  align-items: center;
}

.detail-title {
  display: flex;
  align-items: center;
  gap: 12px;
}

.detail-title h3 {
  margin: 0;
  font-size: 18px;
  color: var(--el-text-color-primary);
}

.detail-actions {
  display: flex;
  gap: 8px;
}

.detail-content {
  flex: 1;
  padding: 20px;
}

.detail-section {
  margin-bottom: 24px;
}

.section-label {
  font-size: 14px;
  font-weight: 600;
  color: var(--el-text-color-primary);
  margin-bottom: 12px;
  padding-left: 8px;
  border-left: 3px solid var(--el-color-primary);
}

.body-type-info {
  margin-bottom: 10px;
}

/* 测试结果样式 */
.test-result {
  max-height: 70vh;
  overflow-y: auto;
}

.result-header {
  display: flex;
  align-items: center;
  gap: 16px;
  margin-bottom: 20px;
  padding: 12px;
  background: var(--el-fill-color-light);
  border-radius: 4px;
}

.duration {
  font-size: 14px;
  color: var(--el-text-color-regular);
  font-weight: 500;
}

.timestamp {
  font-size: 12px;
  color: var(--el-text-color-secondary);
  margin-left: auto;
}

.json-view {
  background: var(--el-fill-color-light);
  padding: 12px;
  border-radius: 4px;
  font-family: 'Courier New', monospace;
  font-size: 13px;
  line-height: 1.6;
  color: var(--el-text-color-primary);
  max-height: 400px;
  overflow: auto;
  margin: 0;
  white-space: pre-wrap;
  word-break: break-all;
}

/* 创建对话框 URL 行样式 */
.url-form-item :deep(.el-form-item__content) {
  flex-wrap: nowrap;
}

.url-line {
  display: flex;
  gap: 6px;
  width: 100%;
  align-items: center;
}

.method-select-mini {
  width: 110px;
  flex-shrink: 0;
}

.base-url-mini {
  width: 180px;
  flex-shrink: 0;
}

.path-mini {
  flex: 1;
}

</style>
