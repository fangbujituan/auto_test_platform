<template>
  <el-dialog :model-value="true" title="配置测评计划" width="860px" :close-on-click-modal="false" @close="$emit('close')">
    <el-alert v-if="error" :title="error" type="error" show-icon :closable="false" class="space" data-plan-error />
    <el-form label-position="top" :disabled="busy">
      <el-form-item label="计划名称"><el-input v-model="form.name" maxlength="120" placeholder="例如：文档导出 v1.2 发布验收" /></el-form-item>
      <div class="form-grid">
        <el-form-item label="Skill 资产"><el-select v-model="skillId" filterable placeholder="选择项目内 Skill" @change="loadVersions"><el-option v-for="skill in skills" :key="skill.id" :label="skill.name" :value="skill.id" /></el-select></el-form-item>
        <el-form-item label="候选版本"><el-select v-model="form.skillVersionId" :loading="versionsLoading" placeholder="选择内容已冻结的版本"><el-option v-for="version in versions" :key="version.id" :label="versionLabel(version)" :value="version.id" /></el-select></el-form-item>
        <el-form-item label="用途"><el-select v-model="form.purpose"><el-option label="开发试跑" value="development" /><el-option label="首次发布验收" value="first_release" /><el-option label="版本回归验收" value="regression" /></el-select></el-form-item>
        <el-form-item label="旧版基线"><el-select v-model="form.baselineVersionId" clearable :placeholder="form.purpose === 'regression' ? '回归验收必须选择基线' : '可选'"><el-option v-for="version in versions.filter(item => item.id !== form.skillVersionId)" :key="version.id" :label="versionLabel(version)" :value="version.id" /></el-select></el-form-item>
        <el-form-item label="用例集"><el-select v-model="form.suiteId" placeholder="选择用例集"><el-option v-for="suite in suites" :key="suite.id" :label="`${suite.name} · r${suite.revision} · ${suite.status === 'published' ? '已发布' : '草稿'}`" :value="suite.id" :disabled="form.purpose !== 'development' && suite.status !== 'published'" /></el-select></el-form-item>
        <el-form-item label="运行组合"><el-select v-model="form.runtimeId" placeholder="选择运行组合"><el-option v-for="runtime in runtimes" :key="runtime.id" :label="`${runtime.name || runtime.id}${runtime.available ? '' : ' · 未就绪'}`" :value="runtime.id" /></el-select></el-form-item>
      </div>
      <p v-if="versions.length && versionTotal > versions.length" class="helper">已加载 {{ versions.length }} / {{ versionTotal }} 个版本。<el-button link type="primary" :loading="versionsLoading" @click="loadMoreVersions">加载更早版本</el-button></p>
      <el-alert v-if="selectedRuntime && (!selectedRuntime.available || !selectedRuntime.releaseCertified)" :title="runtimeNotice" :type="selectedRuntime.available ? 'info' : 'warning'" :closable="false" show-icon class="space" />
      <div class="form-grid">
        <el-form-item label="调用范围"><el-checkbox-group v-model="form.scope"><el-checkbox value="explicit">显式调用</el-checkbox><el-checkbox value="natural">自然选用</el-checkbox></el-checkbox-group></el-form-item>
        <el-form-item label="无目标 Skill 对照"><el-checkbox v-model="form.includeWithoutSkill" :disabled="form.purpose === 'first_release'">执行无 Skill 对照组</el-checkbox></el-form-item>
        <el-form-item label="每个场景重复次数"><el-input-number v-model="form.repeats" :min="1" :max="10" /></el-form-item>
        <el-form-item label="计划总时限（秒）"><el-input-number v-model="form.maxSeconds" :min="1" :max="36000" :step="30" :precision="0" /></el-form-item>
        <el-form-item label="用户轮次上限（计划总量）"><el-input-number v-model="form.maxTurns" :min="1" :max="10000" :step="100" :precision="0" /></el-form-item>
        <el-form-item label="工具调用上限（计划总量）"><el-input-number v-model="form.maxToolCalls" :min="1" :max="100000" :step="100" :precision="0" /></el-form-item>
        <el-form-item label="Token 总预算（可选）"><el-checkbox v-model="form.limitTokens">设置 Token 总量上限</el-checkbox><el-input-number v-if="form.limitTokens" v-model="form.maxTokens" :min="1" :max="10000000" :step="10000" :precision="0" /></el-form-item>
      </div>
      <p class="helper" data-budget-help>以上预算由整次计划的所有场景、重复及对照组共同使用。用户轮次指可观测的用户消息轮次，不代表模型内部调用次数；工具调用额度在观察到事件后检查并请求终止，已发出的调用仍可能完成。Token 用量与控制能力由所选运行组合的预检确认。</p>
      <p class="helper">候选、旧版与无 Skill 对照使用独立环境。正式验收需要已发布用例集与已认证运行组合；开发试跑不生成发布资格。</p>
    </el-form>
    <section v-if="preflight" class="preflight" data-preflight>
      <div class="preflight-heading"><strong>执行预检</strong><el-tag :type="isPreflightCurrent && preflight.ready ? 'success' : 'warning'">{{ !isPreflightCurrent ? '配置已变化，需重新预检' : preflight.ready ? '已通过' : '执行条件未满足' }}</el-tag></div>
      <p v-if="preflight.estimatedUnits != null">计划执行 {{ preflight.estimatedUnits }} 个逻辑单元</p>
      <ul><li v-for="(check, index) in checks" :key="`${check.code}-${index}`"><el-tag size="small" :type="statusTone(check.status || 'blocked')">{{ labelOf(check.status || 'blocked') }}</el-tag> {{ check.message }} <span class="code">{{ check.code }}</span></li></ul>
      <p v-if="!checks.length" class="helper">服务已返回预检结论。创建时服务端会再次校验并冻结配置。</p>
    </section>
    <template #footer>
      <el-button :disabled="busy" @click="$emit('close')">取消</el-button>
      <el-button :loading="busy === 'preflight'" :disabled="!!busy" @click="checkPlan" data-preflight-button>检查执行条件</el-button>
      <el-button :loading="busy === 'save'" :disabled="!canSubmit || !!busy" @click="submit(false)" data-save-plan>创建计划</el-button>
      <el-button type="primary" :loading="busy === 'run'" :disabled="!canSubmit || !!busy" @click="submit(true)" data-execute-plan>创建并执行</el-button>
    </template>
  </el-dialog>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { createSkillPlan, getSkillVersions, preflightSkillPlan, startSkillRun } from '../../api/skillEvaluation'
