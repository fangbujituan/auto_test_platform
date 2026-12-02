<template>
  <section class="manual-executions" aria-label="管理用例人工执行">
    <div class="manual-heading"><h3>人工执行记录</h3><el-button v-if="metadata?.can_record" size="small" type="primary" :disabled="saving" @click="formVisible = !formVisible">{{ formVisible ? '收起记录表单' : '记录执行' }}</el-button></div>
    <p v-if="metadata?.case_title || caseTitle" class="manual-case-title">{{ metadata?.case_title || caseTitle }}</p>
    <p class="manual-hint">记录实际人工执行结果；同一测试轮次可供本项目多个用例复用。更正结果请追加记录，历史证据会保留。</p>
    <el-alert v-if="error" :title="error" type="error" :closable="false" show-icon /><el-button v-if="error" link @click="load">重新加载</el-button>
    <el-skeleton v-if="loading" :rows="3" animated />
    <el-form v-if="metadata?.can_record && formVisible" label-position="top" class="record-form" @submit.prevent="record">
      <el-form-item label="测试轮次（项目共用）" required>
        <el-select v-model="form.round_id" filterable remote :remote-method="searchRounds" :loading="roundLoading" :disabled="saving" placeholder="搜索并选择已有轮次" aria-label="测试轮次">
          <el-option v-for="round in rounds" :key="round.id" :value="round.id" :label="`${round.name} · ${round.environment_name}`" />
        </el-select>
        <el-button v-if="roundHasMore" link :disabled="roundLoading || saving" @click="moreRounds">加载更多轮次</el-button>
        <el-button link type="primary" :disabled="saving" @click="newRoundVisible = !newRoundVisible">{{ newRoundVisible ? '收起新建轮次' : '新建轮次' }}</el-button>
      </el-form-item>
      <div v-if="newRoundVisible" class="new-round">
        <el-input v-model="newRound.name" maxlength="100" :disabled="saving" placeholder="例如：本期回归第 1 轮" aria-label="轮次名称" />
        <el-select v-model="newRound.environment_id" :disabled="saving" aria-label="新轮次环境"><el-option label="未指定环境" :value="0" /><el-option v-for="env in metadata.environments" :key="env.id" :label="env.name" :value="env.id" /></el-select>
        <p class="manual-hint">轮次创建后环境固定；未指定环境的记录只计入全部环境。</p>
        <el-button :loading="savingRound" :disabled="savingRecord || !newRound.name.trim()" @click="createRound">创建并选中</el-button>
      </div>
      <p v-if="selectedRound" class="manual-hint">本次环境：{{ selectedRound.environment_name }} · 共享轮次 #{{ selectedRound.id }}</p>
      <el-form-item label="实际执行结果" required><el-select v-model="form.status" :disabled="saving" aria-label="实际执行结果"><el-option v-for="state in metadata.statuses" :key="state.value" :label="state.label" :value="state.value" /></el-select></el-form-item>
      <el-form-item :label="['failed','error'].includes(form.status) ? '执行说明（必填）' : '执行说明'" :required="['failed','error'].includes(form.status)"><el-input v-model="form.notes" type="textarea" :rows="3" maxlength="10000" show-word-limit :disabled="saving" placeholder="记录实际观察、问题及证据链接" aria-label="执行说明" /></el-form-item>
      <el-alert v-if="saveError" :title="saveError" type="error" :closable="false" show-icon />
      <el-button type="primary" :loading="savingRecord" :disabled="savingRound || !canSubmit" native-type="submit">保存执行记录</el-button>
    </el-form>
    <el-table v-if="!loading && metadata" :data="history" size="small" empty-text="暂无人工执行记录">
      <el-table-column label="测试轮次 / 环境" min-width="170"><template #default="{row}"><el-button link type="primary" @click="selectedRecord = row">{{ row.round.name }}</el-button><span class="manual-subtitle">{{ row.environment_name }}</span></template></el-table-column>
      <el-table-column label="结果" width="100"><template #default="{row}"><el-tag :type="stateType(row.status)" size="small">{{ stateLabel(row.status) }}</el-tag></template></el-table-column>
      <el-table-column label="执行人 / 时间" min-width="145"><template #default="{row}">{{ row.actor_name }}<span class="manual-subtitle">{{ date(row.created_at) }}</span></template></el-table-column>
    </el-table>
    <el-pagination v-if="total > 10" small layout="total, prev, pager, next" :total="total" :current-page="page" :page-size="10" @current-change="changePage" />
    <el-dialog :model-value="Boolean(selectedRecord)" title="人工执行详情" width="620px" :style="{maxWidth:'calc(100vw - 32px)'}" append-to-body @update:model-value="value => { if (!value) selectedRecord = null }">
      <dl v-if="selectedRecord" class="execution-detail"><dt>用例</dt><dd>{{ selectedRecord.case_no }} {{ selectedRecord.case_title }}</dd><dt>测试轮次 / 环境</dt><dd>{{ selectedRecord.round.name }} · {{ selectedRecord.environment_name }}</dd><dt>实际结果</dt><dd>{{ stateLabel(selectedRecord.status) }}</dd><dt>执行人 / 时间</dt><dd>{{ selectedRecord.actor_name }} · {{ date(selectedRecord.created_at) }}</dd><dt>执行说明</dt><dd class="notes">{{ selectedRecord.notes || '未填写说明' }}</dd></dl>
    </el-dialog>
  </section>
