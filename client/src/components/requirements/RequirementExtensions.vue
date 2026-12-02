<template>
  <section class="extensions-section" aria-label="需求组织与流程">
    <div class="section-heading"><h2>需求组织</h2><div v-if="data" class="personal-actions"><el-button :type="data.followed ? 'primary' : 'default'" :plain="data.followed" :loading="personalSaving" @click="togglePersonal('followed')">{{ data.followed ? '已关注' : '关注' }}</el-button><el-button :type="data.favorited ? 'primary' : 'default'" :plain="data.favorited" :disabled="personalSaving" @click="togglePersonal('favorited')">{{ data.favorited ? '已收藏' : '收藏' }}</el-button></div></div>
    <el-skeleton v-if="loading && !data" :rows="3" animated />
    <el-alert v-if="error" :title="error" type="error" :closable="false" show-icon><el-button v-if="!editing" link @click="reload">重新加载</el-button><el-button v-if="conflict" link @click="reloadLatest">重新加载最新版本</el-button></el-alert>
    <template v-if="data">
      <div class="section-subheading"><h3>父子需求与自定义字段</h3><el-button v-if="canEdit && !editing" link type="primary" @click="beginEdit">编辑</el-button></div>
      <el-form v-if="editing" ref="formRef" :model="form" label-position="top" :disabled="saving || !canEdit">
        <el-form-item label="父需求"><el-select v-model="form.parent_id" filterable remote clearable :remote-method="searchParents" :loading="parentsLoading" placeholder="输入名称或编号查找同项目需求" style="width:100%" @visible-change="value => value && loadParents('')"><el-option v-for="parent in parents" :key="parent.id" :value="parent.id" :label="`${parent.req_number || ''} ${parent.title}`" /></el-select><p v-if="parentError" class="field-error">{{ parentError }}</p></el-form-item>
        <div class="custom-fields"><el-form-item v-for="field in data.fields" :key="field.key" :label="field.label" :prop="`custom_values.${field.key}`" :rules="fieldRules(field)">
          <el-input v-if="field.type === 'text'" v-model="form.custom_values[field.key]" :maxlength="2000" />
          <el-input-number v-else-if="field.type === 'number'" v-model="form.custom_values[field.key]" controls-position="right" style="width:100%" />
          <el-date-picker v-else-if="field.type === 'date'" v-model="form.custom_values[field.key]" type="date" value-format="YYYY-MM-DD" style="width:100%" />
          <el-select v-else-if="field.type === 'select'" v-model="form.custom_values[field.key]" clearable style="width:100%"><el-option v-for="option in field.options" :key="option" :label="option" :value="option" /></el-select>
          <el-select v-else-if="field.type === 'boolean'" v-model="form.custom_values[field.key]" clearable placeholder="未设置"><el-option label="是" :value="true" /><el-option label="否" :value="false" /></el-select>
        </el-form-item></div>
        <div class="edit-actions"><el-button :disabled="saving" @click="cancelEdit">取消</el-button><el-button type="primary" :loading="saving" :disabled="!canEdit" @click="submit">保存组织信息</el-button></div>
      </el-form>
      <dl v-else class="organization-values"><div><dt>父需求</dt><dd><el-button v-if="data.parent_id" link type="primary" @click="openRequirement(data.parent_id)">{{ data.parent_title || `需求 #${data.parent_id}` }}</el-button><span v-else class="muted">未关联</span></dd></div><div v-for="field in data.fields" :key="field.key"><dt>{{ field.label }}</dt><dd>{{ displayValue(data.custom_values?.[field.key]) }}</dd></div></dl>
      <div v-if="data.children?.length" class="children-list"><h3>子需求 · {{ data.children.length }}</h3><el-button v-for="child in data.children" :key="child.id" link type="primary" @click="openRequirement(child.id)">{{ child.req_number }} {{ child.title }} · {{ statusLabel(child.status) }}</el-button></div>
      <div v-if="data.workflow?.enabled || data.history?.length" class="workflow-section">
        <h3>流程进展</h3><p class="muted">当前状态：{{ statusLabel(requirement.status) }}<template v-if="data.status_entered_at"> · 进入时间 {{ formatDate(data.status_entered_at) }}</template></p>
        <div v-if="data.progress" class="flow-progress">
          <template v-if="data.progress.enabled">
            <div class="progress-heading"><strong>节点进度 {{ data.progress.percent == null ? '不适用' : `${data.progress.percent}%` }}</strong><span>{{ data.progress.outcome === 'rejected' ? '已拒绝' : data.progress.outcome === 'completed' ? '流程已结束' : '流程进行中' }}</span></div>
            <progress v-if="data.progress.percent != null" :value="data.progress.percent" max="100" aria-label="节点进度" />
            <p class="muted">按当前节点配置计算，回退后同步回退进度；不代表实际工作量或测试通过率。</p>
          </template>
          <dl class="flow-times"><div><dt>流程开始</dt><dd>{{ data.progress.actual_started_at ? formatDate(data.progress.actual_started_at) : '未记录' }}</dd></div><div><dt>本次结束</dt><dd>{{ data.progress.actual_finished_at ? formatDate(data.progress.actual_finished_at) : data.progress.outcome === 'active' ? '尚未结束' : '未记录' }}</dd></div><div><dt>流程历时</dt><dd>{{ data.progress.elapsed_seconds == null ? '未知' : duration(data.progress.elapsed_seconds) }}</dd></div></dl>
          <p v-if="!data.progress.history_complete" class="muted">早期流转记录不完整，未推算流程开始时间和总历时。</p>
        </div>
        <div v-if="data.workflow.enabled" class="workflow-nodes"><span v-for="node in data.workflow.nodes" :key="node.status" :class="{current: node.status === requirement.status}">{{ node.label }}<small v-if="node.progress != null">{{ node.progress }}%</small><small v-if="node.status === requirement.status">当前节点</small></span></div>
        <div v-if="data.workflow.enabled && canEdit && !editing" class="workflow-actions"><div v-for="transition in data.available_transitions" :key="transition.to"><el-button :disabled="!transition.allowed || saving" :title="transition.allowed ? '' : '当前角色没有此流转权限'" @click="transitionTo(transition)">流转到 {{ transition.label }}</el-button><span v-if="transition.required_fields?.length" class="required-fields">需填写：{{ transition.required_fields.map(requiredLabel).join('、') }}</span></div></div>
        <p v-if="!data.history?.length" class="muted">尚未记录实际流转时间。</p>
        <ol v-else class="flow-history"><li v-for="entry in [...data.history].reverse()" :key="entry.id"><strong>{{ entry.from_status ? `${statusLabel(entry.from_status)} → ` : '' }}{{ statusLabel(entry.to_status) }}</strong><span>{{ entry.operator_name || '系统' }} · {{ formatDate(entry.started_at) }} — {{ entry.ended_at ? formatDate(entry.ended_at) : '当前状态' }}</span><span>停留 {{ duration(entry.duration_seconds) }}</span></li></ol>
      </div>
    </template>
  </section>
