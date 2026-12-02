<template>
  <el-button :type="modelValue ? 'primary' : 'default'" :plain="!!modelValue" @click="open">高级筛选</el-button>
  <el-dialog v-model="visible" title="高级筛选" width="800px" class="requirement-filter-dialog" :close-on-click-modal="false" destroy-on-close>
    <p class="filter-hint">可组合“全部满足”与“任一满足”，最多 4 层、50 个条件。高级筛选与上方普通筛选同时生效。</p>
    <RequirementAdvancedFilterGroup :model="draft" :count="nodeCount" :options="options" />
    <p v-if="error" class="filter-error" role="alert">{{ error }}</p>
    <template #footer><el-button @click="clear">清除高级筛选</el-button><el-button @click="visible = false">取消</el-button><el-button type="primary" @click="apply">应用</el-button></template>
  </el-dialog>
</template>
<script setup>
import { computed, ref } from 'vue'
import RequirementAdvancedFilterGroup from './RequirementAdvancedFilterGroup.vue'
const props = defineProps({modelValue:{type:String,default:''},statuses:{type:Array,default:()=>[]},priorities:{type:Array,default:()=>[]},sprints:{type:Array,default:()=>[]},members:{type:Array,default:()=>[]},tags:{type:Array,default:()=>[]}})
const emit = defineEmits(['update:modelValue'])
const visible = ref(false), error = ref(''), draft = ref({op:'and',conditions:[]})
const options = computed(() => ({status:props.statuses,priority:props.priorities,sprint_id:props.sprints.map(item=>({value:item.id,label:item.name})),owner_id:props.members.map(item=>({value:item.user_id,label:item.username})),creator_id:props.members.map(item=>({value:item.user_id,label:item.username})),assignee_ids:props.members.map(item=>({value:item.user_id,label:item.username})),tag_ids:props.tags.map(item=>({value:item.id,label:item.name}))}))
function count(node) { return 1 + (Array.isArray(node?.conditions) ? node.conditions.reduce((total,item)=>total+count(item),0) : 0) }
const nodeCount = computed(()=>count(draft.value))
function open() { error.value = ''; try { draft.value = props.modelValue ? JSON.parse(props.modelValue) : {op:'and',conditions:[{field:'status',operator:'eq',value:''}]}; if (!Array.isArray(draft.value?.conditions) || (props.modelValue && !valid(draft.value)) || count(draft.value) > 50) throw new Error() } catch { draft.value={op:'and',conditions:[]}; error.value='已有筛选格式无效，请重新设置后应用或清除。' }; visible.value=true }
function valid(node,depth=0) {
  if (!node || typeof node !== 'object' || depth > 4) return false
  if (Array.isArray(node.conditions)) return ['and','or'].includes(node.op) && node.conditions.length > 0 && node.conditions.every(item=>valid(item,depth+1))
  if (!['status','priority','sprint_id','owner_id','creator_id','assignee_ids','tag_ids','title','planned_start_date','planned_end_date'].includes(node.field) || !['eq','ne','in','empty','contains','gte','lte'].includes(node.operator)) return false
  if (node.operator === 'contains' && node.field !== 'title') return false
  if (['gte','lte'].includes(node.operator) && !node.field.endsWith('_date')) return false
  if (node.operator === 'empty') return true
  return node.operator === 'in' ? Array.isArray(node.value) && node.value.length > 0 : node.value !== '' && node.value !== null && node.value !== undefined
}
function apply() { if (nodeCount.value > 50 || !valid(draft.value)) { error.value='请补全所有条件；条件组不能为空，最多 4 层、50 个条件。'; return }; emit('update:modelValue',JSON.stringify(draft.value)); visible.value=false }
function clear() { emit('update:modelValue',''); visible.value=false }
</script>
<style scoped>.filter-hint{font-size:12px;color:var(--el-text-color-regular);margin:0 0 12px}.filter-error{color:var(--el-color-danger);font-size:13px}</style>
<style>.requirement-filter-dialog{width:min(800px,calc(100vw - 32px))!important;max-height:85vh;overflow:auto}</style>
