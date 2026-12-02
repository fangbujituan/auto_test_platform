<template>
  <aside class="automation-folder-tree" aria-label="场景用例导航">
    <div class="workspace-heading">
      <h2>自动化测试</h2>
      <span class="workspace-count">{{ scenarioCount }} 个场景</span>
    </div>

    <div class="panel-header">
      <el-input
        v-model="keyword"
        placeholder="搜索场景 / 目录"
        aria-label="搜索场景或目录"
        clearable
        spellcheck="false"
      >
        <template #prefix><el-icon><Search /></el-icon></template>
      </el-input>
      <el-dropdown trigger="click" placement="bottom-start" @command="onAddCommand">
        <el-button type="primary" class="add-btn" aria-label="新建场景用例或目录" title="新建">
          <el-icon><Plus /></el-icon>
        </el-button>
        <template #dropdown>
          <el-dropdown-menu>
            <el-dropdown-item command="automation">
              <el-icon><DocumentAdd /></el-icon>新建场景用例
            </el-dropdown-item>
            <el-dropdown-item command="folder">
              <el-icon><FolderAdd /></el-icon>新建目录
            </el-dropdown-item>
          </el-dropdown-menu>
        </template>
      </el-dropdown>
    </div>

    <button class="section-heading" type="button" :aria-expanded="sectionOpen" aria-controls="scenario-tree" @click="sectionOpen = !sectionOpen">
      <span class="section-icon" aria-hidden="true">TS</span>
      <span>场景用例</span>
      <el-icon class="section-chevron" :class="{ collapsed: !sectionOpen }"><ArrowDown /></el-icon>
    </button>

    <div v-show="sectionOpen" id="scenario-tree" v-loading="loading" class="tree-container">
      <el-tree
        v-if="treeData.length"
        ref="treeRef"
        :data="treeData"
        :props="treeProps"
        node-key="id"
        :current-node-key="currentKey"
        :expand-on-click-node="false"
        :highlight-current="true"
        :default-expand-all="false"
        :filter-node-method="filterNode"
        :indent="16"
        empty-text="没有匹配的场景或目录"
        @node-click="onNodeClick"
      >
        <template #default="{ node, data }">
          <div class="tree-node">
            <div class="node-content">
              <el-icon v-if="data.type === 'folder'" class="node-icon folder-icon">
                <FolderOpened v-if="node.expanded" />
                <Folder v-else />
              </el-icon>
              <span v-else-if="data.type === 'automation'" class="scenario-icon" aria-hidden="true">TS</span>
              <span class="node-label" :title="data.description || data.name">{{ data.name }}</span>
              <span v-if="data.type === 'folder'" class="node-count">({{ countScenarios(data.children) }})</span>
              <span v-if="data.type === 'automation' && data.status === 0" class="disabled-label">禁用</span>
            </div>

            <div class="node-actions" @click.stop>
              <el-dropdown
                v-if="data.type === 'folder' && !data.is_virtual"
                trigger="click"
                @command="(cmd) => onFolderAction(cmd, data)"
              >
                <button type="button" class="action-button" :aria-label="`${data.name}的目录操作`">
                  <el-icon><MoreFilled /></el-icon>
                </button>
                <template #dropdown>
                  <el-dropdown-menu>
                    <el-dropdown-item command="addAutomation">
                      <el-icon><DocumentAdd /></el-icon>新建场景用例
                    </el-dropdown-item>
                    <el-dropdown-item command="addFolder">
                      <el-icon><FolderAdd /></el-icon>新建子目录
                    </el-dropdown-item>
                    <el-dropdown-item command="rename" divided>
                      <el-icon><Edit /></el-icon>重命名
                    </el-dropdown-item>
                    <el-dropdown-item command="delete">
                      <el-icon><Delete /></el-icon>删除目录
                    </el-dropdown-item>
                  </el-dropdown-menu>
                </template>
              </el-dropdown>
              <el-dropdown
                v-else-if="data.type === 'automation'"
                trigger="click"
                @command="(cmd) => onTaskAction(cmd, data)"
              >
                <button type="button" class="action-button" :aria-label="`${data.name}的场景操作`">
                  <el-icon><MoreFilled /></el-icon>
                </button>
                <template #dropdown>
                  <el-dropdown-menu>
                    <el-dropdown-item command="execute">
                      <el-icon><VideoPlay /></el-icon>运行
                    </el-dropdown-item>
                    <el-dropdown-item command="history">
                      <el-icon><Clock /></el-icon>查看运行记录
                    </el-dropdown-item>
                    <el-dropdown-item command="delete" divided>
                      <el-icon><Delete /></el-icon>删除
                    </el-dropdown-item>
                  </el-dropdown-menu>
                </template>
              </el-dropdown>
            </div>
          </div>
        </template>
      </el-tree>

      <div v-if="!loading && !treeData.length" class="tree-empty">
        <span class="empty-icon" aria-hidden="true">TS</span>
        <p>还没有场景用例</p>
        <span>创建场景，组织你的测试步骤</span>
        <el-button type="primary" plain :icon="Plus" @click="emit('add-automation', null)">新建场景用例</el-button>
      </div>
      <div v-else-if="!loading && keyword.trim() && !hasSearchMatch" class="search-empty">
        <el-button link type="primary" @click="keyword = ''">清除搜索</el-button>
      </div>
    </div>
  </aside>