</template>
<script setup>
import { useRequirementConfirm } from '../../utils/requirementConfirmation'
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { getRequirementExtensions, updateRequirementExtensions, updateRequirementPersonal, updateRequirement, getRequirements } from '../../api/requirement'
import { parseRequirementId } from '../../utils/requirementWorkbench'
const confirmRequirement = useRequirementConfirm()

const props=defineProps({requirementId:[String,Number],projectId:[String,Number],requirement:{type:Object,default:()=>({})},metadata:{type:Object,default:()=>({})},canEdit:Boolean,refreshKey:[String,Number]})
const emit=defineEmits(['saved'])
const route=useRoute(),router=useRouter(),data=ref(null),loading=ref(false),error=ref(''),conflict=ref(false),editing=ref(false),saving=ref(false),personalSaving=ref(false),formRef=ref(null),form=ref({parent_id:null,custom_values:{}}),parents=ref([]),parentsLoading=ref(false),parentError=ref('')
let baseline='',generation=0,loadSequence=0,parentSequence=0,parentTimer
const isDirty=computed(()=>editing.value&&JSON.stringify(form.value)!==baseline)
const message=(e,fallback)=>e.response?.data?.message||e.message||fallback
const statusLabel=status=>props.metadata.statuses?.find(item=>item.value===status)?.label||status
const formatDate=value=>String(value||'').replace('T',' ').slice(0,16)
const displayValue=value=>value==null||value===''?'未设置':typeof value==='boolean'?(value?'是':'否'):String(value)
const duration=seconds=>{const minutes=Math.floor(Number(seconds||0)/60);return minutes>=1440?`${Math.floor(minutes/1440)}天${Math.floor(minutes%1440/60)}小时`:minutes>=60?`${Math.floor(minutes/60)}小时${minutes%60}分钟`:`${minutes}分钟`}
function requiredLabel(key){if(key.startsWith('custom.'))return data.value.fields.find(field=>field.key===key.slice(7))?.label||key.slice(7);return {title:'名称',description:'描述',owner_id:'负责人',planned_start_date:'计划开始日期',planned_end_date:'计划结束日期',sprint_id:'冲刺',assignee_ids:'关联人'}[key]||key}
function fieldRules(field){return [{validator:(_rule,value,callback)=>{if(field.required&&(value==null||value===''))callback(new Error(`请填写${field.label}`));else callback()},trigger:'change'}]}
async function reload(){
  if(!parseRequirementId(props.requirementId)||!parseRequirementId(props.projectId))return
  const sequence=++loadSequence,current=generation;loading.value=true;error.value=''
  try{const response=await getRequirementExtensions(props.requirementId,{silentError:true});if(current!==generation||sequence!==loadSequence)return;data.value=response.data;conflict.value=false}
  catch(e){if(current===generation&&sequence===loadSequence)error.value=message(e,'组织信息加载失败')}
  finally{if(current===generation&&sequence===loadSequence)loading.value=false}
}
function beginEdit(){form.value={parent_id:data.value.parent_id||null,custom_values:{...(data.value.custom_values||{})}};baseline=JSON.stringify(form.value);parents.value=data.value.parent_id?[{id:data.value.parent_id,title:data.value.parent_title}]:[];error.value='';conflict.value=false;editing.value=true}
function discard(){editing.value=false;error.value='';conflict.value=false;form.value={parent_id:null,custom_values:{}};baseline=''}
async function cancelEdit(){if(isDirty.value){try{await confirmRequirement('本次组织信息修改尚未保存，确定放弃？','放弃修改',{confirmButtonText:'放弃',cancelButtonText:'继续编辑'})}catch{return}}discard()}
async function submit(){
  if(saving.value||!props.canEdit||!editing.value)return false
  try{await formRef.value.validate()}catch{return false}
  if(saving.value)return false
  if(!isDirty.value){discard();return true}
  const current=generation;saving.value=true;error.value='';conflict.value=false
  try{const response=await updateRequirementExtensions(props.requirementId,{version:data.value.version,parent_id:form.value.parent_id||null,custom_values:form.value.custom_values},{silentError:true});if(current!==generation)return false;data.value=response.data;discard();emit('saved',response.data);return true}
  catch(e){if(current===generation){conflict.value=[409,428].includes(e.response?.status);error.value=message(e,'保存失败，输入已保留')}return false}
  finally{if(current===generation)saving.value=false}
}
async function reloadLatest(){try{await confirmRequirement('加载最新版本将放弃当前组织信息修改。','重新加载',{confirmButtonText:'放弃并加载',cancelButtonText:'继续编辑'});discard();await reload()}catch{}}
async function togglePersonal(field){
  if(personalSaving.value||!data.value)return
  const current=generation;personalSaving.value=true;error.value=''
  try{const response=await updateRequirementPersonal(props.requirementId,{[field]:!data.value[field]},{silentError:true});if(current===generation){loadSequence++;loading.value=false;data.value={...data.value,...response.data}}}
  catch(e){if(current===generation)error.value=message(e,'操作失败，请重试')}
  finally{if(current===generation)personalSaving.value=false}
}
function searchParents(keyword){clearTimeout(parentTimer);parentTimer=setTimeout(()=>loadParents(keyword),300)}
async function loadParents(keyword){
  const sequence=++parentSequence,current=generation;parentsLoading.value=true;parentError.value=''
  try{const response=await getRequirements({project_id:props.projectId,keyword:keyword.trim(),page:1,per_page:20},{silentError:true});if(current!==generation||sequence!==parentSequence)return;const chosen=parents.value.find(item=>item.id===form.value.parent_id);parents.value=response.data.items.filter(item=>item.id!==Number(props.requirementId));if(chosen&&!parents.value.some(item=>item.id===chosen.id))parents.value.unshift(chosen)}
  catch(e){if(current===generation&&sequence===parentSequence)parentError.value=message(e,'父需求候选加载失败')}
  finally{if(current===generation&&sequence===parentSequence)parentsLoading.value=false}
}
function openRequirement(id){router.push({name:'RequirementDetail',params:{projectId:props.projectId,reqId:id},query:{projectName:route.query.projectName,returnTo:route.query.returnTo||(route.name==='RequirementManagement'?route.fullPath:undefined)}})}
async function transitionTo(transition){
  if(saving.value||!transition.allowed||!props.canEdit||editing.value)return
  try{await confirmRequirement(`将需求从「${statusLabel(props.requirement.status)}」流转到「${transition.label}」？`,'确认流转',{confirmButtonText:'确认流转',cancelButtonText:'取消'})}catch{return}
  const current=generation;saving.value=true;error.value='';conflict.value=false
  try{const response=await updateRequirement(props.requirementId,{status:transition.to,version:data.value.version,project_id:props.projectId},{silentError:true});if(current!==generation)return;emit('saved',response.data);await reload()}
  catch(e){if(current===generation){conflict.value=[409,428].includes(e.response?.status);error.value=message(e,'流转失败，请检查必填字段')}}
  finally{if(current===generation)saving.value=false}
}
watch(()=>[props.requirementId,props.projectId],()=>{generation++;loadSequence++;parentSequence++;data.value=null;editing.value=false;reload()},{immediate:true})
watch(()=>props.refreshKey,()=>{if(!isDirty.value)reload()})
onBeforeUnmount(()=>{generation++;clearTimeout(parentTimer)})
defineExpose({isDirty,editing,saving,submit,discard,reload})
</script>
<style scoped>
.flow-progress{border:1px solid var(--el-border-color-light);border-radius:8px;padding:14px;margin:14px 0}.progress-heading{display:flex;align-items:center;justify-content:space-between;gap:8px;font-size:13px}.progress-heading span{color:var(--el-text-color-regular);font-size:12px}.flow-progress progress{width:100%;height:8px;margin-top:12px;accent-color:var(--el-color-primary)}.flow-times{display:flex;flex-wrap:wrap;gap:16px 24px;margin:14px 0 0}.flow-times dt{font-size:12px;color:var(--el-text-color-secondary)}.flow-times dd{font-size:13px;margin:6px 0 0}