</template>
<script setup>
import { useRequirementConfirm } from '../../utils/requirementConfirmation'
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate } from 'vue-router'
import { ElMessage } from 'element-plus'
import { getManagedExecutionMetadata, getManagedExecutionRounds, createManagedExecutionRound, getManagedExecutions, createManagedExecution } from '../../api/managedCaseExecution'
import { parseRequirementId } from '../../utils/requirementWorkbench'

const confirmRequirement = useRequirementConfirm()

const props = defineProps({ projectId: [String, Number], caseId: [String, Number], caseTitle: String })
const emit = defineEmits(['recorded'])
const metadata=ref(null), loading=ref(false), error=ref(''), history=ref([]), total=ref(0), page=ref(1)
const formVisible=ref(false), newRoundVisible=ref(false), savingRound=ref(false), savingRecord=ref(false), saveError=ref('')
const rounds=ref([]), roundTotal=ref(0), roundHasMore=ref(false), roundLoading=ref(false), selectedRecord=ref(null)
const form=reactive({round_id:null,status:'passed',notes:''}),newRound=reactive({name:'',environment_id:0})
const saving=computed(()=>savingRound.value||savingRecord.value)
const draftSnapshot=()=>JSON.stringify({form:{...form},newRound:{...newRound}})
const cleanSnapshot=ref(draftSnapshot())
const isDirty=computed(()=>draftSnapshot()!==cleanSnapshot.value)
const selectedRound=computed(()=>rounds.value.find(row=>row.id===form.round_id))
const canSubmit=computed(()=>form.round_id && form.status && (!['failed','error'].includes(form.status)||form.notes.trim()))
const date=value=>String(value||'—').replace('T',' ').slice(0,19)
const stateLabel=value=>metadata.value?.statuses.find(state=>state.value===value)?.label||'未知状态'
const stateType=value=>value==='passed'?'success':['failed','error'].includes(value)?'danger':['queued','running'].includes(value)?'warning':'info'
const message=(e,fallback)=>e.response?.data?.message||e.message||fallback
const params=()=>({project_id:props.projectId,case_id:props.caseId})
let generation=0,loadSequence=0,roundSequence=0,roundPage=1,roundKeyword='',roundRequest=null,recordRequest=null,leaveConfirmation=null
function requestId(){return globalThis.crypto?.randomUUID?.()||`manual-${Date.now()}-${Math.random().toString(36).slice(2)}`}
function pendingRequest(previous,payload){const fingerprint=JSON.stringify(payload);return previous?.fingerprint===fingerprint?previous:{fingerprint,payload:{...payload,client_request_id:requestId()}}}
async function load(){
  if(!parseRequirementId(props.projectId)||!parseRequirementId(props.caseId))return
  const current=generation,sequence=++loadSequence;loading.value=true;error.value=''
  try{const [meta,list]=await Promise.all([getManagedExecutionMetadata(params(),{silentError:true}),getManagedExecutions({...params(),page:page.value,per_page:10},{silentError:true})]);if(current!==generation||sequence!==loadSequence)return;metadata.value=meta.data;history.value=list.data.items;total.value=list.data.total}
  catch(e){if(current===generation&&sequence===loadSequence){metadata.value=null;history.value=[];error.value=message(e,'人工执行记录加载失败')}}
  finally{if(current===generation&&sequence===loadSequence)loading.value=false}
}
async function loadRounds(append=false){
  const current=generation,sequence=++roundSequence,targetPage=append?roundPage+1:1;roundLoading.value=true
  try{const {data}=await getManagedExecutionRounds({project_id:props.projectId,page:targetPage,per_page:20,keyword:roundKeyword},{silentError:true});if(current!==generation||sequence!==roundSequence)return;const selected=selectedRound.value;rounds.value=[...new Map((append?[...rounds.value,...data.items]:data.items).map(row=>[row.id,row])).values()];if(selected&&!rounds.value.some(item=>item.id===selected.id))rounds.value.unshift(selected);roundPage=targetPage;roundTotal.value=data.total;roundHasMore.value=targetPage*20<data.total;saveError.value=''}
  catch(e){if(current===generation&&sequence===roundSequence)saveError.value=message(e,'测试轮次加载失败')}
  finally{if(current===generation&&sequence===roundSequence)roundLoading.value=false}
}
function searchRounds(keyword){roundKeyword=keyword;roundPage=1;loadRounds()}
function moreRounds(){loadRounds(true)}
async function createRound(){
  if(saving.value||!newRound.name.trim()||!metadata.value?.can_record)return
  const current=generation;savingRound.value=true;saveError.value=''
  roundRequest=pendingRequest(roundRequest,{project_id:Number(props.projectId),name:newRound.name.trim(),environment_id:newRound.environment_id||null})
  try{const {data}=await createManagedExecutionRound(roundRequest.payload,{silentError:true});if(current!==generation)return;rounds.value=[data,...rounds.value.filter(row=>row.id!==data.id)];form.round_id=data.id;newRoundVisible.value=false;roundRequest=null;newRound.name=''}
  catch(e){if(current===generation)saveError.value=message(e,'轮次创建失败，已保留填写内容，可重试')}
  finally{if(current===generation)savingRound.value=false}
}
async function record(){
  if(saving.value||!canSubmit.value||!metadata.value?.can_record)return
  const current=generation;savingRecord.value=true;saveError.value=''
  recordRequest=pendingRequest(recordRequest,{project_id:Number(props.projectId),case_id:Number(props.caseId),round_id:form.round_id,status:form.status,notes:form.notes.trim()})
  try{const {data}=await createManagedExecution(recordRequest.payload,{silentError:true});if(current!==generation)return;recordRequest=null;form.notes='';formVisible.value=false;page.value=1;cleanSnapshot.value=draftSnapshot();emit('recorded',data);await load()}
  catch(e){if(current===generation)saveError.value=message(e,'保存失败，已保留记录内容，可重试')}
  finally{if(current===generation)savingRecord.value=false}
}
function changePage(value){page.value=value;load()}
function confirmLeave(){
  if(saving.value){ElMessage.warning('执行记录正在保存，请等待保存结果后再离开');return Promise.resolve(false)}
  if(leaveConfirmation)return leaveConfirmation
  if(!isDirty.value)return Promise.resolve(true)
  // A dialog close and route guard can arrive together. They must share one decision.
  leaveConfirmation=(async()=>{
    try{await confirmRequirement('人工执行记录尚未保存，离开将放弃当前填写内容。','未保存的执行记录',{confirmButtonText:'放弃并离开',cancelButtonText:'继续填写',type:'warning'});const clean=JSON.parse(cleanSnapshot.value);Object.assign(form,clean.form);Object.assign(newRound,clean.newRound);roundRequest=null;recordRequest=null;saveError.value='';formVisible.value=false;newRoundVisible.value=false;return true}catch{return false}
  })().finally(()=>{leaveConfirmation=null})
  return leaveConfirmation
}
defineExpose({confirmLeave,isDirty,saving})
onBeforeRouteLeave(confirmLeave)
onBeforeRouteUpdate(confirmLeave)
function beforeUnload(event){if(isDirty.value||saving.value){event.preventDefault();event.returnValue=''}}
onMounted(()=>window.addEventListener('beforeunload',beforeUnload))
watch(formVisible,value=>{if(value)loadRounds()})
watch(()=>[props.projectId,props.caseId],()=>{generation++;loadSequence++;roundSequence++;metadata.value=null;history.value=[];total.value=0;page.value=1;formVisible.value=false;newRoundVisible.value=false;savingRound.value=false;savingRecord.value=false;saveError.value='';rounds.value=[];roundHasMore.value=false;selectedRecord.value=null;Object.assign(form,{round_id:null,status:'passed',notes:''});Object.assign(newRound,{name:'',environment_id:0});cleanSnapshot.value=draftSnapshot();roundRequest=null;recordRequest=null;roundPage=1;roundKeyword='';load()},{immediate:true})
onBeforeUnmount(()=>{generation++;window.removeEventListener('beforeunload',beforeUnload)})
</script>
<style scoped>
.manual-executions{margin-top:24px;border-top:1px solid var(--el-border-color-light);padding-top:16px}.manual-heading{display:flex;align-items:center;justify-content:space-between;gap:12px}.manual-heading h3{font-size:14px;margin:0}.manual-hint,.manual-subtitle{font-size:12px;color:var(--el-text-color-regular);line-height:1.7}.manual-subtitle{display:block}.record-form{padding:16px;background:var(--el-fill-color-light);border-radius:6px;margin-bottom:16px}.record-form .el-select{width:100%}.record-form .el-alert{margin-bottom:12px}.new-round{padding:12px;border:1px solid var(--el-border-color);border-radius:6px;margin-bottom:16px}.new-round .el-select{margin-top:8px}.execution-detail dt{font-size:12px;color:var(--el-text-color-secondary);margin:16px 0 8px}.execution-detail dd{margin:0;overflow-wrap:anywhere}.notes{white-space:pre-wrap}
</style>
