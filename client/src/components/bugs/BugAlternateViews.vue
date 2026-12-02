<template>
  <div class="alternate-views">
    <div v-if="mode === 'metrics'" class="metrics-layout">
      <section><h3>状态分布</h3><p>当前统计范围 · {{ metricTotal }} 条缺陷</p><div v-for="status in statuses" :key="status.value" class="metric"><span>{{ status.label }}</span><div class="bar-track"><i :style="{width: percentage(stats.status_counts?.[status.value]) + '%'}" /></div><strong>{{ stats.status_counts?.[status.value] || 0 }}</strong></div></section>
      <section><h3>优先级分布</h3><p>帮助识别需要优先处理的问题</p><div v-for="priority in priorities" :key="priority.value" class="metric"><span>{{ priority.label }}</span><div class="bar-track"><i :class="priority.value" :style="{width: percentage(stats.priority_counts?.[priority.value]) + '%'}" /></div><strong>{{ stats.priority_counts?.[priority.value] || 0 }}</strong></div><div class="completion"><strong>{{ percentage(stats.completed) }}<small>%</small></strong><span>完成率</span></div></section>
    </div>
    <template v-else>
      <p class="page-hint">展示当前页 {{ rows.length }} 条，共 {{ total }} 条匹配缺陷。可在底部翻页。</p>
      <div v-if="mode === 'board'" class="board">
        <section v-for="status in statuses" :key="status.value" class="board-column"><header><el-tag :type="bugStatusType(status.value)" effect="plain">{{ status.label }}</el-tag><span title="当前筛选范围数量">{{ statusCount(status.value) }}</span></header><button v-for="row in rows.filter(r => r.status === status.value)" :key="row.id" class="bug-card" @click="emit('open',row.id)"><span class="card-number">{{ row.bug_number }}</span><strong>{{ row.title }}</strong><span class="card-meta"><span :class="['priority',row.priority]">{{ label('priorities',row.priority) }}</span><span>{{ row.current_owner_name || '待分配' }}</span></span><small v-if="row.category">{{ row.category }}</small></button><p v-if="!rows.some(r => r.status === status.value)" class="column-empty">本页暂无</p></section>
      </div>
      <div v-else-if="mode === 'gantt'" class="schedule">
        <div v-if="dateRange" class="schedule-axis"><span>缺陷</span><span>{{ dateRange.start }} — {{ dateRange.end }}</span></div>
        <button v-for="row in rows" :key="row.id" class="schedule-row" @click="emit('open',row.id)"><span class="schedule-name"><small>{{ row.bug_number }}</small>{{ row.title }}</span><span class="timeline"><i v-if="dateRange && validPlan(row)" :style="barStyle(row)" :title="`${row.planned_start_date} 至 ${row.planned_end_date}`" /><span v-else class="unscheduled">{{ planLabel(row) }}</span></span></button>
        <el-empty v-if="!rows.length" description="当前范围暂无缺陷" />
      </div>
      <div v-else class="relation-tree"><p class="tree-note">按关联需求组织；缺陷可关联多个需求，不依赖接口目录。</p><section v-for="group in relationGroups" :key="group.id"><h3>{{ group.title }} <small>本页 {{ group.rows.length }} 条</small></h3><button v-for="row in group.rows" :key="row.id" class="tree-row" @click="emit('open',row.id)"><span class="card-number">{{ row.bug_number }}</span><span class="tree-title">{{ row.title }}</span><el-tag size="small" :type="bugStatusType(row.status)">{{ label('statuses',row.status) }}</el-tag><span>{{ row.current_owner_name || '待分配' }}</span></button></section><el-empty v-if="!rows.length" description="当前范围暂无缺陷" /></div>
    </template>
  </div>
