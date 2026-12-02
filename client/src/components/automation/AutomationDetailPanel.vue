<template>
  <div class="automation-detail-panel">
    <div class="workspace-tabs">
      <div class="scenario-tab">
        <span class="scenario-icon" aria-hidden="true">TS</span>
        <span class="tab-name">{{ task?.name || '场景用例' }}</span>
        <span v-if="dirty" class="draft-dot" title="有未保存的修改" />
      </div>
      <span class="workspace-caption">场景用例</span>
    </div>

    <div class="workspace-toolbar">
      <span class="active-section">测试步骤</span>
      <el-button :icon="Clock" text @click="emit('show-history')">执行历史</el-button>
    </div>

    <el-scrollbar class="panel-body">
      <div class="workspace-content">
        <main class="scenario-content" aria-label="场景用例详情">
          <header class="scenario-header">
            <div class="scenario-title-row">
              <el-input
                ref="nameInput"
                v-model="form.name"
                placeholder="任务名称"
                aria-label="场景用例名称"
                class="name-input"
                spellcheck="false"
                :disabled="!canEdit"
              />
              <el-button :icon="Edit" text circle :disabled="!canEdit" aria-label="编辑场景名称" title="编辑场景名称" @click="nameInput?.focus()" />
              <el-tag v-if="form.status === 0" size="small" type="info">已禁用</el-tag>
              <el-tag v-if="dirty" class="draft-tag" size="small" type="warning">未保存</el-tag>
            </div>
            <el-input
              v-model="form.description"
              class="description-input"
              type="textarea"
              :autosize="{ minRows: 1, maxRows: 5 }"
              resize="none"
              placeholder="添加场景描述…"
              aria-label="场景描述"
              :disabled="!canEdit"
            />
            <div class="scenario-meta">
              <span v-if="task?.task_no" class="task-number"># {{ task.task_no }}</span>
              <span v-if="task?.updated_at">更新于 {{ formatDate(task.updated_at) }}</span>
              <span v-if="task?.created_at">创建于 {{ formatDate(task.created_at) }}</span>
            </div>
          </header>

          <section class="steps-section" aria-label="测试步骤">
            <div class="steps-toolbar">
              <div class="steps-heading">
                <h2>测试步骤 <span class="step-count">{{ cases.length }}</span></h2>
                <span class="enabled-count">已启用 {{ enabledCount }} 项</span>
              </div>
              <span v-if="cases.length" class="step-hint">按顺序执行</span>
            </div>

            <div v-if="!cases.length" class="steps-empty">
              <span class="empty-step-icon"><el-icon><Connection /></el-icon></span>
              <h3>从第一个测试步骤开始</h3>
              <p>添加请求、分支或循环，组合成完整的测试场景</p>
            </div>

            <AutomationStepList v-else :steps="cases" :project-id="task?.project_id" :disabled="!canEdit" @toggle-step="(row, value) => emit('toggle-step', row, value)" @move-step="moveCase" @remove-case="removeCase" @edit-step="emit('edit-step', $event)" @add-step="onAddStep" />
            <AutomationAddStepPopover :disabled="!canEdit" @select="kind => onAddStep({ kind })">
              <el-button class="add-step-button" :icon="Plus" :disabled="!canEdit">添加步骤 <el-icon><ArrowDown /></el-icon></el-button>
            </AutomationAddStepPopover>
            <p v-if="cases.length" class="steps-note">步骤修改后自动保存；停用分组、分支或循环时，其子步骤一并跳过。</p>
          </section>
        </main>

        <aside class="run-config" aria-label="运行配置">
          <div class="config-header"><span>功能测试</span><span class="config-caption">运行配置</span></div>
          <el-form :disabled="!canEdit" label-position="top" class="config-form">
            <el-form-item label="运行环境">
              <el-select v-model="form.environment_id" clearable placeholder="默认环境" aria-label="运行环境">
                <el-option v-for="env in environments" :key="env.id" :label="env.name" :value="env.id" />
              </el-select>
            </el-form-item>
            <div class="config-columns">
              <el-form-item label="循环次数">
                <el-input-number v-model="form.loop_count" :min="1" :max="9999" controls-position="right" aria-label="循环次数" />
              </el-form-item>
              <el-form-item label="间隔时间（秒）">
                <el-input-number v-model="form.interval_seconds" :min="0" :precision="2" :step="0.5" controls-position="right" aria-label="间隔时间（秒）" />
              </el-form-item>
            </div>
            <el-form-item label="失败时">
              <el-select v-model="form.fail_strategy" aria-label="失败策略">
                <el-option label="继续执行后续步骤" value="continue" />
                <el-option label="终止执行" value="stop" />
              </el-select>
            </el-form-item>

            <el-collapse v-model="advancedOpen" class="advanced-settings">
              <el-collapse-item title="高级设置" name="advanced">
                <el-form-item label="所属目录">
                  <el-tree-select v-model="form.folder_id" :data="folderOptions" :props="{ children: 'children', label: 'name', value: 'raw_id' }" placeholder="未分类" check-strictly clearable :render-after-expand="false" aria-label="所属目录" />
                </el-form-item>
                <el-form-item label="触发方式">
                  <el-select v-model="form.trigger_type" aria-label="触发方式">
                    <el-option label="手动触发" value="manual" />
                    <el-option label="定时触发 (Cron)" value="cron" />
                    <el-option label="Webhook 触发" value="webhook" />
                  </el-select>
                </el-form-item>
                <el-form-item v-if="form.trigger_type === 'cron'" label="Cron 表达式">
                  <el-input v-model="form.cron_expression" placeholder="例如 */5 * * * *" />
                  <p class="field-hint">时区：{{ task?.scheduler_timezone || '未知' }}；星期 0=周一、6=周日；错过的调度合并执行。</p>
                </el-form-item>
                <el-form-item v-if="form.trigger_type === 'webhook' && task?.webhook_token" label="Webhook URL">
                  <el-input :model-value="webhookUrl" readonly aria-label="Webhook URL">
                    <template #append><el-button @click="copyWebhook">复制</el-button></template>
                  </el-input>
                  <p class="field-hint">POST JSON：{ "execution_version": "2.0" }；重试时复用 Idempotency-Key，新运行使用新值。</p>
                </el-form-item>
                <div class="status-setting"><span>启用场景</span><el-switch v-model="form.status" :active-value="1" :inactive-value="0" aria-label="启用场景" /></div>
              </el-collapse-item>
            </el-collapse>
          </el-form>
          <div class="config-actions">
            <el-button :icon="VideoPlay" type="primary" :disabled="!task?.permissions?.execute || task?.status !== 1 || saving" @click="emit('execute')">运行</el-button>
            <el-button :icon="Check" :loading="saving" :disabled="!task?.permissions?.update" @click="onSave">保存</el-button>
          </div>
          <p v-if="dirty" class="config-save-hint">配置已修改，运行时可选择保存并执行</p>
        </aside>
      </div>
    </el-scrollbar>
  </div>