.extensions-section{margin-top:28px;padding-top:24px;border-top:1px solid var(--el-border-color-light)}.section-heading,.section-subheading{display:flex;align-items:center;justify-content:space-between;gap:12px}.section-heading h2{font-size:15px;margin:0}.section-subheading{margin:20px 0 12px}h3{font-size:14px;font-weight:600;margin:0}.personal-actions{display:flex;gap:8px}.personal-actions .el-button{margin:0}.custom-fields,.organization-values{display:grid;grid-template-columns:1fr 1fr;gap:12px 20px}.organization-values{margin:0}.organization-values dt{font-size:12px;color:var(--el-text-color-regular);margin-bottom:8px}.organization-values dd{margin:0;font-size:14px;overflow-wrap:anywhere;min-height:24px}.organization-values .el-button{white-space:normal;height:auto;text-align:left;line-height:1.6}.edit-actions{display:flex;justify-content:flex-end;gap:8px}.children-list{display:flex;align-items:flex-start;flex-direction:column;gap:8px;margin-top:20px}.children-list .el-button{margin:0;white-space:normal;text-align:left;height:auto;line-height:1.5}.muted{color:var(--el-text-color-secondary);font-size:13px;line-height:1.6}.field-error{color:var(--el-color-danger);font-size:12px}.workflow-section{margin-top:24px;padding-top:20px;border-top:1px solid var(--el-border-color-lighter)}.workflow-nodes{display:flex;flex-wrap:wrap;gap:8px;margin:16px 0}.workflow-nodes>span{display:flex;gap:6px;align-items:center;padding:8px 12px;border-radius:6px;background:var(--el-bg-color-page);font-size:13px}.workflow-nodes>.current{background:var(--el-color-primary-light-9);color:var(--app-accent-text, var(--el-color-primary))}.workflow-nodes small{font-size:11px}.workflow-actions{display:grid;gap:8px}.required-fields{display:block;margin-top:4px;color:var(--el-text-color-secondary);font-size:12px}.flow-history{list-style:none;padding:0;margin:20px 0 0}.flow-history li{display:grid;gap:6px;padding:0 0 20px 16px;border-left:2px solid var(--el-border-color-light);font-size:12px;color:var(--el-text-color-regular)}.flow-history strong{font-size:13px;color:var(--el-text-color-primary)}@media(max-width:640px){.custom-fields,.organization-values{grid-template-columns:1fr}.section-heading{align-items:flex-start;flex-direction:column}}
</style>
