<template>
  <ol class="step-list" :class="{ 'nested-list': parentId != null }">
    <li v-for="(row, siblingIndex) in siblings" :key="row.id" class="step-item" :class="{ 'is-disabled': row.enabled === false, 'is-expanded': isExpanded(row), 'is-missing': row.ref?.missing, 'is-container': isContainer(row) }">
      <div class="step-row">
        <el-checkbox :model-value="row.enabled !== false" :disabled="disabled" :aria-label="`启用步骤 ${position(row)}：${stepName(row)}`" @change="emit('toggle-step', row, $event)" />
        <span class="step-index">{{ String(position(row)).padStart(2, '0') }}</span>
        <button type="button" class="step-summary" :aria-expanded="isExpanded(row)" :aria-controls="`step-details-${row.id}`" @click="toggleExpanded(row)">
          <span class="step-method" :class="`method-${(row.ref?.method || '').toLowerCase()} type-${kind(row)}`">{{ row.ref?.method || labels[kind(row)] || '步骤' }}</span>
          <span class="step-name">{{ stepName(row) }}</span>
          <span v-if="row.ref?.missing" class="missing-label">资源不可用</span>
          <span v-else-if="row.enabled === false" class="disabled-label">已停用</span>
          <el-icon class="expand-icon"><ArrowDown /></el-icon>
        </button>
        <div class="step-actions">
          <el-button :icon="Edit" text circle size="small" :disabled="disabled" :aria-label="`编辑步骤 ${position(row)}`" title="编辑步骤" @click="emit('edit-step', row)" />
          <el-button :icon="Top" text circle size="small" :disabled="disabled || siblingIndex === 0" :aria-label="`上移步骤 ${position(row)}`" title="上移" @click="emit('move-step', row, -1)" />
          <el-button :icon="Bottom" text circle size="small" :disabled="disabled || siblingIndex === siblings.length - 1" :aria-label="`下移步骤 ${position(row)}`" title="下移" @click="emit('move-step', row, 1)" />
          <el-button :icon="Delete" text circle size="small" :disabled="disabled" :aria-label="`移除步骤 ${position(row)}`" title="移除步骤" @click="emit('remove-case', row)" />
        </div>
      </div>
      <div v-if="isExpanded(row)" :id="`step-details-${row.id}`" class="step-details">
        <template v-if="['api', 'case', 'http'].includes(kind(row))">
          <div class="step-request-path">{{ row.ref?.path || row.ref?.url || row.config?.request?.url || '未提供请求路径' }}</div>
          <div class="step-detail-footer">
            <div class="step-facts">
              <span>{{ labels[kind(row)] }}</span>
              <span>{{ row.ref?.assertions ?? row.config?.request?.assertions?.length ?? 0 }} 条断言</span>
              <span v-if="row.ref?.pre_script">前置脚本</span>
              <span v-if="row.ref?.post_script">后置脚本</span>
            </div>
            <a v-if="!row.ref?.missing && row.ref?.api_id" :href="sourceUrl(row)" target="_blank" rel="noopener" class="source-link">查看{{ labels[kind(row)] }} <el-icon><TopRight /></el-icon></a>
          </div>
        </template>
        <p v-else class="step-config-summary">{{ configSummary(row) }}</p>
        <a v-if="kind(row) === 'scenario' && !row.ref?.missing" class="source-link scenario-source" :href="`/projects/${projectId}/automations?task_id=${row.config?.task_id}`" target="_blank" rel="noopener">查看引用场景 <el-icon><TopRight /></el-icon></a>
        <p v-if="row.ref?.missing" class="missing-tip">关联资源不存在或已停用，请移除此步骤或重新导入。</p>
        <template v-if="isContainer(row)">
          <div v-for="childBranch in (kind(row) === 'if' ? ['children', 'else'] : ['children'])" :key="childBranch" class="step-branch">
            <div class="branch-title">{{ kind(row) === 'if' ? (childBranch === 'else' ? 'ELSE · 条件不满足' : 'IF · 条件满足') : '子步骤' }}<span v-if="row.enabled === false">父步骤已停用</span></div>
            <AutomationStepList :steps="steps" :project-id="projectId" :parent-id="row.id" :branch="childBranch" :disabled="disabled" @toggle-step="(item, value) => emit('toggle-step', item, value)" @move-step="(item, delta) => emit('move-step', item, delta)" @remove-case="emit('remove-case', $event)" @edit-step="emit('edit-step', $event)" @add-step="emit('add-step', $event)" />
            <AutomationAddStepPopover :disabled="disabled" @select="kind => emit('add-step', { kind, parentId: row.id, branch: childBranch })">
              <el-button class="add-child-button" :icon="Plus" text :disabled="disabled">添加子步骤</el-button>
            </AutomationAddStepPopover>
          </div>
        </template>
      </div>
    </li>
  </ol>