</template>
<script setup>
import { computed } from 'vue'
import { bugStatusType } from '../../utils/bugWorkbench'
const props = defineProps({mode:String,rows:{type:Array,default:()=>[]},metadata:{type:Object,default:()=>({})},stats:{type:Object,default:()=>({})},total:{type:Number,default:0}})
const emit = defineEmits(['open'])
function completeOptions(items,values) {
  const result = new Map((items || []).map(item=>[item.value,item]))
  for (const value of values) if (value && !result.has(value)) result.set(value,{value,label:value})
  return [...result.values()]
}
const statuses = computed(()=>completeOptions(props.metadata.statuses,[...Object.keys(props.stats.status_counts || {}),...props.rows.map(row=>row.status)]))
const priorities = computed(()=>completeOptions(props.metadata.priorities,Object.keys(props.stats.priority_counts || {})))
const metricTotal = computed(()=>Number.isFinite(props.stats.total) && props.stats.total >= 0 ? props.stats.total : Math.max(0,props.total))
const label = (key,value)=>props.metadata[key]?.find(option=>option.value===value)?.label || value
const percentage = count=>metricTotal.value && Number.isFinite(count) ? Math.max(0,Math.min(100,Math.round(100*count/metricTotal.value))) : 0
function statusCount(status) {
  const count = props.stats.status_counts?.[status]
  return Number.isFinite(count) ? count : props.rows.filter(row=>row.status===status).length
}
const relationGroups = computed(()=>{
  const groups = new Map()
  for (const row of props.rows) for (const requirement of row.related_requirements?.length ? row.related_requirements : [{id:0,title:'未关联需求'}]) {
    if (!groups.has(requirement.id)) groups.set(requirement.id,{...requirement,rows:[]})
    if (!groups.get(requirement.id).rows.some(item=>item.id===row.id)) groups.get(requirement.id).rows.push(row)
  }
  return [...groups.values()]
})
function dateValue(value) {
  if (typeof value!=='string' || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return null
  const timestamp = Date.parse(value+'T00:00:00Z')
  return Number.isFinite(timestamp) && new Date(timestamp).toISOString().slice(0,10)===value ? timestamp : null
}
function validPlan(row) {
  const start = dateValue(row.planned_start_date), end = dateValue(row.planned_end_date)
  return start!==null && end!==null && start<=end
}
function planLabel(row) {
  if ((row.planned_start_date && dateValue(row.planned_start_date)===null) || (row.planned_end_date && dateValue(row.planned_end_date)===null) || (row.planned_start_date && row.planned_end_date && !validPlan(row))) return '排期数据无效'
  if (row.planned_end_date) return `计划完成 ${row.planned_end_date}`
  if (row.planned_start_date) return `计划开始 ${row.planned_start_date}`
  return '待排期'
}
const dateRange = computed(()=>{
  const dates = props.rows.flatMap(row=>[row.planned_start_date,row.planned_end_date]).filter(value=>dateValue(value)!==null).sort()
  return dates.length ? {start:dates[0],end:dates.at(-1)} : null
})
function barStyle(row) {
  if (!dateRange.value || !validPlan(row)) return {}
  const start = dateValue(dateRange.value.start), duration = Math.max(86400000,dateValue(dateRange.value.end)-start+86400000)
  return {left:`${100*(dateValue(row.planned_start_date)-start)/duration}%`,width:`${Math.max(1,100*(dateValue(row.planned_end_date)-dateValue(row.planned_start_date)+86400000)/duration)}%`}
}
</script>
<style scoped>
.alternate-views{height:100%;overflow:auto;padding:0 22px 22px;box-sizing:border-box}.page-hint,.tree-note{font-size:12px;color:var(--el-text-color-secondary);margin:12px 0}.board{display:flex;gap:14px;min-height:300px}.board-column{min-width:240px;width:260px;flex-shrink:0;background:var(--el-fill-color-lighter);border-radius:10px;padding:12px;box-sizing:border-box}.board-column header{display:flex;align-items:center;justify-content:space-between;padding:0 0 14px;font-size:12px;color:var(--el-text-color-secondary)}.bug-card{display:flex;flex-direction:column;gap:12px;width:100%;padding:15px;margin-bottom:10px;border:1px solid var(--el-border-color-lighter);border-radius:8px;background:var(--el-bg-color);color:var(--el-text-color-primary);text-align:left;cursor:pointer}.bug-card:hover{border-color:var(--el-color-primary)}.bug-card strong{font-size:14px;font-weight:500;line-height:1.6}.card-number,.bug-card small{font-size:11px;color:var(--el-text-color-secondary)}.card-meta{display:flex;justify-content:space-between;gap:8px;font-size:12px}.priority{color:var(--el-text-color-secondary)}.priority.medium{color:#427cce}.critical{color:var(--el-color-danger)}.high{color:var(--el-color-warning)}.column-empty{text-align:center;color:var(--el-text-color-placeholder);font-size:12px;margin:30px}.metrics-layout{display:grid;grid-template-columns:1fr 1fr;gap:24px;margin-top:24px}.metrics-layout section{border:1px solid var(--el-border-color-lighter);padding:24px;border-radius:10px}.metrics-layout h3{font-size:16px;margin:0}.metrics-layout p{color:var(--el-text-color-secondary);font-size:12px;margin-bottom:25px}.metric{display:flex;gap:16px;align-items:center;margin:18px 0;font-size:13px}.metric>span{width:90px}.metric strong{width:40px;text-align:right;font-weight:500}.bar-track{flex:1;background:var(--el-fill-color);height:9px;border-radius:5px;overflow:hidden}.bar-track i{display:block;height:100%;background:var(--el-color-primary);border-radius:5px}.bar-track .critical{background:var(--el-color-danger)}.bar-track .high{background:var(--el-color-warning)}.completion{display:flex;flex-direction:column;align-items:center;margin:40px 0 15px;color:var(--el-text-color-secondary);font-size:13px}.completion strong{font-size:44px;color:var(--el-color-success);font-weight:600}.completion small{font-size:20px}.schedule-axis,.schedule-row{display:grid;grid-template-columns:minmax(220px,35%) 1fr;gap:24px;align-items:center;padding:14px 10px}.schedule-axis{font-size:12px;color:var(--el-text-color-secondary);border-bottom:1px solid var(--el-border-color)}.schedule-row{border:0;border-bottom:1px solid var(--el-border-color-lighter);background:transparent;width:100%;text-align:left;cursor:pointer;color:var(--el-text-color-primary);min-height:70px}.schedule-row:hover,.tree-row:hover{background:var(--el-fill-color-light)}.schedule-name{display:flex;flex-direction:column;gap:6px;font-size:13px;overflow:hidden;text-overflow:ellipsis}.schedule-name small{color:var(--el-text-color-secondary);font-size:11px}.timeline{position:relative;height:30px;background:repeating-linear-gradient(to right,transparent,transparent 14%,var(--el-border-color-lighter) 14%,var(--el-border-color-lighter) 14.2%)}.timeline i{position:absolute;top:6px;height:18px;border-radius:4px;background:var(--el-color-primary-light-3)}.unscheduled{font-size:12px;color:var(--el-text-color-placeholder);line-height:30px}.relation-tree h3{font-size:14px;font-weight:500;background:var(--el-fill-color-lighter);padding:12px;border-radius:6px}.relation-tree h3 small{color:var(--el-text-color-secondary);margin-left:8px}.tree-row{display:flex;gap:16px;align-items:center;width:calc(100% - 18px);margin-left:18px;padding:12px;border:0;border-left:2px solid var(--el-border-color);background:transparent;color:var(--el-text-color-primary);text-align:left;font-size:13px;cursor:pointer}.tree-title{flex:1}@media(max-width:900px){.metrics-layout{grid-template-columns:1fr}.schedule-row,.schedule-axis{grid-template-columns:180px 1fr}}
</style>