</template>

<script setup>
import { ref, reactive, computed, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Clock, VideoPlay, Check, Connection, Plus, ArrowDown, Edit } from '@element-plus/icons-vue'

import AutomationStepList from './AutomationStepList.vue'
import AutomationAddStepPopover from './AutomationAddStepPopover.vue'

const props = defineProps({
  task: { type: Object, default: () => null },
  cases: { type: Array, default: () => [] },
  environments: { type: Array, default: () => [] },
  folderOptions: { type: Array, default: () => [] },
  saving: { type: Boolean, default: false }
})
const emit = defineEmits(['save', 'execute', 'show-history', 'import-api', 'remove-case', 'reorder-cases', 'import-case', 'toggle-step', 'add-step', 'edit-step'])
const advancedOpen = ref([])
const nameInput = ref(null)
const baseline = ref('')
const canEdit = computed(() => !props.saving && !!props.task?.permissions?.update)
const enabledCount = computed(() => props.cases.filter(row => row.enabled !== false).length)
const dirty = computed(() => JSON.stringify(form) !== baseline.value)
defineExpose({ dirty, getDraft: () => ({ ...form }) })

const form = reactive({
  name: '', description: '', folder_id: null, status: 1, trigger_type: 'manual',
  cron_expression: '', environment_id: null, loop_count: 1, interval_seconds: 0, fail_strategy: 'continue'
})
const syncFromTask = (task) => {
  if (!task) return
  Object.assign(form, {
    name: task.name || '', description: task.description || '', folder_id: task.folder_id ?? null,
    status: task.status ?? 1, trigger_type: task.trigger_type || 'manual', cron_expression: task.cron_expression || '',
    environment_id: task.environment_id ?? null, loop_count: task.loop_count ?? 1,
    interval_seconds: task.interval_seconds ?? 0, fail_strategy: task.fail_strategy || 'continue'
  })
  baseline.value = JSON.stringify(form)
}
watch(() => props.task, (val) => syncFromTask(val), { immediate: true })
watch(() => props.task?.id, () => { advancedOpen.value = [] })

