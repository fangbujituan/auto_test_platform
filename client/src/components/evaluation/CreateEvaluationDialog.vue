<template>
  <el-dialog
    :model-value="modelValue"
    :title="`新建 ${typeLabel} 测评`"
    width="min(640px, calc(100vw - 32px))"
    :close-on-click-modal="false"
    :close-on-press-escape="!saving"
    :show-close="!saving"
    @update:model-value="close"
  >
    <el-alert v-if="loadError" :title="loadError" type="error" :closable="false" show-icon />
    <el-form ref="formRef" :model="form" :rules="rules" label-position="top" class="evaluation-create-form">
      <el-form-item label="测评名称" prop="name">
        <el-input v-model="form.name" maxlength="200" show-word-limit placeholder="输入本次测评名称" :disabled="saving" />
      </el-form-item>
      <template v-if="type === 'skill'">
        <el-form-item label="Skill 来源">
          <el-radio-group v-model="form.sourceType" :disabled="saving">
            <el-radio-button value="local">本地文件 / 目录</el-radio-button>
            <el-radio-button value="git">远程 Git 仓库</el-radio-button>
          </el-radio-group>
        </el-form-item>
        <el-form-item :label="form.sourceType === 'local' ? 'Skill 路径' : '仓库地址'" prop="sourceValue">
          <el-input v-model="form.sourceValue" maxlength="2000" :disabled="saving" :placeholder="form.sourceType === 'local' ? '/path/to/skill 或 /path/to/SKILL.md' : 'https://github.com/owner/repository.git'" />
          <p class="field-hint">{{ form.sourceType === 'local' ? '本地路径指 ATP 服务端可访问的文件或目录，不是浏览器所在电脑。' : '填写 HTTPS Git 仓库根地址，不支持仓库内文件、tree 或 blob 页面地址。' }}</p>
        </el-form-item>
        <div v-if="form.sourceType === 'git'" class="source-options">
          <el-form-item label="分支 / 标签（可选）"><el-input v-model="form.sourceRef" maxlength="255" :disabled="saving" placeholder="留空使用默认分支" /></el-form-item>
          <el-form-item label="仓库内 Skill 目录（可选）"><el-input v-model="form.skillSubdir" maxlength="500" :disabled="saving" placeholder="例如 skills/my-skill" /></el-form-item>
        </div>
        <el-form-item label="执行 Agent" prop="agentId">
          <el-select v-model="form.agentId" :loading="loading" :disabled="saving" filterable placeholder="选择运行此 Skill 的 Agent" style="width:100%">
            <el-option v-for="agent in agents" :key="agent.id" :label="agent.name" :value="agent.id" :disabled="!agent.available">
              <span>{{ agent.name }}</span><span v-if="!agent.available" class="suite-unavailable">暂不可用</span>
            </el-option>
          </el-select>
          <p class="field-hint">选择实际执行 Skill 的 Agent，与本次使用的测评用例分开配置。</p>
        </el-form-item>
        <el-alert v-if="!loading && !agents.length && !loadError" title="尚未配置执行 Agent" description="请先在服务端配置可用的 Agent 执行入口。" type="info" :closable="false" show-icon />
        <div v-if="!loading && unavailableAgents.length" class="unavailable-suites"><p v-for="agent in unavailableAgents" :key="agent.id">{{ agent.name }}：{{ agent.unavailableReason || '当前不可用' }}</p></div>
      </template>
      <el-form-item label="测评套件" prop="suiteId">
        <el-select v-model="form.suiteId" :loading="loading" :disabled="saving" filterable placeholder="选择测评对象与用例套件" style="width:100%">
          <el-option v-for="suite in suites" :key="suite.id" :label="suite.name" :value="suite.id" :disabled="!suite.available">
            <span>{{ suite.name }}</span>
            <span v-if="!suite.available" class="suite-unavailable">暂不可用</span>
          </el-option>
        </el-select>
      </el-form-item>
      <div v-if="selectedSuite" class="suite-description">
        <p v-if="type !== 'skill'"><span>测评对象</span>{{ selectedSuite.objectValue }}</p>
        <p v-if="selectedSuite.description">{{ selectedSuite.description }}</p>
      </div>
      <el-alert v-if="!loading && !loadError && !suites.length" title="尚未配置测评套件" :description="`请先在服务端配置 ${typeLabel} 的测评对象和用例套件。配置完成后刷新即可选择。`" type="info" :closable="false" show-icon />
      <div v-if="!loading && unavailableSuites.length" class="unavailable-suites">
        <p v-for="suite in unavailableSuites" :key="suite.id">{{ suite.name }}：{{ suite.unavailableReason || '当前不可用' }}</p>
      </div>
      <el-button v-if="loadError || !suites.some(suite => suite.available) || (type === 'skill' && !agents.some(agent => agent.available))" link type="primary" :loading="loading" @click="loadSuites">刷新配置</el-button>
    </el-form>
    <template #footer>
      <el-button :disabled="saving" @click="close(false)">取消</el-button>
      <el-button type="primary" :loading="saving" :disabled="loading || !selectedSuite?.available || (type === 'skill' && !selectedAgent?.available)" @click="submit">创建测评</el-button>
    </template>
  </el-dialog>
</template>

