<template>
  <fieldset class="condition-group">
    <legend>满足 <select v-model="model.op" aria-label="条件组合方式"><option value="and">全部条件（AND）</option><option value="or">任一条件（OR）</option></select></legend>
    <div v-for="(node, index) in model.conditions" :key="index" class="condition-entry">
      <RequirementAdvancedFilterGroup v-if="node.conditions" :model="node" :depth="depth + 1" :count="count" :options="options" />
      <div v-else class="condition-fields">
        <select v-model="node.field" aria-label="筛选字段" @change="resetCondition(node)"><option v-for="field in fields" :key="field.value" :value="field.value">{{ field.label }}</option></select>
        <select v-model="node.operator" aria-label="比较方式" @change="node.value = node.operator === 'in' ? [] : ''"><option v-for="operator in operators(node.field)" :key="operator.value" :value="operator.value">{{ operator.label }}</option></select>
        <select v-if="node.operator !== 'empty' && options[node.field]" v-model="node.value" :multiple="node.operator === 'in'" aria-label="筛选值"><option v-if="node.operator !== 'in'" disabled value="">请选择</option><option v-for="option in options[node.field]" :key="option.value" :value="option.value">{{ option.label }}</option></select>
        <input v-else-if="node.operator !== 'empty'" v-model="node.value" :type="node.field.endsWith('_date') ? 'date' : 'text'" aria-label="筛选值" maxlength="500" placeholder="输入筛选值" />
      </div>
      <button class="remove-condition" aria-label="移除条件" @click="model.conditions.splice(index, 1)">移除</button>
    </div>
    <div class="group-actions"><button :disabled="count >= 50" @click="model.conditions.push({field:'status',operator:'eq',value:''})">添加条件</button><button :disabled="count >= 49 || depth >= 3" @click="model.conditions.push({op:'and',conditions:[{field:'status',operator:'eq',value:''}]})">添加条件组</button></div>
  </fieldset>
</template>
<script setup>
defineProps({model:{type:Object,required:true},depth:{type:Number,default:0},count:{type:Number,default:1},options:{type:Object,default:()=>({})}})
const fields = [{value:'status',label:'状态'},{value:'priority',label:'优先级'},{value:'sprint_id',label:'冲刺'},{value:'owner_id',label:'主要负责人'},{value:'creator_id',label:'创建人'},{value:'assignee_ids',label:'关联人'},{value:'tag_ids',label:'标签'},{value:'title',label:'需求名称'},{value:'planned_start_date',label:'计划开始日期'},{value:'planned_end_date',label:'计划结束日期'}]
function operators(field) {
  const common = [{value:'eq',label:field.endsWith('_ids') ? '包含' : '等于'},{value:'ne',label:field.endsWith('_ids') ? '不包含' : '不等于'},{value:'empty',label:'未设置'}]
  if (field === 'title') return [...common,{value:'contains',label:'包含文本'}]
  if (field.endsWith('_date')) return [...common,{value:'gte',label:'不早于'},{value:'lte',label:'不晚于'}]
  return [...common,{value:'in',label:'属于任一值'}]
}
function resetCondition(node) { node.operator = 'eq'; node.value = '' }
</script>
<style scoped>
.condition-group{border:1px solid var(--el-border-color);background:var(--el-fill-color-light);border-radius:6px;min-width:0;margin:8px 0;padding:10px}.condition-group legend{font-size:12px;color:var(--el-text-color-regular)}.condition-group select,.condition-group input{border:1px solid var(--el-border-color);border-radius:4px;background:var(--el-bg-color);padding:6px;min-width:0;font:inherit;max-width:100%;color:var(--el-text-color-primary)}.condition-entry{display:flex;gap:8px;align-items:center;margin:8px 0}.condition-entry>.condition-group{flex:1}.condition-fields{display:grid;grid-template-columns:120px 120px minmax(100px,1fr);gap:8px;flex:1;min-width:0}.condition-fields select[multiple]{min-height:72px}.group-actions{display:flex;gap:12px}.condition-group button{border:0;background:none;color:var(--app-accent-text, var(--el-color-primary));cursor:pointer;padding:4px}.condition-group button:disabled{color:var(--el-text-color-placeholder);cursor:not-allowed}.condition-group .remove-condition{color:var(--el-color-danger);flex-shrink:0}.condition-group :focus-visible{outline:2px solid var(--el-color-primary);outline-offset:2px}@media(max-width:650px){.condition-fields{grid-template-columns:1fr}.condition-entry{align-items:flex-start}}
</style>