const onAddStep = ({ kind, parentId = null, branch = 'children' }) => {
  if (!canEdit.value) return
  if (parentId == null && ['api', 'case'].includes(kind)) emit(kind === 'case' ? 'import-case' : 'import-api')
  else emit('add-step', { kind, parentId, branch })
}
const webhookUrl = computed(() => props.task?.webhook_token ? `${window.location.origin}/api/webhooks/${props.task.webhook_token}` : '')
const copyWebhook = async () => {
  try { await navigator.clipboard.writeText(webhookUrl.value); ElMessage.success('已复制到剪贴板') }
  catch { ElMessage.error('复制失败，请手动复制链接') }
}
const onSave = () => {
  if (!form.name?.trim()) { ElMessage.warning('请输入任务名称'); return }
  if (form.trigger_type === 'cron' && !form.cron_expression?.trim()) { advancedOpen.value = ['advanced']; ElMessage.warning('请输入 Cron 表达式'); return }
  emit('save', { ...form })
}
const removeCase = async (row) => {
  try {
    await ElMessageBox.confirm(['group', 'if', 'for', 'foreach'].includes(row.step_type) ? '确定移除此步骤及其全部子步骤？原接口和用例不会被删除。' : '确定移除此步骤？仅解除关联，不会删除原接口/用例。', '提示', { type: 'warning', confirmButtonText: '移除', cancelButtonText: '取消' })
    emit('remove-case', row)
  } catch { /* cancel */ }
}
const moveCase = (row, delta) => {
  const siblings = props.cases.filter(item => (item.parent_id ?? null) === (row.parent_id ?? null) && (item.branch || 'children') === (row.branch || 'children'))
  const next = siblings[siblings.findIndex(item => item.id === row.id) + delta]
  if (!next) return
  const newList = [...props.cases]
  const a = newList.findIndex(item => item.id === row.id), b = newList.findIndex(item => item.id === next.id)
  ;[newList[a], newList[b]] = [newList[b], newList[a]]
  emit('reorder-cases', newList)
}
const formatDate = value => {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return date.toLocaleString('zh-CN', { year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hour12: false })
}
</script>