</template>

<script setup>
import { computed, nextTick, ref, watch } from 'vue'
import {
  Search, Plus, Folder, FolderOpened, FolderAdd, VideoPlay,
  MoreFilled, DocumentAdd, Edit, Delete, Clock, ArrowDown
} from '@element-plus/icons-vue'

const props = defineProps({
  treeData: { type: Array, default: () => [] },
  loading: { type: Boolean, default: false }
})

const emit = defineEmits([
  'select-task', 'add-folder', 'add-automation',
  'folder-action', 'task-action'
])

const treeRef = ref(null)
const keyword = ref('')
const sectionOpen = ref(true)
const currentKey = ref(null)
const treeProps = { children: 'children', label: 'name' }

const countScenarios = (nodes = []) => nodes.reduce((count, node) => (
  count + (node.type === 'automation' ? 1 : countScenarios(node.children))
), 0)
const scenarioCount = computed(() => countScenarios(props.treeData))
const matchesName = (data, value) => String(data.name || '').toLowerCase().includes(value)
const hasSearchMatch = computed(() => {
  const value = keyword.value.trim().toLowerCase()
  const search = nodes => nodes.some(node => matchesName(node, value) || search(node.children || []))
  return search(props.treeData)
})

const filterNode = (value, data, node) => {
  const query = String(value || '').trim().toLowerCase()
  if (!query || matchesName(data, query)) return true
  // 搜到目录时同时展示目录内的场景。
  for (let parent = node?.parent; parent?.data; parent = parent.parent) {
    if (matchesName(parent.data, query)) return true
  }
  return false
}

watch([keyword, () => props.treeData], async () => {
  if (keyword.value.trim()) sectionOpen.value = true
  await nextTick()
  treeRef.value?.filter(keyword.value)
})

const onNodeClick = (data, node) => {
  if (data.type === 'automation') emit('select-task', data)
  else if (data.type === 'folder') node.expanded ? node.collapse() : node.expand()
  // 只有父页面完成切换后才更新选中项，取消草稿确认或展开目录不改变当前场景。
  treeRef.value?.setCurrentKey(currentKey.value, false)
}

const onAddCommand = (cmd) => {
  if (cmd === 'folder') emit('add-folder', null)
  else if (cmd === 'automation') emit('add-automation', null)
}

const onFolderAction = (cmd, data) => {
  if (cmd === 'addFolder') emit('add-folder', data)
  else if (cmd === 'addAutomation') emit('add-automation', data)
  else emit('folder-action', { command: cmd, data })
}

const onTaskAction = (cmd, data) => {
  emit('task-action', { command: cmd, data })
}

defineExpose({
  setCurrentKey: (key) => {
    currentKey.value = key
    treeRef.value?.setCurrentKey(key)
  }
})
</script>