</template>
<script setup>
import { computed, ref } from 'vue'
import { ArrowDown, Edit, Top, Bottom, Delete, TopRight, Plus } from '@element-plus/icons-vue'
import AutomationAddStepPopover from './AutomationAddStepPopover.vue'
const props = defineProps({ steps: { type: Array, default: () => [] }, projectId: [String, Number], disabled: Boolean, parentId: { type: Number, default: null }, branch: { type: String, default: 'children' } })
const emit = defineEmits(['toggle-step', 'move-step', 'remove-case', 'edit-step', 'add-step'])
const collapsed = ref([]), expanded = ref([])
const kind = row => row.step_type || row.ref?.kind || row.ref_type
const labels = { api: '接口', case: '接口用例', http: 'HTTP', group: '分组', if: 'IF', for: 'FOR', foreach: 'ForEach', script: '脚本', database: '数据库', wait: '等待', scenario: '引用场景' }
const siblings = computed(() => props.steps.filter(row => (row.parent_id ?? null) === props.parentId && (row.branch || 'children') === props.branch))
const isContainer = row => ['group', 'if', 'for', 'foreach'].includes(kind(row))
const isExpanded = row => isContainer(row) ? !collapsed.value.includes(row.id) : expanded.value.includes(row.id)
const toggleExpanded = row => { const state = isContainer(row) ? collapsed : expanded; state.value = state.value.includes(row.id) ? state.value.filter(id => id !== row.id) : [...state.value, row.id] }
const position = row => props.steps.findIndex(item => item.id === row.id) + 1
const stepName = row => row.name || row.ref?.name || (row.ref?.missing ? '关联资源不存在或已停用' : `${labels[kind(row)] || '步骤'} #${row.id}`)
const sourceUrl = row => `/projects/${props.projectId}?api_id=${encodeURIComponent(row.ref.api_id)}${kind(row) === 'case' ? '&case_id=' + encodeURIComponent(row.ref.id) : ''}`
const display = value => typeof value === 'string' ? value : JSON.stringify(value)
const configSummary = row => {
  const c = row.config || {}
  if (kind(row) === 'if') return `${display(c.left)} ${{eq:'等于',ne:'不等于',gt:'大于',gte:'大于等于',lt:'小于',lte:'小于等于',contains:'包含',exists:'存在',truthy:'为真'}[c.operator] || c.operator} ${['exists','truthy'].includes(c.operator) ? '' : display(c.right)}`
  if (kind(row) === 'for') return `循环 ${c.count} 次 · 索引变量 ${c.index_variable || 'index'}`
  if (kind(row) === 'foreach') return `遍历 ${display(c.items)} · 当前项 ${c.item_variable || 'item'}`
  if (kind(row) === 'wait') return `等待 ${c.seconds} 秒`
  if (kind(row) === 'script') return c.script?.code || '尚未填写脚本'
  if (kind(row) === 'database') return `${c.connection_id || '未选择连接'} · ${c.sql || ''}`
  if (kind(row) === 'scenario') return `引用 ${row.ref?.name || `场景 #${c.task_id}`}，运行时使用其最新已保存配置`
  return '按顺序执行组内步骤'
}
</script>
<style scoped>
.step-list{display:flex;flex-direction:column;gap:10px;list-style:none;padding:0;margin:0 0 12px}.step-item{border:1px solid transparent;border-radius:10px;background:var(--el-fill-color-light);overflow:hidden}.step-item:hover,.step-item.is-expanded{border-color:var(--el-border-color)}.step-row{display:flex;align-items:center;gap:10px;padding:9px 12px;min-height:58px}.step-row>.el-checkbox{flex-shrink:0;margin-right:0}.step-index{color:var(--el-text-color-placeholder);font-size:11px;font-variant-numeric:tabular-nums}.step-summary{display:flex;align-items:center;gap:10px;flex:1;min-width:0;align-self:stretch;padding:0;text-align:left;background:transparent;border:0;font:inherit;cursor:pointer;color:var(--el-text-color-primary)}.step-summary:focus-visible{outline:2px solid var(--el-color-primary);outline-offset:3px;border-radius:4px}.step-method{flex-shrink:0;font-size:12px;font-weight:700;color: var(--app-accent-text, var(--el-color-primary))}.method-get,.type-group{color:#16a66a}.method-post,.type-for,.type-foreach{color:#e88732}.method-put,.method-patch{color:#b98a16}.method-delete{color:#df5c64}.type-if{color:#de4eb1}.type-wait{color:#00a7c2}.step-name{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:14px}.expand-icon{margin-left:auto;color:var(--el-text-color-placeholder);font-size:12px;transition:transform .15s}.is-expanded>.step-row .expand-icon{transform:rotate(180deg)}.is-disabled>.step-row .step-name,.is-disabled>.step-row .step-method{color:var(--el-text-color-placeholder)}.disabled-label,.missing-label{flex-shrink:0;font-size:11px;color:var(--el-text-color-placeholder)}.missing-label,.missing-tip{color:var(--el-color-danger)}.step-actions{display:flex;gap:1px}.step-actions :deep(.el-button){margin-left:0;width:25px;height:25px;color:var(--el-text-color-secondary)}.step-actions :deep(.el-button.is-disabled){color:var(--el-text-color-placeholder);opacity:.45}.step-details{padding:2px 16px 15px 40px}.step-request-path{overflow-wrap:anywhere;color:var(--el-text-color-regular);font:12px/1.7 ui-monospace,SFMono-Regular,Consolas,monospace}.step-detail-footer{display:flex;align-items:center;flex-wrap:wrap;justify-content:space-between;gap:12px;margin-top:12px}.step-facts{display:flex;flex-wrap:wrap;gap:12px;color:var(--el-text-color-secondary);font-size:12px}.source-link{display:inline-flex;align-items:center;gap:4px;color: var(--app-accent-text, var(--el-color-primary));font-size:12px;text-decoration:none}.source-link:hover{text-decoration:underline}.missing-tip{margin-top:10px;font-size:12px;line-height:1.6}.step-config-summary{font-size:12px;line-height:1.7;white-space:pre-wrap;overflow-wrap:anywhere;max-height:110px;overflow:auto;color:var(--el-text-color-secondary);margin:0}.step-branch{margin-top:12px;padding:12px 0 0 12px;border-left:2px solid var(--el-border-color)}.branch-title{display:flex;gap:12px;font-size:11px;color:var(--el-text-color-secondary);margin:0 0 10px}.branch-title span{color:var(--el-color-warning)}.nested-list .step-item{background:var(--el-bg-color);border-color:var(--el-border-color-lighter)}.add-child-button{font-size:12px}.scenario-source{margin-top:10px}.is-container>.step-details{padding-left:16px}
@container (max-width:850px){.step-row{flex-wrap:wrap;gap:8px}.step-actions{margin-left:auto}.step-summary{min-width:120px}.step-details{padding-left:16px}.step-branch{padding-left:8px}}
@container (max-width:390px){.step-index{display:none}.step-summary{min-width:90px}}
</style>