<style scoped>
.automation-detail-panel {
  --el-color-primary: #8b6cef;
  --el-color-primary-light-3: color-mix(in srgb, var(--el-color-primary) 70%, var(--el-bg-color));
  --el-color-primary-light-5: color-mix(in srgb, var(--el-color-primary) 50%, var(--el-bg-color));
  --el-color-primary-light-7: color-mix(in srgb, var(--el-color-primary) 30%, var(--el-bg-color));
  --el-color-primary-light-8: color-mix(in srgb, var(--el-color-primary) 20%, var(--el-bg-color));
  --el-color-primary-light-9: color-mix(in srgb, var(--el-color-primary) 9%, var(--el-bg-color));
  --el-color-primary-dark-2: #7051d1;
  display: flex;
  flex: 1;
  flex-direction: column;
  min-height: 0;
  min-width: 0;
  background: var(--el-bg-color);
  container-type: inline-size;
}
.workspace-tabs { display: flex; align-items: stretch; min-height: 54px; flex-shrink: 0; border-bottom: 1px solid var(--el-border-color-lighter); }
.scenario-tab { display: flex; align-items: center; gap: 9px; max-width: 360px; min-width: 180px; padding: 0 22px; border-top: 3px solid var(--el-color-primary); border-right: 1px solid var(--el-border-color-lighter); color: var(--el-text-color-primary); font-size: 14px; font-weight: 600; }
.scenario-icon { display: inline-flex; align-items: center; justify-content: center; width: 21px; height: 22px; flex-shrink: 0; border: 1.5px solid #6aa9f7; border-radius: 7px; font-size: 10px; font-weight: 700; color: #6aa9f7; }
.tab-name { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.draft-dot { width: 6px; height: 6px; flex-shrink: 0; border-radius: 50%; background: var(--el-color-warning); }
.workspace-caption { margin-left: auto; padding: 18px 26px; color: var(--el-text-color-placeholder); font-size: 12px; }
.workspace-toolbar { display: flex; align-items: center; justify-content: space-between; margin: 0 26px; padding: 12px 0; border-bottom: 1px solid var(--el-border-color-lighter); flex-shrink: 0; }
.active-section { padding: 9px 14px; border-radius: 9px; background: var(--el-color-primary-light-9); color: var(--el-color-primary); font-size: 14px; font-weight: 600; }
.workspace-toolbar > .el-button { color: var(--el-text-color-secondary); }
.panel-body { flex: 1; min-height: 0; }
.workspace-content { display: grid; grid-template-columns: minmax(0, 1fr) 296px; align-items: start; gap: 30px; padding: 24px 26px 40px; }
.scenario-content { min-width: 0; }
.scenario-header { padding: 0 0 22px; border-bottom: 1px solid var(--el-border-color-lighter); }
.scenario-title-row { display: flex; align-items: center; gap: 8px; }
.name-input { flex: 1; min-width: 0; }
.name-input :deep(.el-input__wrapper) { padding: 3px 8px; margin-left: -8px; box-shadow: none; background: transparent; }
.name-input :deep(.el-input__inner) { height: 34px; font-size: 22px; font-weight: 600; color: var(--el-text-color-primary); }
.name-input:not(.is-disabled) :deep(.el-input__wrapper:hover), .name-input :deep(.el-input__wrapper.is-focus) { box-shadow: 0 0 0 1px var(--el-border-color) inset; }
.description-input { margin: 13px 0 16px; }
.description-input :deep(.el-textarea__inner) { padding: 5px 8px; margin-left: -8px; box-shadow: none; background: transparent; font-size: 13px; line-height: 1.7; }
.description-input:not(.is-disabled) :deep(.el-textarea__inner:hover), .description-input :deep(.el-textarea__inner:focus) { box-shadow: 0 0 0 1px var(--el-border-color) inset; }
.scenario-meta { display: flex; align-items: center; flex-wrap: wrap; gap: 8px 16px; min-height: 18px; color: var(--el-text-color-secondary); font-size: 12px; }
.task-number { color: var(--el-text-color-placeholder); }
.steps-toolbar { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 24px 0 18px; }
.steps-heading { display: flex; align-items: center; gap: 14px; flex-wrap: wrap; }
.steps-heading h2 { display: flex; align-items: center; gap: 8px; margin: 0; font-size: 14px; font-weight: 600; color: var(--el-text-color-primary); }
.step-count { padding: 1px 6px; min-width: 20px; border-radius: 5px; text-align: center; background: var(--el-fill-color); color: var(--el-text-color-secondary); font-size: 12px; font-weight: 400; }
.enabled-count, .step-hint { font-size: 12px; color: var(--el-text-color-secondary); }
.steps-section > :deep(.add-step-popover) { width: 100%; }
.add-step-button { width: 100%; height: 46px; gap: 6px; border-style: dashed; border-radius: 9px; color: var(--el-color-primary); background: transparent; }
.add-step-button :deep(.el-icon:last-child) { margin-left: 6px; font-size: 12px; }
.steps-note { margin: 12px 0 0; font-size: 12px; line-height: 1.6; color: var(--el-text-color-placeholder); }
.steps-empty { padding: 38px 16px 28px; text-align: center; }
.empty-step-icon { display: inline-flex; align-items: center; justify-content: center; width: 44px; height: 44px; margin-bottom: 14px; border-radius: 13px; color: var(--el-color-primary); background: var(--el-color-primary-light-9); font-size: 21px; }
.steps-empty h3 { margin: 0 0 10px; color: var(--el-text-color-regular); font-size: 14px; font-weight: 500; }
.steps-empty p { margin: 0; color: var(--el-text-color-secondary); font-size: 12px; line-height: 1.7; }
.run-config { padding: 0 20px 20px; border: 1px solid var(--el-border-color-lighter); border-radius: 13px; background: var(--el-fill-color-blank); box-shadow: 0 3px 12px rgb(0 0 0 / 3%); }
.config-header { display: flex; align-items: center; justify-content: space-between; border-bottom: 1px solid var(--el-border-color-lighter); margin-bottom: 22px; }
.config-header > span:first-child { padding: 19px 3px 16px; margin-bottom: -1px; border-bottom: 2px solid var(--el-color-primary); color: var(--el-color-primary); font-size: 14px; font-weight: 500; }
.config-caption { font-size: 11px; color: var(--el-text-color-placeholder); }
.config-form :deep(.el-form-item) { margin-bottom: 20px; }
.config-form :deep(.el-form-item__label) { height: auto; margin-bottom: 8px; line-height: 20px; color: var(--el-text-color-secondary); font-size: 13px; }
.config-form :deep(.el-select), .config-form :deep(.el-input-number) { width: 100%; }
.config-form :deep(.el-input__wrapper), .config-form :deep(.el-select__wrapper) { min-height: 36px; border-radius: 7px; }
.config-columns { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
.config-columns > .el-form-item { min-width: 0; }
.advanced-settings { margin-top: 6px; border-bottom: none; border-color: var(--el-border-color-lighter); }
.advanced-settings :deep(.el-collapse-item__header) { color: var(--el-text-color-regular); border-bottom: none; font-size: 13px; background: transparent; }
.advanced-settings :deep(.el-collapse-item__wrap) { background: transparent; border-bottom: none; }
.advanced-settings :deep(.el-collapse-item__content) { padding: 12px 0 8px; }
.status-setting { display: flex; align-items: center; justify-content: space-between; color: var(--el-text-color-regular); font-size: 13px; }
.field-hint { margin: 7px 0 0; color: var(--el-text-color-secondary); font-size: 11px; line-height: 1.7; overflow-wrap: anywhere; }
.config-actions { display: flex; gap: 10px; margin-top: 16px; }
.config-actions > .el-button { flex: 1; height: 38px; margin-left: 0; border-radius: 8px; }
.config-save-hint { margin: 12px 0 0; text-align: center; color: var(--el-color-warning); font-size: 11px; line-height: 1.6; }
@container (max-width: 850px) {
  .workspace-content { grid-template-columns: minmax(0, 1fr) 260px; gap: 20px; padding: 20px; }
  .workspace-toolbar { margin: 0 20px; }
  .run-config { padding-inline: 16px; }
  .step-row { flex-wrap: wrap; gap: 8px; }
  .step-actions { margin-left: auto; }
  .step-summary { min-width: 150px; }
  .name-input :deep(.el-input__inner) { font-size: 20px; }
}
@container (max-width: 680px) {
  .workspace-content { grid-template-columns: minmax(0, 1fr); }
  .workspace-caption, .step-hint { display: none; }
  .run-config { width: 100%; }
  .scenario-tab { max-width: 100%; }
}
@container (max-width: 390px) {
  .workspace-content { padding: 16px 12px 24px; }
  .workspace-toolbar { margin: 0 12px; }
  .scenario-title-row { flex-wrap: wrap; }
  .name-input { flex-basis: 100%; }
  .step-index { display: none; }
  .step-summary { min-width: 100px; }
  .step-details { padding-left: 16px; }
}
</style>