import { canExecutePlan, failureText, labelOf, listData, newRequestKey, planFingerprint, statusTone } from '../../utils/skillEvaluation'
const props = defineProps({ projectId: { type: [Number, String], required: true }, skills: { type: Array, default: () => [] }, suites: { type: Array, default: () => [] }, runtimes: { type: Array, default: () => [] }, initialPlan: { type: Object, default: null } })
const emit = defineEmits(['close', 'saved', 'started'])
const initial = props.initialPlan?.config || props.initialPlan?.snapshot?.config || props.initialPlan || {}
const skillId = ref(initial.skillId || '')
const form = reactive({ name: initial.name ? `${initial.name} · 新计划` : '', skillVersionId: initial.skillVersionId || '', baselineVersionId: initial.baselineVersionId || '', suiteId: initial.suiteId || '', runtimeId: initial.runtimeId || '', purpose: initial.purpose || 'development', scope: [...(initial.scope || ['explicit'])], includeWithoutSkill: initial.includeWithoutSkill ?? true, repeats: initial.repeats || 3, maxSeconds: initial.budget?.maxSeconds ?? 600, maxTurns: initial.budget?.maxTurns ?? 1000, maxToolCalls: initial.budget?.maxToolCalls ?? 10000, limitTokens: initial.budget?.maxTokens != null, maxTokens: initial.budget?.maxTokens ?? 100000 })
const versions = ref([])
const versionTotal = ref(0); let versionPage = 1
const versionsLoading = ref(false)
const busy = ref('')
const error = ref('')
const preflight = ref(null)
const checkedFingerprint = ref('')
const createdPlan = ref(null)
const requestKey = ref('')
let disposed = false
let versionGeneration = 0
let controller
onBeforeUnmount(() => { disposed = true; versionGeneration++; controller?.abort() })
const budget = computed(() => {
  const retained = { ...(initial.budget || {}) }
  delete retained.maxTokens
  return { ...retained, maxSeconds: form.maxSeconds, maxTurns: form.maxTurns, maxToolCalls: form.maxToolCalls, ...(form.limitTokens ? { maxTokens: form.maxTokens } : {}) }
})
const payload = computed(() => ({ name: form.name.trim(), skillVersionId: form.skillVersionId, ...(form.baselineVersionId ? { baselineVersionId: form.baselineVersionId } : {}), suiteId: form.suiteId, runtimeId: form.runtimeId, purpose: form.purpose, repeats: form.repeats, includeWithoutSkill: form.includeWithoutSkill, scope: [...form.scope], budget: budget.value, ...(initial.gatePolicy ? { gatePolicy: initial.gatePolicy } : {}) }))
const selectedRuntime = computed(() => props.runtimes.find(runtime => runtime.id === form.runtimeId))
const runtimeNotice = computed(() => !selectedRuntime.value?.available ? (selectedRuntime.value?.unavailableReason || selectedRuntime.value?.reason || '运行器尚未就绪，预检会阻止执行') : '尚未完成生产认证；仅允许已开放的开发试跑范围，正式发布会被阻断')
const isPreflightCurrent = computed(() => checkedFingerprint.value === planFingerprint(payload.value))
const canSubmit = computed(() => canExecutePlan(preflight.value, checkedFingerprint.value, payload.value))
const checks = computed(() => preflight.value?.checks || preflight.value?.issues || [])
watch(() => form.purpose, purpose => { if (purpose === 'first_release') form.includeWithoutSkill = true })
watch(payload, () => { createdPlan.value = null; requestKey.value = '' }, { deep: true })
function versionLabel(version) { return `${version.version || version.id} · ${(version.digest || '').slice(0, 12)}` }
async function loadVersions(reset = true) {
  const generation = ++versionGeneration
  controller?.abort(); controller = new AbortController()
  versions.value = []; versionTotal.value = 0; versionPage = 1
  if (reset !== false) { form.skillVersionId = ''; form.baselineVersionId = '' }
  if (!skillId.value) return
  versionsLoading.value = true
  try { const response = await getSkillVersions(props.projectId, skillId.value, controller.signal); if (!disposed && generation === versionGeneration) { versions.value = listData(response); versionTotal.value = response.total ?? versions.value.length } }
  catch (reason) { if (!disposed && generation === versionGeneration && reason.code !== 'ERR_CANCELED') error.value = failureText(reason) }
  finally { if (!disposed && generation === versionGeneration) versionsLoading.value = false }
}
async function loadMoreVersions() {
  if (versionsLoading.value || !skillId.value) return
  const generation = versionGeneration; const nextPage = versionPage + 1
  versionsLoading.value = true
  try {
    const response = await getSkillVersions(props.projectId, skillId.value, controller?.signal, { page: nextPage, page_size: 30 })
    if (!disposed && generation === versionGeneration) { const next = listData(response); versions.value = [...versions.value, ...next.filter(item => !versions.value.some(existing => existing.id === item.id))]; versionTotal.value = response.total ?? versions.value.length; versionPage = nextPage }
  } catch (reason) { if (!disposed && generation === versionGeneration && reason.code !== 'ERR_CANCELED') error.value = failureText(reason) }
  finally { if (!disposed && generation === versionGeneration) versionsLoading.value = false }
}
function validate() {
  if (!form.name.trim() || !form.skillVersionId || !form.suiteId || !form.runtimeId) throw new Error('请填写计划名称，并选择候选版本、用例集和运行组合')
  if (!form.scope.length) throw new Error('至少选择一个调用范围')
  if (form.purpose === 'regression' && !form.baselineVersionId) throw new Error('版本回归验收必须选择旧版基线')
  if (form.baselineVersionId === form.skillVersionId) throw new Error('候选版本与基线版本不能相同')
  for (const [key, label, max] of [['maxSeconds', '计划总时限', 36000], ['maxTurns', '用户轮次上限', 10000], ['maxToolCalls', '工具调用上限', 100000], ...(form.limitTokens ? [['maxTokens', 'Token 总预算', 10000000]] : [])]) {
    if (!Number.isInteger(form[key]) || form[key] < 1 || form[key] > max) throw new Error(`${label}必须为 1 到 ${max} 的整数`)
  }
}
async function checkPlan() {
  if (busy.value) return
  error.value = ''; preflight.value = null; checkedFingerprint.value = ''
  try {
    validate(); busy.value = 'preflight'
    const frozenPayload = JSON.parse(JSON.stringify(payload.value))
    const response = await preflightSkillPlan(props.projectId, frozenPayload)
    if (disposed) return
    preflight.value = response.data; checkedFingerprint.value = planFingerprint(frozenPayload)
  } catch (reason) { if (!disposed) error.value = failureText(reason) }
  finally { if (!disposed) busy.value = '' }
}
async function submit(run) {
  if (busy.value) return
  if (!canSubmit.value) { error.value = '请先完成当前配置的执行预检'; return }
  error.value = ''; busy.value = run ? 'run' : 'save'
  try {
    validate()
    if (!createdPlan.value) {
      const response = await createSkillPlan(props.projectId, payload.value)
      if (disposed) return
      createdPlan.value = response.data
    }
    if (!run) { emit('saved', createdPlan.value); return }
    if (!requestKey.value) requestKey.value = newRequestKey()
    const response = await startSkillRun(props.projectId, createdPlan.value.id, requestKey.value)
    if (!disposed) emit('started', response.data)
  } catch (reason) { if (!disposed) error.value = `${createdPlan.value ? '计划已创建，执行尚未确认。重试会沿用同一请求标识。' : ''}${failureText(reason)}` }
  finally { if (!disposed) busy.value = '' }
}
onMounted(() => { if (skillId.value) loadVersions(false) })
defineExpose({ form, skillId, checkPlan, submit, preflight, canSubmit })
</script>

<style scoped>
.space { margin-bottom: 16px; }.form-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 0 18px; }.el-select { width: 100%; }.helper { margin: 0 0 16px; color: var(--el-text-color-secondary); font-size: 12px; line-height: 1.7; }.preflight { border: 1px solid var(--el-border-color); border-radius: 8px; padding: 16px; background: var(--el-fill-color-extra-light); }.preflight-heading { display: flex; justify-content: space-between; gap: 12px; }.preflight ul { padding: 0; list-style: none; margin: 12px 0 0; }.preflight li { margin: 10px 0; line-height: 1.6; }.code { color: var(--el-text-color-secondary); font-size: 11px; margin-left: 6px; }@media(max-width: 600px) { .form-grid { grid-template-columns: 1fr; } }
</style>
