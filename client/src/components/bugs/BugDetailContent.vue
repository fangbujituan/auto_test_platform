<template>
  <div class="bug-detail-content">
    <el-skeleton v-if="loading && !detail" :rows="10" animated />
    <div v-else-if="loadError" class="detail-error" role="alert"><h3>{{ errorTitle }}</h3><p>{{ loadError }}</p><el-button @click="reload">重新加载</el-button></div>
    <template v-else-if="detail">
      <div class="detail-actions">
        <div class="status-actions"><el-tag :type="detail.status === 'closed' ? 'success' : 'info'">{{ label('statuses', detail.status) }}</el-tag><el-dropdown v-if="canEdit && detail.allowed_transitions?.length && !editing" @command="beginTransition"><el-button :disabled="busy">流转状态</el-button><template #dropdown><el-dropdown-menu><el-dropdown-item v-for="status in detail.allowed_transitions" :key="status" :command="status">{{ label('statuses', status) }}</el-dropdown-item></el-dropdown-menu></template></el-dropdown></div>
        <div class="edit-actions">
          <template v-if="editing"><el-button :disabled="saving" @click="cancelEdit">取消</el-button><el-button type="primary" :loading="saving" :disabled="conflict" @click="save">保存修改</el-button></template>
          <template v-else><el-button :disabled="busy" :type="detail.followed ? 'primary' : 'default'" plain @click="togglePersonal('followed')">{{ detail.followed ? '已关注' : '关注' }}</el-button><el-button :disabled="busy" :type="detail.favorited ? 'warning' : 'default'" plain @click="togglePersonal('favorited')">{{ detail.favorited ? '已收藏' : '收藏' }}</el-button><el-button v-if="canEdit" :disabled="busy" type="primary" @click="startEdit">编辑</el-button><el-button v-if="canDelete" :disabled="busy" type="danger" plain @click="remove">删除</el-button></template>
        </div>
      </div>
      <el-alert v-if="saveError" class="save-error" :title="saveError" type="error" :closable="false" show-icon><template v-if="conflict"><p>本地修改已保留。获取最新数据并核对冲突后，再次保存。</p><el-button :loading="refreshingConflict" @click="refreshConflict">获取最新版本</el-button></template></el-alert>
      <el-alert v-if="reviewChanges.length" class="save-error" type="warning" title="以下字段同时被修改，请核对后保存" :closable="false"><p v-for="change in reviewChanges" :key="change.field">{{ fieldLabels[change.field] || change.field }}：最新值为「{{ plainValue(change.server) }}」，表单中保留了你的修改。</p></el-alert>
      <el-tabs v-model="activeTab" class="detail-tabs">
        <el-tab-pane label="缺陷信息" name="details" />
        <el-tab-pane label="评论与备注" name="comments" />
        <el-tab-pane label="操作记录" name="activities" />
      </el-tabs>
      <div v-show="activeTab === 'details'">
        <BugForm v-if="editing" ref="formRef" v-model="form" :project-id="projectId" :metadata="metadata" :disabled="saving" @description-ready="normalizeBaseline" />
        <div v-else class="detail-reading">
          <section class="detail-section"><h2>缺陷信息</h2><dl class="detail-attributes">
            <div><dt>优先级</dt><dd><span :class="`priority-${detail.priority}`">{{ label('priorities', detail.priority) }}</span></dd></div>
            <div><dt>严重程度</dt><dd>{{ label('severities', detail.severity) }}</dd></div>
            <div><dt>当前负责人</dt><dd>{{ detail.current_owner_name || '未分配' }}</dd></div>
            <div><dt>经办人</dt><dd>{{ detail.assignee_name || '未分配' }}</dd></div>
            <div><dt>报告人</dt><dd>{{ detail.reporter_name || '—' }}</dd></div>
            <div><dt>验证人员</dt><dd>{{ detail.verifier_name || '未指定' }}</dd></div>
            <div v-for="field in classificationFields" :key="field.key"><dt>{{ field.label }}</dt><dd>{{ optionLabel(field.key, detail[field.key]) }}</dd></div>
            <div><dt>发现版本</dt><dd>{{ detail.version || '未设置' }}</dd></div>
            <div class="wide"><dt>标签</dt><dd class="tag-list"><el-tag v-for="tag in detail.tags || []" :key="tag" type="info">{{ tag }}</el-tag><span v-if="!detail.tags?.length">未设置</span></dd></div>
          </dl></section>
          <section class="detail-section"><h2>问题描述</h2><RequirementDescription :content="detail.description || ''" /></section>
          <section v-for="field in reproductionFields" :key="field.key" class="detail-section"><h2>{{ field.label }}</h2><p class="multiline">{{ detail[field.key] || '未填写' }}</p></section>
          <section v-if="detail.attachments?.length" class="detail-section"><h2>附件</h2><ul class="attachment-list"><li v-for="(attachment, index) in detail.attachments" :key="index"><a v-if="safeAttachment(attachment)" :href="safeAttachment(attachment)" target="_blank" rel="noopener noreferrer">{{ attachment.name || '附件 ' + (index + 1) }}</a><span v-else>{{ attachment.name || '附件 ' + (index + 1) }}（暂无可访问地址）</span></li></ul></section>
          <section class="detail-section"><h2>关联需求</h2><div v-if="detail.related_requirements?.length" class="related-list"><a v-for="item in detail.related_requirements" :key="item.id" :href="`/projects/${projectId}/requirements/${item.id}`" @click.prevent="openRequirement(item.id)"><span>{{ item.req_number || '#' + item.id }}</span>{{ item.title }}</a></div><p v-else class="empty-value">未关联需求</p></section>
          <section class="detail-section"><h2>排期与处理</h2><dl class="detail-attributes"><div class="wide"><dt>计划排期</dt><dd>{{ detail.planned_start_date || '开始未定' }} — {{ detail.planned_end_date || '结束未定' }}</dd></div><div><dt>创建时间</dt><dd>{{ formatDate(detail.created_at) }}</dd></div><div><dt>更新时间</dt><dd>{{ formatDate(detail.updated_at) }}</dd></div><div><dt>解决时间</dt><dd>{{ formatDate(detail.resolved_at) }}</dd></div><div><dt>关闭时间</dt><dd>{{ formatDate(detail.closed_at) }}</dd></div></dl><div v-for="field in resolutionFields" :key="field.key" class="resolution-field"><h3>{{ field.label }}</h3><p class="multiline">{{ detail[field.key] || '未填写' }}</p></div></section>
        </div>
      </div>
      <BugActivity ref="activityRef" v-show="activeTab !== 'details'" :mode="activeTab === 'activities' ? 'activities' : 'comments'" :project-id="projectId" :bug-id="bugId" :can-comment="permissions.comment === true" :metadata="metadata" :refresh-key="detail.revision" />
    </template>
    <el-dialog v-model="transitionVisible" :title="`流转为${label('statuses', transitionTarget)}`" width="500px" append-to-body :close-on-click-modal="false" :close-on-press-escape="!transitionSaving" :show-close="!transitionSaving" @keydown.esc.stop>
      <p class="transition-hint">状态变更将同步更新当前负责人，并写入操作记录。</p>
      <el-form label-position="top" :disabled="transitionSaving">
        <el-form-item v-if="transitionTarget === 'resolved'" label="解决说明" required><el-input v-model="transitionNote" type="textarea" :autosize="{minRows:3,maxRows:8}" placeholder="说明修复内容和验证建议" /></el-form-item>
        <el-form-item v-else-if="transitionTarget === 'closed'" label="验证确认结果" required><el-input v-model="transitionNote" type="textarea" :autosize="{minRows:3,maxRows:8}" placeholder="说明验证范围与结论" /></el-form-item>
        <el-form-item v-else-if="['terminated','invalid','deferred','on_hold','reopened'].includes(transitionTarget)" label="处理说明"><el-input v-model="transitionNote" type="textarea" :autosize="{minRows:3,maxRows:8}" placeholder="补充流转原因" /></el-form-item>
      </el-form>
      <el-alert v-if="transitionError" :title="transitionError" type="error" :closable="false"><el-button v-if="transitionConflict" :loading="refreshingConflict" @click="refreshTransition">获取最新状态</el-button></el-alert>
      <template #footer><el-button :disabled="transitionSaving" @click="transitionVisible = false">取消</el-button><el-button type="primary" :loading="transitionSaving" :disabled="transitionConflict" @click="commitTransition">确认流转</el-button></template>
    </el-dialog>
  </div>
