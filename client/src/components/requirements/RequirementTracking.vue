<template>
  <section class="tracking-section" aria-label="测试追踪">
    <div class="section-heading"><h2>测试追踪</h2><el-dropdown v-if="canEdit && tracking" trigger="click" @command="openRelations"><el-button>添加关联</el-button><template #dropdown><el-dropdown-menu><el-dropdown-item v-if="tracking.permissions.managed_cases" command="managed">管理用例</el-dropdown-item><el-dropdown-item v-if="tracking.permissions.api_cases" command="api">API 用例</el-dropdown-item><el-dropdown-item v-if="tracking.permissions.bugs" command="bugs">缺陷</el-dropdown-item></el-dropdown-menu></template></el-dropdown></div>
    <div class="scope-controls"><el-select v-model="environmentId" clearable placeholder="全部环境" aria-label="执行环境" @change="environmentChanged"><el-option v-for="environment in tracking?.environments || []" :key="environment.id" :label="environment.name" :value="environment.id" /></el-select><el-select v-model="executionId" clearable filterable placeholder="全部测试轮次" aria-label="测试轮次" @change="load"><el-option v-for="execution in availableExecutions" :key="execution.id" :label="`${execution.name} · ${formatDate(execution.created_at)}`" :value="execution.id" /></el-select><el-button :loading="loading" @click="load">刷新</el-button></div>
    <el-skeleton v-if="loading && !tracking" :rows="4" animated />
    <el-alert v-if="error" :title="error" type="error" :closable="false" show-icon />
    <template v-else-if="tracking">
      <div class="tracking-stats">
        <button v-for="metric in countMetrics" :key="metric.key" type="button" :class="{selected:resultFilter === metric.filter}" @click="selectMetric(metric)"><span>{{ metric.label }}</span><strong>{{ tracking.summary[metric.key] ?? '—' }}</strong></button>
        <div><span>执行通过率</span><strong>{{ rate(tracking.summary.pass_rate) }}</strong></div><div><span>执行覆盖率</span><strong>{{ rate(tracking.summary.execution_coverage) }}</strong></div>
      </div>
      <p class="metric-definition">通过率 = 通过 ÷（通过 + 失败 + 执行异常）；执行覆盖率 = 已完成执行 ÷ 关联用例。每条用例只取当前环境与轮次内最新执行，运行中、取消、跳过不计入已完成。</p>
      <el-tabs v-model="activeTab">
        <el-tab-pane label="关联用例" name="cases">
          <div class="linked-actions"><el-select v-model="caseType" aria-label="关联用例类型"><el-option label="全部用例类型" value="all" /><el-option label="管理用例" value="managed" /><el-option label="API 用例" value="api" /></el-select><el-select v-model="resultFilter" clearable placeholder="全部执行状态" aria-label="执行状态"><el-option label="已完成执行" value="completed" /><el-option v-for="(label, value) in resultLabels" :key="value" :label="label" :value="value" /></el-select><el-button v-if="tracking.permissions.managed_cases" link type="primary" @click="openCaseList('managed')">打开管理用例列表</el-button></div>
          <p v-if="!tracking.summary.linked_cases" class="empty-copy">未建立覆盖，关联用例后可查看测试进展。</p>
          <p v-else-if="!tracking.cases.some(item => item.execution)" class="empty-copy">当前范围尚未执行。</p>
          <el-table :data="visibleCases" row-key="relation_key" size="small" class="relations-table">
            <el-table-column label="用例" min-width="180"><template #default="{row}"><el-button link type="primary" @click="openCase(row)">{{ row.case_no || `#${row.id}` }} {{ row.title }}</el-button><span class="type-label">{{ row.case_type === 'managed' ? '管理用例' : 'API 用例' }}</span></template></el-table-column>
            <el-table-column label="执行状态" width="110"><template #default="{row}"><el-tag :type="resultType(row.status)" size="small">{{ resultLabels[row.status] || row.status }}</el-tag></template></el-table-column>
            <el-table-column label="最新执行" min-width="150"><template #default="{row}"><el-button v-if="row.execution?.result_url" link type="primary" @click="openExecution(row)">{{ formatDate(row.execution.created_at) }}</el-button><span v-else>{{ row.execution ? formatDate(row.execution.created_at) : '未执行' }}</span><span v-if="row.execution" class="type-label">{{ row.execution.source === 'manual' ? '人工 · ' : '' }}{{ row.execution.environment_name || environmentName(row.execution.environment_id) }}</span></template></el-table-column>
            <el-table-column v-if="canEdit || tracking.permissions.record_managed" label="操作" width="125"><template #default="{row}"><el-button v-if="row.case_type === 'managed' && tracking.permissions.record_managed" link type="primary" @click="manualCase = row">记录执行</el-button><el-button v-if="canEdit" link type="danger" :disabled="mutating" @click="unlink('cases', row)">解除关联</el-button></template></el-table-column>
          </el-table>
          <p class="metric-definition">管理用例统计人工执行记录，API 用例统计接口执行结果；未执行的用例不计为通过。</p>
        </el-tab-pane>
        <el-tab-pane label="关联缺陷" name="bugs">
          <div class="linked-actions"><el-checkbox v-model="onlyOpenBugs">只看待处理</el-checkbox><el-button v-if="tracking.permissions.bugs" link type="primary" @click="openBugList()">打开关联缺陷列表</el-button></div>
          <el-table :data="visibleBugs" row-key="id" size="small"><el-table-column label="缺陷" min-width="200"><template #default="{row}"><el-button link type="primary" @click="openBugList(row.id)">{{ row.title }}</el-button></template></el-table-column><el-table-column label="状态" width="120"><template #default="{row}">{{ bugLabels[row.status] || row.status }}</template></el-table-column><el-table-column v-if="canEdit" label="" width="85"><template #default="{row}"><el-button link type="danger" :disabled="mutating" @click="unlink('bugs', row)">解除关联</el-button></template></el-table-column></el-table>
        </el-tab-pane>
      </el-tabs>
    </template>
    <el-dialog v-model="relationVisible" :title="`关联${relationKind === 'bugs' ? '缺陷' : relationCaseType === 'managed' ? '管理用例' : 'API 用例'}`" width="680px" :style="{maxWidth:'calc(100vw - 32px)'}" append-to-body :close-on-click-modal="false" :before-close="closeRelation">
      <el-input v-model="candidateKeyword" :disabled="mutating" clearable placeholder="搜索当前项目中的对象" aria-label="搜索关联候选" @input="searchCandidates" @keyup.enter="applyCandidateSearch" />
      <el-alert v-if="candidateError" :title="candidateError" type="error" :closable="false" show-icon />
      <el-table ref="candidateTable" v-loading="candidateLoading" :data="candidates" row-key="id" max-height="360" @selection-change="selection => selectedIds = selection.map(item => item.id)"><el-table-column type="selection" :selectable="row => !alreadyLinked(row)" width="44" /><el-table-column label="编号" width="125"><template #default="{row}">{{ row.case_no || row.bug_no || `#${row.id}` }}</template></el-table-column><el-table-column label="名称" min-width="220"><template #default="{row}">{{ row.title || row.name }}<el-tag v-if="alreadyLinked(row)" type="info" size="small">已关联</el-tag></template></el-table-column></el-table>
      <el-pagination small layout="total, prev, pager, next" :total="candidateTotal" :page-size="20" :current-page="candidatePage" @current-change="page => { candidatePage = page; loadCandidates() }" />
      <template #footer><el-button :disabled="mutating" @click="relationVisible = false">取消</el-button><el-button type="primary" :disabled="!selectedIds.length || candidateLoading" :loading="mutating" @click="linkSelected">关联所选 {{ selectedIds.length || '' }}</el-button></template>
    </el-dialog>
    <el-dialog v-model="apiCaseVisible" title="API 用例详情" width="620px" :style="{maxWidth:'calc(100vw - 32px)'}" append-to-body>
      <el-skeleton v-if="apiCaseLoading" :rows="5" animated /><el-alert v-else-if="apiCaseError" :title="apiCaseError" type="error" :closable="false" /><dl v-else-if="apiCase" class="api-case-detail"><dt>名称</dt><dd>{{ apiCase.name }}</dd><dt>描述</dt><dd>{{ apiCase.description || '暂无描述' }}</dd><dt>请求</dt><dd>{{ apiCase.method }} {{ apiCase.url }}</dd><dt>预期状态码</dt><dd>{{ apiCase.expected_status }}</dd><dt>预期响应</dt><dd><pre>{{ typeof apiCase.expected_response === 'object' ? JSON.stringify(apiCase.expected_response,null,2) : apiCase.expected_response || '未设置' }}</pre></dd></dl><LinkedRequirements v-if="apiCase && !apiCaseLoading && !apiCaseError" kind="api" :target-id="apiCase.id" :project-id="projectId" />
    </el-dialog>
    <el-dialog :model-value="Boolean(manualCase)" title="记录管理用例执行" :before-close="closeManual" :close-on-click-modal="false" :close-on-press-escape="!manualExecutionRef?.saving" :show-close="!manualExecutionRef?.saving" width="720px" :style="{maxWidth:'calc(100vw - 32px)'}" append-to-body @update:model-value="value => { if (!value) manualCase = null }"><ManagedCaseExecution ref="manualExecutionRef" v-if="manualCase" :key="`${projectId}:${manualCase.id}`" :project-id="projectId" :case-id="manualCase.id" :case-title="manualCase.title" @recorded="manualRecorded" /></el-dialog>
    <el-dialog v-model="executionVisible" title="执行结果" width="760px" :style="{maxWidth:'calc(100vw - 32px)'}" append-to-body>
      <el-skeleton v-if="executionLoading" :rows="5" animated /><el-alert v-else-if="executionError" :title="executionError" type="error" :closable="false" /><template v-else-if="executionResult"><p>{{ executionRow?.title }} · {{ executionResult.environment_name || environmentName(executionRow?.execution?.environment_id) }}</p><p class="metric-definition">执行时间 {{ formatDate(executionResult.started_at || executionResult.created_at) }}<template v-if="executionResult.finished_at"> — {{ formatDate(executionResult.finished_at) }}</template></p><p v-if="executionResult.source === 'manual'" class="metric-definition">人工执行 · {{ executionResult.round.name }} · 执行人 {{ executionResult.actor_name }}</p><el-table :data="executionSteps" max-height="420"><el-table-column label="用例 / 步骤" min-width="180"><template #default="{row}">{{ row.name || row.title || row.case_name || '执行步骤' }}</template></el-table-column><el-table-column label="状态" width="110"><template #default="{row}">{{ resultLabels[row.status] || row.status || '未结束' }}</template></el-table-column><el-table-column label="结果说明" min-width="220"><template #default="{row}">{{ row.notes || row.error_message || row.error?.message || (row.actual_status ? `响应状态码 ${row.actual_status}` : '—') }}</template></el-table-column></el-table></template>
    </el-dialog>
  </section>