<style scoped>
.automation-folder-tree {
  --scenario-accent: #8b6cef;
  --el-color-primary: var(--scenario-accent);
  --el-color-primary-light-3: color-mix(in srgb, var(--scenario-accent) 72%, var(--el-bg-color));
  --el-color-primary-light-9: color-mix(in srgb, var(--scenario-accent) 9%, var(--el-bg-color));
  width: 272px;
  min-width: 220px;
  flex-shrink: 0;
  display: flex;
  flex-direction: column;
  background: var(--el-bg-color, #fff);
  border-right: 1px solid var(--el-border-color-lighter);
}
.dark .automation-folder-tree { --scenario-accent: #b39af7; }
.workspace-heading {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 22px 18px 18px;
}
.workspace-heading h2 {
  margin: 0;
  color: var(--el-text-color-primary);
  font-size: 18px;
  font-weight: 600;
  white-space: nowrap;
}
.workspace-count {
  color: var(--el-text-color-secondary);
  font-size: 11px;
  white-space: nowrap;
}
.panel-header {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 0 14px 22px;
}
.panel-header :deep(.el-input__wrapper) {
  min-height: 34px;
  border-radius: 8px;
  box-shadow: 0 0 0 1px var(--el-border-color) inset;
}
.panel-header :deep(.el-input__wrapper.is-focus) {
  box-shadow: 0 0 0 1px var(--scenario-accent) inset;
}
.panel-header :deep(.el-input__inner) { font-size: 12px; }
.add-btn {
  width: 36px;
  height: 36px;
  padding: 0;
  border-radius: 9px;
  font-size: 19px;
}
.section-heading {
  display: flex;
  align-items: center;
  gap: 8px;
  margin: 0 10px 8px;
  padding: 8px;
  border: 0;
  border-radius: 7px;
  background: transparent;
  color: var(--el-text-color-secondary);
  font: inherit;
  font-size: 13px;
  text-align: left;
  cursor: pointer;
}
.section-heading:hover { background: var(--el-fill-color-light); }
.section-icon {
  display: grid;
  place-items: center;
  width: 18px;
  height: 18px;
  border-radius: 6px;
  background: #9ba6b8;
  color: #fff;
  font-size: 10px;
  font-weight: 600;
}
.section-chevron { margin-left: auto; font-size: 11px; transition: transform 0.15s; }
.section-chevron.collapsed { transform: rotate(-90deg); }
.tree-container {
  flex: 1;
  min-height: 0;
  overflow: auto;
  padding: 0 8px 16px;
}
.tree-container :deep(.el-tree) { color: var(--el-text-color-regular); --el-tree-node-hover-bg-color: var(--el-fill-color-light); }
.tree-container :deep(.el-tree-node__content) { height: 38px; margin: 2px 0; border-radius: 7px; }
.tree-container :deep(.el-tree-node.is-current > .el-tree-node__content) { background: color-mix(in srgb, var(--scenario-accent) 12%, var(--el-bg-color)); color: var(--scenario-accent); }
.tree-container :deep(.el-tree-node__expand-icon) { color: var(--el-text-color-secondary); }
.tree-container :deep(.el-tree-node__expand-icon.is-leaf) { color: transparent; }
.tree-container :deep(.el-tree__empty-text) { font-size: 12px; white-space: nowrap; }
.tree-node {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex: 1;
  min-width: 0;
  padding-right: 5px;
}
.node-content { display: flex; align-items: center; gap: 7px; flex: 1; min-width: 0; }
.node-label { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; font-size: 13px; }
.node-count { flex-shrink: 0; color: var(--el-text-color-secondary); font-size: 12px; }
.node-icon { flex-shrink: 0; font-size: 19px; }
.folder-icon { color: var(--el-text-color-regular); }
.scenario-icon {
  display: grid;
  place-items: center;
  flex-shrink: 0;
  width: 18px;
  height: 18px;
  box-sizing: border-box;
  border: 1.5px solid #73aff8;
  border-radius: 6px;
  color: #66a4ed;
  font-size: 9px;
  font-weight: 600;
}
.disabled-label { color: var(--el-text-color-secondary); font-size: 10px; white-space: nowrap; }
.node-actions { flex-shrink: 0; opacity: 0; transition: opacity 0.15s; }
.tree-node:hover .node-actions,
.tree-node:focus-within .node-actions,
.tree-container :deep(.el-tree-node:focus > .el-tree-node__content .node-actions) { opacity: 1; }
.action-button {
  display: grid;
  place-items: center;
  width: 26px;
  height: 26px;
  padding: 0;
  border: 0;
  border-radius: 5px;
  background: transparent;
  cursor: pointer;
  font-size: 14px;
  color: var(--el-text-color-secondary);
}
.action-button:hover { background: var(--el-color-primary-light-9); color: var(--scenario-accent); }
.action-button:focus-visible,
.section-heading:focus-visible { outline: 2px solid var(--scenario-accent); outline-offset: 2px; }
.tree-empty { display: flex; align-items: center; flex-direction: column; padding: 34px 8px; text-align: center; }
.empty-icon { padding: 8px; border: 2px solid var(--el-color-primary-light-3); border-radius: 11px; color: var(--scenario-accent); font-size: 19px; }
.tree-empty p { margin: 14px 0 6px; color: var(--el-text-color-regular); font-size: 13px; }
.tree-empty > span:not(.empty-icon) { color: var(--el-text-color-secondary); font-size: 11px; }
.tree-empty .el-button { margin-top: 18px; font-size: 12px; }
.search-empty { text-align: center; padding: 0 0 12px; }
@media (max-width: 1280px) {
  .automation-folder-tree { width: 236px; }
  .workspace-heading { padding-right: 14px; padding-left: 14px; }
}
@media (max-width: 960px) {
  .automation-folder-tree { width: 220px; }
  .workspace-count { display: none; }
  .node-actions { opacity: 1; }
}
@media (hover: none) { .node-actions { opacity: 1; } }
</style>