<script setup>
import { computed, onBeforeUnmount, reactive, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { createEvaluation, getEvaluationAgents, getEvaluationSuites } from '../../api/evaluation'
import { errorMessage, evaluationTypes } from '../../utils/evaluation'

const props = defineProps({ modelValue: Boolean, type: { type: String, required: true } })
const emit = defineEmits(['update:modelValue', 'created'])
const formRef = ref()
const form = reactive({ name: '', suiteId: '', sourceType: 'local', sourceValue: '', sourceRef: '', skillSubdir: '', agentId: '' })
const suites = ref([])
const agents = ref([])
const loading = ref(false)
const saving = ref(false)
const loadError = ref('')
let controller
let requestId = 0
let disposed = false
const typeLabel = computed(() => evaluationTypes[props.type]?.label || '')
const selectedSuite = computed(() => suites.value.find(suite => suite.id === form.suiteId))
const selectedAgent = computed(() => agents.value.find(agent => agent.id === form.agentId))
const unavailableSuites = computed(() => suites.value.filter(suite => !suite.available))
const unavailableAgents = computed(() => agents.value.filter(agent => !agent.available))
const rules = {
  name: [{ required: true, whitespace: true, message: '请输入测评名称', trigger: 'blur' }],
  suiteId: [{ required: true, message: '请选择测评套件', trigger: 'change' }],
  agentId: [{ required: true, message: '请选择执行 Agent', trigger: 'change' }],
  sourceValue: [{ validator: (_rule, value, done) => {
    if (!value.trim()) return done(new Error(form.sourceType === 'local' ? '请输入 Skill 路径' : '请输入仓库地址'))
    if (form.sourceType === 'git') {
      try {
        const url = new URL(value.trim())
        if (url.protocol !== 'https:' || url.username || url.password || url.search || url.hash || /\/(tree|blob)\//.test(url.pathname)) throw new Error()
      } catch { return done(new Error('请输入 HTTPS Git 仓库根地址，不要包含账号、密码或页面路径')) }
    }
    done()
  }, trigger: 'blur' }]
}

async function loadSuites() {
  controller?.abort()
  controller = new AbortController()
  const current = ++requestId
  loading.value = true
  loadError.value = ''
  try {
    const results = await Promise.allSettled([
      getEvaluationSuites(props.type, controller.signal),
      props.type === 'skill' ? getEvaluationAgents(controller.signal) : Promise.resolve({ data: [] })
    ])
    if (current !== requestId || disposed) return
    suites.value = results[0].status === 'fulfilled' ? results[0].value.data || [] : []
    agents.value = results[1].status === 'fulfilled' ? results[1].value.data || [] : []
    loadError.value = results.filter(result => result.status === 'rejected').map(result => errorMessage(result.reason, '无法加载测评配置')).join('；')
    if (!selectedSuite.value?.available) form.suiteId = ''
    if (!selectedAgent.value?.available) form.agentId = ''
  } catch (error) {
    if (current !== requestId || disposed || error.code === 'ERR_CANCELED') return
    suites.value = []
    loadError.value = errorMessage(error, '无法加载测评套件')
  } finally {
    if (current === requestId && !disposed) loading.value = false
  }
}

watch(() => [props.modelValue, props.type], ([visible]) => {
  controller?.abort()
  requestId++
  if (!visible) return
  form.name = ''
  form.suiteId = ''
  form.sourceType = 'local'
  form.sourceValue = ''
  form.sourceRef = ''
  form.skillSubdir = ''
  form.agentId = ''
  suites.value = []
  agents.value = []
  formRef.value?.clearValidate()
  loadSuites()
}, { immediate: true })

watch(() => form.sourceType, () => formRef.value?.clearValidate('sourceValue'))

function close(value) {
  if (!saving.value) emit('update:modelValue', value)
}

async function submit() {
  if (saving.value || !selectedSuite.value?.available || (props.type === 'skill' && !selectedAgent.value?.available)) return
  if (!await formRef.value.validate().catch(() => false)) return
  saving.value = true
  const type = props.type
  try {
    const payload = { name: form.name.trim(), type, suiteId: form.suiteId }
    if (type === 'skill') {
      payload.source = { type: form.sourceType, value: form.sourceValue.trim() }
      if (form.sourceType === 'git') {
        if (form.sourceRef.trim()) payload.source.ref = form.sourceRef.trim()
        if (form.skillSubdir.trim()) payload.source.subdir = form.skillSubdir.trim()
      }
      payload.agentId = form.agentId
    }
    const response = await createEvaluation(payload)
    if (disposed || type !== props.type) return
    ElMessage.success('测评已创建')
    emit('update:modelValue', false)
    emit('created', response.data, type)
  } catch (error) {
    if (!disposed && type === props.type) ElMessage.error(errorMessage(error, '创建失败，请重试'))
  } finally {
    if (!disposed) saving.value = false
  }
}

onBeforeUnmount(() => { disposed = true; requestId++; controller?.abort() })
</script>

<style scoped>
.evaluation-create-form { margin-top: 12px; }
.suite-description, .unavailable-suites { color: var(--el-text-color-secondary); font-size: 13px; line-height: 1.6; overflow-wrap: anywhere; }
.suite-description { background: var(--el-fill-color-light); padding: 12px 16px; border-radius: 6px; margin-bottom: 16px; }
.suite-description p { margin: 0 0 4px; }
.suite-description span { margin-right: 12px; }
.suite-unavailable { color: var(--el-text-color-placeholder); margin-left: 12px; font-size: 12px; }
.field-hint { color: var(--el-text-color-secondary); font-size: 12px; line-height: 1.5; margin: 6px 0 0; }
.source-options { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 16px; }
@media (max-width: 560px) { .source-options { grid-template-columns: minmax(0, 1fr); gap: 0; } }
</style>