</template>
<script setup>
import { useRequirementConfirm } from '../../utils/requirementConfirmation'
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { getRequirementTracking, getRequirementTrackingCandidates, addRequirementRelations, removeRequirementRelations, getLinkedApiCase, getRequirementExecutionResult } from '../../api/requirement'
import { getManagedExecution } from '../../api/managedCaseExecution'
import ManagedCaseExecution from './ManagedCaseExecution.vue'
import LinkedRequirements from './LinkedRequirements.vue'
import { parseRequirementId } from '../../utils/requirementWorkbench'
import { bugLabels } from '../../utils/dashboard'
const confirmRequirement = useRequirementConfirm()

const props=defineProps({requirementId:[Number,String],projectId:[Number,String],canEdit:Boolean,refreshKey:[String,Number]})
const emit=defineEmits(['changed'])
const route=useRoute(), router=useRouter()
const tracking=ref(null), loading=ref(false), error=ref(''), environmentId=ref(null), executionId=ref(null), activeTab=ref('cases'), caseType=ref('all'), resultFilter=ref(''), onlyOpenBugs=ref(false)
const relationVisible=ref(false), relationKind=ref('cases'), relationCaseType=ref('managed'), candidates=ref([]), candidateTotal=ref(0), candidatePage=ref(1), candidateKeyword=ref(''), candidateLoading=ref(false), candidateError=ref(''), selectedIds=ref([]), candidateTable=ref(null), mutating=ref(false)
const apiCaseVisible=ref(false),apiCase=ref(null),apiCaseLoading=ref(false),apiCaseError=ref('')
const manualCase=ref(null), manualExecutionRef=ref(null)
const executionVisible=ref(false),executionResult=ref(null),executionRow=ref(null),executionLoading=ref(false),executionError=ref('')
let executionSequence=0
const executionSteps=computed(()=>executionResult.value?.result?.steps || (executionResult.value ? [{name:executionRow.value?.title,...(executionResult.value.evidence||executionResult.value)}] : []))
let apiCaseSequence=0
let generation=0, loadSequence=0, candidateSequence=0, searchTimer
const resultLabels={queued:'排队中',passed:'通过',failed:'失败',error:'执行异常',running:'排队 / 运行中',cancelled:'取消',skipped:'跳过',unexecuted:'未执行'}
const countMetrics=[{key:'linked_cases',label:'关联用例',filter:''},{key:'completed',label:'已完成执行',filter:'completed'},{key:'passed',label:'通过',filter:'passed'},{key:'failed',label:'失败',filter:'failed'},{key:'error',label:'执行异常',filter:'error'},{key:'running',label:'排队 / 运行中',filter:'running'},{key:'cancelled',label:'取消',filter:'cancelled'},{key:'skipped',label:'跳过',filter:'skipped'},{key:'unexecuted',label:'未执行',filter:'unexecuted'},{key:'open_bugs',label:'待处理缺陷',filter:'bugs'}]
const availableExecutions=computed(()=> (tracking.value?.executions || []).filter(item=> !environmentId.value || Number(item.environment_id)===Number(environmentId.value)))
const visibleCases=computed(()=> (tracking.value?.cases || []).filter(item=>(caseType.value==='all'||item.case_type===caseType.value)&&(!resultFilter.value||(resultFilter.value==='completed'?['passed','failed','error'].includes(item.status):item.status===resultFilter.value))).map(item=>({...item,relation_key:`${item.case_type}:${item.id}`})))
const visibleBugs=computed(()=> (tracking.value?.bugs || []).filter(item=>!onlyOpenBugs.value||(item.is_open ?? ['open','in_progress','resolved','reopened','on_hold','deferred'].includes(item.status))))
const formatDate=value=>String(value||'—').replace('T',' ').slice(0,16)
const rate=value=>value==null?'—':`${(Number(value)*100).toFixed(1)}%`
const resultType=value=>value==='passed'?'success':['failed','error'].includes(value)?'danger':value==='running'?'warning':'info'
const message=(error,fallback)=>error.response?.data?.message||error.message||fallback
const environmentName=id=>tracking.value?.environments.find(item=>Number(item.id)===Number(id))?.name||'未指定环境'
async function openExecution(row){
  const current=generation,sequence=++executionSequence;executionVisible.value=true;executionResult.value=null;executionRow.value=row;executionLoading.value=true;executionError.value=''
  try{const {data}=await (row.execution.source === 'manual' ? getManagedExecution(row.execution.record_id,{project_id:props.projectId},{silentError:true}) : getRequirementExecutionResult(row.execution.result_url,{silentError:true}));if(current!==generation||sequence!==executionSequence)return;if(data.project_id&&Number(data.project_id)!==Number(props.projectId))throw new Error('执行结果不属于当前项目');executionResult.value=data}
  catch(e){if(current===generation&&sequence===executionSequence)executionError.value=message(e,'执行结果加载失败')}
  finally{if(current===generation&&sequence===executionSequence)executionLoading.value=false}
}
async function confirmLeave(){return (await manualExecutionRef.value?.confirmLeave?.()) !== false}
async function closeManual(done){if(await confirmLeave())done()}
const isDirty=computed(()=>Boolean(manualExecutionRef.value?.isDirty))
const saving=computed(()=>Boolean(manualExecutionRef.value?.saving))
defineExpose({confirmLeave,isDirty,saving})
async function manualRecorded(){await load();emit('changed')}
async function load() {
  if(!parseRequirementId(props.requirementId)||!parseRequirementId(props.projectId))return
  const sequence=++loadSequence,current=generation;loading.value=true;error.value=''
  try{const {data}=await getRequirementTracking(props.requirementId,{project_id:props.projectId,environment_id:environmentId.value||undefined,execution_id:executionId.value||undefined},{silentError:true});if(current!==generation||sequence!==loadSequence)return;tracking.value=data}
  catch(e){if(current===generation&&sequence===loadSequence)error.value=message(e,'测试追踪加载失败')}
  finally{if(current===generation&&sequence===loadSequence)loading.value=false}
}
function environmentChanged(){executionId.value=null;load()}
function selectMetric(metric){if(metric.filter==='bugs'){activeTab.value='bugs';onlyOpenBugs.value=true}else{activeTab.value='cases';caseType.value='all';resultFilter.value=metric.filter}}
function openCaseList(type,id){router.push({name:'TestCaseManagement',params:{projectId:props.projectId},query:{projectName:route.query.projectName,requirement_id:String(props.requirementId),case_type:type,...(id?{case_id:String(id)}:{})}})}
async function openCase(row){
  if(row.case_type==='managed'){openCaseList('managed',row.id);return}
  const current=generation,sequence=++apiCaseSequence;apiCaseVisible.value=true;apiCase.value=null;apiCaseLoading.value=true;apiCaseError.value=''
  try{const {data}=await getLinkedApiCase(row.id,{silentError:true});if(current!==generation||sequence!==apiCaseSequence)return;if(Number(data.project_id)!==Number(props.projectId))throw new Error('该用例不属于当前项目');apiCase.value=data}
  catch(e){if(current===generation&&sequence===apiCaseSequence)apiCaseError.value=message(e,'用例加载失败')}
  finally{if(current===generation&&sequence===apiCaseSequence)apiCaseLoading.value=false}
}
function openBugList(id){router.push({name:'BugManagementNew',params:{projectId:props.projectId},query:{projectName:route.query.projectName,requirement_id:String(props.requirementId),...(id?{bug_id:String(id)}:{})}})}
function openRelations(command){if(!props.canEdit)return;relationKind.value=command==='bugs'?'bugs':'cases';relationCaseType.value=command;candidateKeyword.value='';candidatePage.value=1;selectedIds.value=[];candidateError.value='';relationVisible.value=true;loadCandidates()}
function alreadyLinked(row){return relationKind.value==='bugs'?tracking.value?.bugs.some(item=>item.id===row.id):tracking.value?.cases.some(item=>item.id===row.id&&item.case_type===relationCaseType.value)}
function searchCandidates(){clearTimeout(searchTimer);candidatePage.value=1;if(!candidateKeyword.value){loadCandidates();return}searchTimer=setTimeout(loadCandidates,300)}
function applyCandidateSearch(){clearTimeout(searchTimer);candidatePage.value=1;loadCandidates()}
async function loadCandidates(){
  const sequence=++candidateSequence,current=generation;candidateLoading.value=true;candidateError.value='';selectedIds.value=[];candidateTable.value?.clearSelection()
  try{const {data}=await getRequirementTrackingCandidates(props.requirementId,{project_id:props.projectId,kind:relationKind.value,case_type:relationKind.value==='cases'?relationCaseType.value:undefined,keyword:candidateKeyword.value.trim(),page:candidatePage.value,per_page:20},{silentError:true});if(current!==generation||sequence!==candidateSequence)return;candidates.value=data.items;candidateTotal.value=data.total}
  catch(e){if(current===generation&&sequence===candidateSequence){candidates.value=[];candidateError.value=message(e,'候选对象加载失败')}}finally{if(current===generation&&sequence===candidateSequence)candidateLoading.value=false}
}
async function linkSelected(){
  if(mutating.value||!selectedIds.value.length||!props.canEdit)return
  const current=generation;mutating.value=true;candidateError.value=''
  try{await addRequirementRelations(props.requirementId,{kind:relationKind.value,...(relationKind.value==='cases'?{case_type:relationCaseType.value}:{}),ids:selectedIds.value,project_id:props.projectId},{silentError:true});if(current!==generation)return;relationVisible.value=false;await load();emit('changed')}
  catch(e){if(current===generation)candidateError.value=message(e,'关联失败，已保留选择')}finally{if(current===generation)mutating.value=false}
}
async function unlink(kind,row){
  if(mutating.value||!props.canEdit)return
  try{await confirmRequirement(`仅解除与「${row.title}」的关联，原对象会保留。`,'解除关联',{confirmButtonText:'解除关联',cancelButtonText:'取消',type:'warning'})}catch{return}
  const current=generation;mutating.value=true;error.value=''
  try{await removeRequirementRelations(props.requirementId,{kind,...(kind==='cases'?{case_type:row.case_type}:{}),ids:[row.id],project_id:props.projectId},{silentError:true});if(current!==generation)return;await load();emit('changed')}
  catch(e){if(current===generation)error.value=message(e,'解除关联失败')}finally{if(current===generation)mutating.value=false}
}
function closeRelation(done){if(!mutating.value)done()}
watch(()=>[props.requirementId,props.projectId],()=>{generation++;loadSequence++;candidateSequence++;manualCase.value=null;apiCaseVisible.value=false;apiCase.value=null;executionVisible.value=false;executionResult.value=null;tracking.value=null;environmentId.value=null;executionId.value=null;relationVisible.value=false;load()},{immediate:true})
watch(()=>props.refreshKey,load)
onBeforeUnmount(()=>{generation++;clearTimeout(searchTimer)})
</script>
<style scoped>
.api-case-detail dt{font-size:12px;color:var(--el-text-color-secondary);margin:16px 0 8px}.api-case-detail dd{margin:0;overflow-wrap:anywhere}.api-case-detail pre{white-space:pre-wrap}
.tracking-section{margin-top:32px;border-top:1px solid var(--el-border-color-light);padding-top:24px}.section-heading{display:flex;align-items:center;justify-content:space-between;gap:12px}.section-heading h2{font-size:15px;margin:0}.scope-controls,.linked-actions{display:flex;gap:8px;margin:16px 0;flex-wrap:wrap;align-items:center}.scope-controls .el-select{width:180px}.linked-actions .el-select{width:150px}.tracking-stats{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:8px}.tracking-stats>button,.tracking-stats>div{border:1px solid var(--el-border-color-light);background:var(--el-bg-color);border-radius:6px;padding:12px;text-align:left;min-width:0}.tracking-stats>button{cursor:pointer}.tracking-stats>button:hover,.tracking-stats>.selected{border-color:var(--el-color-primary);background:var(--el-color-primary-light-9)}.tracking-stats span{display:block;font-size:12px;color:var(--el-text-color-regular)}.tracking-stats strong{display:block;font-size:20px;line-height:28px;color:var(--el-text-color-primary);font-weight:600}.metric-definition{font-size:12px;color:var(--el-text-color-secondary);line-height:1.7}.empty-copy{font-size:13px;color:var(--el-text-color-secondary)}.type-label{display:block;font-size:12px;color:var(--el-text-color-secondary)}.relations-table .el-button{white-space:normal;text-align:left;height:auto;line-height:1.6}a{color:var(--app-accent-text, var(--el-color-primary))}@media(max-width:640px){.tracking-stats{grid-template-columns:repeat(2,minmax(0,1fr))}.scope-controls .el-select{flex:1;min-width:150px}}
</style>
