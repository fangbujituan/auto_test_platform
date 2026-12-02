<template>
  <el-dialog :model-value="visible" title="执行任务" width="640px" :close-on-click-modal="false" :show-close="!busy" :close-on-press-escape="!busy" @update:model-value="emit('update:visible', $event)">
    <p>任务：{{ task?.name }}。执行时会冻结已保存的任务及关联接口配置。</p>
    <el-alert v-if="dirty" title="当前有未保存的配置" type="warning" :closable="false" />
    <el-radio-group v-if="dirty" v-model="choice" :disabled="busy">
      <el-radio value="save">保存并执行</el-radio><el-radio value="saved">执行已保存版本</el-radio>
    </el-radio-group>
    <el-form label-width="100px">
      <el-form-item label="本次环境">
        <el-select v-model="environmentId" clearable placeholder="任务默认环境" :disabled="busy">
          <el-option v-for="env in environments" :key="env.id" :value="env.id" :label="env.name" />
        </el-select>
      </el-form-item>
    </el-form>
    <el-alert v-if="error" :title="error" type="error" :closable="false" />
    <div v-if="validation">
      <el-alert :type="validation.valid ? 'success' : 'error'" :title="validation.valid ? '已保存配置检查通过（未发送请求）' : '执行前检查未通过'" :closable="false" />
      <el-alert v-for="(warning, index) in validation.warnings || []" :key="`warning-${index}`" :title="warning.message || String(warning)" type="warning" :closable="false" />
      <p v-for="target in validation.targets || []" :key="target.step_id">{{ target.step_id }} · {{ target.method }} {{ target.base_url || '' }}{{ target.url }}</p>
      <ul><li v-for="(item, index) in validation.errors || []" :key="index">{{ item.field_path }}：{{ item.message }}</li></ul>
    </div>
    <template #footer>
      <el-button :disabled="busy" @click="emit('update:visible', false)">取消</el-button>
      <el-button :disabled="busy" @click="check">检查已保存配置</el-button>
      <el-button type="primary" :loading="busy" @click="execute">{{ dirty && choice === 'save' ? '保存并执行' : '执行已保存版本' }}</el-button>
    </template>
  </el-dialog>
</template>
<script setup>
import { ref, watch } from 'vue'
import { validateAutomation, executeAutomation } from '../../api/automation'
const props = defineProps({ visible: Boolean, task: Object, projectId: Number, dirty: Boolean, environments: Array, saveDraft: Function })
const emit = defineEmits(['update:visible', 'accepted'])
const choice = ref('save'), environmentId = ref(null), busy = ref(false), validation = ref(null), error = ref('')
watch(() => props.visible, visible => { if (visible) { choice.value = 'save'; environmentId.value = null; validation.value = null; error.value = '' } })
const options = () => environmentId.value == null ? {} : { environment_id: environmentId.value }
const message = e => e?.response?.data?.message || e?.message || '操作失败'
async function check() {
  busy.value = true; error.value = ''
  try { validation.value = (await validateAutomation(props.projectId, props.task.id, options())).data }
  catch (e) { error.value = message(e) }
  finally { busy.value = false }
}
async function execute() {
  busy.value = true; error.value = ''
  const taskId = props.task.id
  try {
    if (props.dirty && choice.value === 'save' && !await props.saveDraft()) return
    validation.value = (await validateAutomation(props.projectId, taskId, options())).data
    if (!validation.value.valid) return
    const response = await executeAutomation(taskId, options())
    emit('accepted', { taskId, run: response.data })
    emit('update:visible', false)
  } catch (e) { error.value = message(e) }
  finally { busy.value = false }
}
</script>