</template>
<script setup>
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { getBug, updateBug, deleteBug, updateBugPersonal } from '../../api/bug'
import { useRequirementConfirm } from '../../utils/requirementConfirmation'
import { cleanRequirementHtml } from '../requirements/requirementRichText'
import RequirementDescription from '../requirements/RequirementDescription.vue'
import BugForm from './BugForm.vue'
import BugActivity from './BugActivity.vue'
const props=defineProps({projectId:{type:[Number,String],required:true},bugId:{type:[Number,String],required:true},metadata:{type:Object,default:()=>({})}})
const emit=defineEmits(['loaded','saved','deleted'])
const router=useRouter(), confirm=useRequirementConfirm()
const detail=ref(null),loading=ref(false),loadError=ref(''),loadStatus=ref(0),editing=ref(false),saving=ref(false),deleting=ref(false),personalSaving=ref(false),saveError=ref(''),conflict=ref(false),refreshingConflict=ref(false),reviewChanges=ref([])
const form=ref({}),baseline=ref({}),formRef=ref(null),activityRef=ref(null),activeTab=ref('details')
const transitionVisible=ref(false),transitionTarget=ref(''),transitionNote=ref(''),transitionSaving=ref(false),transitionError=ref(''),transitionConflict=ref(false)
let generation=0,controller=null,disposed=false,transitionRevision=null,leavePromise=null
const permissions=computed(()=>({...props.metadata.permissions,...detail.value?.permissions})),canEdit=computed(()=>permissions.value.edit===true),canDelete=computed(()=>permissions.value.delete===true)
const formDirty=computed(()=>editing.value&&JSON.stringify(formValue(form.value))!==JSON.stringify(formValue(baseline.value)))
const isDirty=computed(()=>formDirty.value||activityRef.value?.isDirty===true||Boolean(transitionVisible.value&&transitionNote.value.trim()))
const busy=computed(()=>saving.value||deleting.value||personalSaving.value||transitionSaving.value||refreshingConflict.value||activityRef.value?.sending===true)
const errorTitle=computed(()=>loadStatus.value===403?'没有查看权限':loadStatus.value===404?'缺陷不存在或已删除':'缺陷加载失败')
const textFields=['title','description','category','module','environment','version','steps_to_reproduce','actual_result','expected_result','terminal_type','issue_type','discovery_stage','discovery_method','root_cause','resolution_note','developer_result','verification_result']
const classificationFields=[{key:'category',label:'业务分类'},{key:'module',label:'所属模块'},{key:'terminal_type',label:'终端分类'},{key:'issue_type',label:'问题类型'},{key:'discovery_stage',label:'发现阶段'},{key:'discovery_method',label:'发现方式'},{key:'environment',label:'发生环境'}]
const reproductionFields=[{key:'steps_to_reproduce',label:'复现步骤'},{key:'actual_result',label:'实际结果'},{key:'expected_result',label:'预期结果'}]
const resolutionFields=[{key:'root_cause',label:'产生归因'},{key:'resolution_note',label:'解决说明'},{key:'developer_result',label:'研发确认结果'},{key:'verification_result',label:'验证确认结果'}]
const fieldLabels={title:'名称',description:'描述',priority:'优先级',severity:'严重程度',assignee_id:'经办人',verifier_id:'验证人员',planned_start_date:'开始日期',planned_end_date:'结束日期',related_requirement_ids:'关联需求',tags:'标签',...Object.fromEntries([...classificationFields,...reproductionFields,...resolutionFields].map(field=>[field.key,field.label]))}
function label(type,value){return props.metadata[type]?.find(item=>item.value===value)?.label||value||'未设置'}
function optionLabel(field,value){return props.metadata.options?.[field]?.find(item=>item.value===value)?.label||value||'未设置'}
const formatDate=value=>value?String(value).replace('T',' ').slice(0,16):'—'
const errorMessage=(error,fallback)=>error.response?.data?.message||error.message||fallback
const clone=value=>JSON.parse(JSON.stringify(value))
function plainValue(value){if(value==null)return'未设置';if(typeof value==='object')return JSON.stringify(value);const node=document.createElement('div');node.innerHTML=cleanRequirementHtml(String(value));return node.textContent.slice(0,200)||'空文本'}
function formValue(value){return{...Object.fromEntries(textFields.map(key=>[key,key==='description'?cleanRequirementHtml(value[key]):value[key]||''])),priority:value.priority||'medium',severity:value.severity||'normal',assignee_id:value.assignee_id||null,verifier_id:value.verifier_id||null,planned_start_date:value.planned_start_date||null,planned_end_date:value.planned_end_date||null,tags:[...(value.tags||[])],related_requirement_ids:[...(value.related_requirement_ids||(value.related_requirements||[]).map(item=>item.id))]}}
function prepare(value){return{...formValue(value),related_requirements:value.related_requirements||[]}}
function changes(){const current=formValue(form.value),previous=formValue(baseline.value);return Object.fromEntries(Object.entries(current).filter(([key,value])=>JSON.stringify(value)!==JSON.stringify(previous[key])))}
function currentContext(token){return !disposed&&token===generation}
function validContext(){return[props.bugId,props.projectId].every(value=>Number.isSafeInteger(Number(value))&&Number(value)>0)}
async function fetchLatest(){const response=await getBug(props.projectId,props.bugId,{silentError:true,signal:controller?.signal});if(Number(response.data?.id)!==Number(props.bugId)||Number(response.data?.project_id)!==Number(props.projectId))throw new Error('返回的缺陷与当前地址不一致');return response.data}
async function load(){const token=++generation;controller?.abort();controller=new AbortController();loading.value=true;saving.value=false;deleting.value=false;personalSaving.value=false;transitionSaving.value=false;refreshingConflict.value=false;loadError.value='';saveError.value='';conflict.value=false;reviewChanges.value=[];editing.value=false;detail.value=null;transitionVisible.value=false;activeTab.value='details';if(!validContext()){loading.value=false;loadError.value='缺陷地址无效，请从列表重新打开';return}try{const loaded=await fetchLatest();if(!currentContext(token))return;detail.value=loaded;emit('loaded',loaded)}catch(error){if(currentContext(token)){loadStatus.value=error.response?.status||0;loadError.value=errorMessage(error,'请稍后重试')}}finally{if(currentContext(token))loading.value=false}}
async function reload(){if(await beforeClose())await load()}
function startEdit(){if(!canEdit.value||busy.value||!detail.value)return;form.value=prepare(detail.value);baseline.value=clone(form.value);editing.value=true;activeTab.value='details';saveError.value='';conflict.value=false;reviewChanges.value=[]}
function normalizeBaseline(description){baseline.value={...baseline.value,description}}
function discardEdit(){editing.value=false;form.value={};baseline.value={};saveError.value='';conflict.value=false;reviewChanges.value=[]}
async function cancelEdit(){if(busy.value)return;const token=generation;if(formDirty.value){try{await confirm('本次修改尚未保存，确定放弃？','放弃修改',{confirmButtonText:'放弃修改',cancelButtonText:'继续编辑',type:'warning'})}catch{return}}if(currentContext(token))discardEdit()}
async function save(){if(saving.value||conflict.value||!canEdit.value||!editing.value)return false;const token=generation;if(!await formRef.value?.validate()||!currentContext(token))return false;const changed=changes();if(!Object.keys(changed).length){discardEdit();return true}saving.value=true;saveError.value='';try{const{data}=await updateBug(props.projectId,props.bugId,{...changed,revision:detail.value.revision},{silentError:true});if(!currentContext(token))return false;detail.value=data;discardEdit();emit('saved',data);ElMessage.success('缺陷已保存');return true}catch(error){if(currentContext(token)){saveError.value=errorMessage(error,'保存失败，修改已保留');conflict.value=[409,428].includes(error.response?.status)}return false}finally{if(currentContext(token))saving.value=false}}
async function refreshConflict(){if(refreshingConflict.value||saving.value)return;const token=generation,localChanges=changes();refreshingConflict.value=true;try{const latest=await fetchLatest();if(!currentContext(token))return;const latestForm=prepare(latest);reviewChanges.value=Object.keys(localChanges).filter(field=>JSON.stringify(latestForm[field])!==JSON.stringify(formValue(baseline.value)[field])).map(field=>({field,server:latestForm[field]}));detail.value=latest;baseline.value=clone(latestForm);form.value={...latestForm,...localChanges};conflict.value=false;saveError.value='';if(!reviewChanges.value.length)ElMessage.success('已获取最新版本，修改已保留，请核对后再次保存');emit('loaded',latest)}catch(error){if(currentContext(token))saveError.value=errorMessage(error,'获取最新版本失败')}finally{if(currentContext(token))refreshingConflict.value=false}}
async function togglePersonal(field){if(busy.value||!detail.value)return;const token=generation,value=!detail.value[field];personalSaving.value=true;saveError.value='';try{const{data}=await updateBugPersonal(props.projectId,props.bugId,{[field]:value},{silentError:true});if(!currentContext(token))return;detail.value={...detail.value,...(data?.id?data:{[field]:data?.[field]??value})};emit('saved',detail.value)}catch(error){if(currentContext(token))saveError.value=errorMessage(error,'个人标记保存失败')}finally{if(currentContext(token))personalSaving.value=false}}
async function remove(){if(!canDelete.value||busy.value||!detail.value)return;const token=generation;try{await confirm(`删除「${detail.value.title}」后无法在缺陷列表中恢复，确定删除？`,'删除缺陷',{confirmButtonText:'删除',cancelButtonText:'取消',type:'warning',closeOnClickModal:false})}catch{return}if(!currentContext(token)||!canDelete.value)return;deleting.value=true;saveError.value='';try{await deleteBug(props.projectId,props.bugId,{revision:detail.value.revision},{silentError:true});if(!currentContext(token))return;activityRef.value?.discardDraft();emit('deleted',detail.value.id)}catch(error){if(currentContext(token))saveError.value=errorMessage(error,'删除失败，请刷新后重试')}finally{if(currentContext(token))deleting.value=false}}
function beginTransition(target){if(busy.value||!canEdit.value||!detail.value.allowed_transitions?.includes(target))return;transitionTarget.value=target;transitionNote.value='';transitionRevision=detail.value.revision;transitionError.value='';transitionConflict.value=false;transitionVisible.value=true}
async function commitTransition(){if(transitionSaving.value||transitionConflict.value||!transitionVisible.value||!canEdit.value)return false;const target=transitionTarget.value,note=transitionNote.value.trim();if(['resolved','closed'].includes(target)&&!note){transitionError.value=target==='resolved'?'请填写解决说明':'请填写验证确认结果';return false}if(!detail.value.allowed_transitions?.includes(target)){transitionError.value='当前状态不允许此流转，请刷新';return false}const token=generation;transitionSaving.value=true;transitionError.value='';const payload={status:target,revision:transitionRevision};if(note)payload[target==='closed'?'verification_result':'resolution_note']=note;try{const{data}=await updateBug(props.projectId,props.bugId,payload,{silentError:true});if(!currentContext(token))return false;detail.value=data;transitionVisible.value=false;transitionNote.value='';emit('saved',data);ElMessage.success('状态已更新');return true}catch(error){if(currentContext(token)){transitionError.value=errorMessage(error,'流转失败，填写内容已保留');transitionConflict.value=[409,428].includes(error.response?.status)}return false}finally{if(currentContext(token))transitionSaving.value=false}}
async function refreshTransition(){if(refreshingConflict.value)return;const token=generation;refreshingConflict.value=true;try{const latest=await fetchLatest();if(!currentContext(token))return;detail.value=latest;transitionRevision=latest.revision;transitionConflict.value=!latest.allowed_transitions?.includes(transitionTarget.value);transitionError.value=transitionConflict.value?'当前状态已不允许该流转，请取消后重新选择。':'已获取最新状态，填写内容已保留，请核对后确认。';emit('loaded',latest)}catch(error){if(currentContext(token))transitionError.value=errorMessage(error,'刷新失败')}finally{if(currentContext(token))refreshingConflict.value=false}}
function safeAttachment(item){const url=item?.url;if(typeof url!=='string'||/[\u0000-\u0020]/.test(url))return'';return /^(https?:\/\/|\/[^/])/i.test(url)?url:''}
async function openRequirement(id){if(!await beforeClose())return;router.push({name:'RequirementDetail',params:{projectId:props.projectId,reqId:id}})}
async function beforeClose(){if(busy.value)return false;if(!isDirty.value)return true;if(leavePromise)return leavePromise;const token=generation;leavePromise=(async()=>{try{await confirm('有尚未保存的编辑或评论，离开将放弃这些内容。','有未保存的内容',{confirmButtonText:'放弃并离开',cancelButtonText:'继续编辑',type:'warning',closeOnClickModal:false});if(!currentContext(token))return false;discardEdit();activityRef.value?.discardDraft();transitionVisible.value=false;transitionNote.value='';return true}catch{return false}finally{leavePromise=null}})();return leavePromise}
watch(()=>[props.bugId,props.projectId],()=>load(),{immediate:true})
onBeforeUnmount(()=>{disposed=true;generation++;controller?.abort()})
defineExpose({beforeClose,reload,isDirty,saving:busy,detail,startEdit,save,refreshConflict,beginTransition,commitTransition})
</script>
<style scoped>
.bug-detail-content{padding:20px 28px 36px;color:var(--el-text-color-primary)}.detail-actions,.status-actions,.edit-actions{display:flex;align-items:center;gap:8px}.detail-actions{justify-content:space-between;flex-wrap:wrap;margin-bottom:18px;gap:12px}.save-error{margin-bottom:14px}.detail-tabs{margin-bottom:18px}.detail-section+ .detail-section{margin-top:28px}.detail-section h2{font-size:15px;margin:0 0 16px;font-weight:600}.detail-attributes{display:grid;grid-template-columns:1fr 1fr;gap:18px 24px;margin:0}.detail-attributes div{min-width:0}.detail-attributes dt{font-size:12px;color:var(--el-text-color-secondary);margin-bottom:6px}.detail-attributes dd{font-size:14px;margin:0;overflow-wrap:anywhere}.wide{grid-column:1/-1}.tag-list{display:flex;gap:6px;flex-wrap:wrap}.multiline{white-space:pre-wrap;overflow-wrap:anywhere;line-height:1.7;font-size:14px;margin:0}.empty-value{color:var(--el-text-color-secondary);font-size:14px}.related-list{display:flex;flex-direction:column;gap:10px}.related-list a{color:var(--app-accent-text, var(--el-color-primary));text-decoration:none;font-size:14px;display:flex;gap:12px}.related-list a:hover{text-decoration:underline}.related-list span{color:var(--el-text-color-secondary);flex-shrink:0}.resolution-field{margin-top:20px}.resolution-field h3{font-size:13px;color:var(--el-text-color-regular);font-weight:500;margin:0 0 8px}.priority-critical{color:var(--el-color-danger);font-weight:600}.priority-high{color:var(--el-color-warning);font-weight:600}.priority-medium{color:#427cce}.priority-low{color:var(--el-text-color-regular)}.detail-error{text-align:center;padding:50px 20px;color:var(--el-text-color-regular)}.transition-hint{font-size:13px;color:var(--el-text-color-regular);margin:0 0 18px}.attachment-list{padding-left:20px;font-size:14px;line-height:1.8}.attachment-list a{color:var(--app-accent-text, var(--el-color-primary))}@media(max-width:600px){.bug-detail-content{padding:16px}.detail-attributes{grid-template-columns:1fr}.edit-actions{flex-wrap:wrap}}
</style>
