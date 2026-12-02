<template>
  <el-form ref="formRef" class="bug-form" :model="modelValue" :rules="rules" label-position="top" :disabled="disabled" @submit.prevent @keydown.esc.capture="handleEditorEscape">
    <el-form-item label="缺陷名称" prop="title"><el-input ref="titleRef" :model-value="modelValue.title" placeholder="模块、功能与异常现象" maxlength="200" show-word-limit @update:model-value="set('title', $event)" /></el-form-item>
    <section aria-label="缺陷信息">
      <h3>缺陷信息</h3>
      <div class="attribute-grid">
        <el-form-item label="优先级" prop="priority"><el-select :model-value="modelValue.priority" @update:model-value="set('priority', $event)"><el-option v-for="item in metadata.priorities || []" :key="item.value" :label="item.label" :value="item.value" /></el-select></el-form-item>
        <el-form-item label="严重程度"><el-select :model-value="modelValue.severity" @update:model-value="set('severity', $event)"><el-option v-for="item in metadata.severities || []" :key="item.value" :label="item.label" :value="item.value" /></el-select></el-form-item>
        <el-form-item label="业务分类"><el-input :model-value="modelValue.category" placeholder="例如：账户、支付、订单" maxlength="50" @update:model-value="set('category', $event)" /></el-form-item>
        <el-form-item label="所属模块"><el-input :model-value="modelValue.module" placeholder="输入功能模块" maxlength="100" @update:model-value="set('module', $event)" /></el-form-item>
        <el-form-item v-for="field in classificationFields" :key="field.key" :label="field.label"><el-select :model-value="modelValue[field.key]" clearable :filterable="field.key === 'environment'" :allow-create="field.key === 'environment'" placeholder="未设置" @update:model-value="set(field.key, $event || '')"><el-option v-for="item in options(field.key)" :key="item.value" :label="item.label" :value="item.value" /></el-select></el-form-item>
        <el-form-item label="发现版本"><el-input :model-value="modelValue.version" placeholder="版本号或构建号" maxlength="50" @update:model-value="set('version', $event)" /></el-form-item>
      </div>
      <el-form-item label="标签"><el-select :model-value="modelValue.tags || []" multiple filterable allow-create default-first-option placeholder="输入标签后按 Enter" @update:model-value="set('tags', $event)"><el-option v-for="tag in modelValue.tags || []" :key="tag" :label="tag" :value="tag" /></el-select></el-form-item>
    </section>
    <section aria-label="问题描述">
      <h3>问题描述</h3>
      <el-form-item label="描述" prop="description">
        <div class="description-editor">
          <Toolbar :editor="editorRef" :default-config="toolbarConfig" mode="simple" class="description-toolbar" />
          <Editor :model-value="modelValue.description || ''" :default-config="editorConfig" mode="simple" class="description-content" @update:model-value="set('description', $event)" @on-created="editorCreated" @custom-paste="handlePaste" />
        </div>
      </el-form-item>
      <el-form-item label="复现步骤"><el-input :model-value="modelValue.steps_to_reproduce" type="textarea" :autosize="{ minRows: 3, maxRows: 12 }" placeholder="前置条件、操作步骤、出现频率" @update:model-value="set('steps_to_reproduce', $event)" /></el-form-item>
      <div class="attribute-grid">
        <el-form-item label="实际结果"><el-input :model-value="modelValue.actual_result" type="textarea" :autosize="{ minRows: 3, maxRows: 8 }" placeholder="实际出现的异常" @update:model-value="set('actual_result', $event)" /></el-form-item>
        <el-form-item label="预期结果"><el-input :model-value="modelValue.expected_result" type="textarea" :autosize="{ minRows: 3, maxRows: 8 }" placeholder="正确的业务表现" @update:model-value="set('expected_result', $event)" /></el-form-item>
      </div>
    </section>
    <section aria-label="关联与排期">
      <h3>关联与排期</h3>
      <el-form-item label="关联需求">
        <el-select :model-value="modelValue.related_requirement_ids || []" multiple filterable remote :remote-method="searchRequirements" :loading="requirementsLoading" placeholder="搜索需求名称或编号" @visible-change="visible => visible && searchRequirements('')" @update:model-value="set('related_requirement_ids', $event)"><el-option v-for="item in requirementOptions" :key="item.id" :value="item.id" :label="`${item.req_number || '#' + item.id} · ${item.title}`" /></el-select>
        <p v-if="requirementsError" class="field-error" role="alert">{{ requirementsError }}</p>
      </el-form-item>
      <div class="attribute-grid">
        <el-form-item label="经办人"><el-select :model-value="modelValue.assignee_id" filterable clearable placeholder="未分配" @update:model-value="set('assignee_id', $event || null)"><el-option v-for="member in metadata.members || []" :key="member.id ?? member.user_id" :value="member.id ?? member.user_id" :label="member.username || member.name" /></el-select></el-form-item>
        <el-form-item label="验证人员"><el-select :model-value="modelValue.verifier_id" filterable clearable placeholder="未指定" @update:model-value="set('verifier_id', $event || null)"><el-option v-for="member in metadata.members || []" :key="member.id ?? member.user_id" :value="member.id ?? member.user_id" :label="member.username || member.name" /></el-select></el-form-item>
        <el-form-item label="计划开始日期"><el-date-picker :model-value="modelValue.planned_start_date" type="date" value-format="YYYY-MM-DD" placeholder="未排期" @update:model-value="set('planned_start_date', $event || null)" /></el-form-item>
        <el-form-item label="计划结束日期" prop="planned_end_date"><el-date-picker :model-value="modelValue.planned_end_date" type="date" value-format="YYYY-MM-DD" placeholder="未排期" @update:model-value="set('planned_end_date', $event || null)" /></el-form-item>
      </div>
    </section>
    <section v-if="!creating" aria-label="处理与验证">
      <h3>处理与验证</h3>
      <el-form-item label="产生归因"><el-input :model-value="modelValue.root_cause" type="textarea" :autosize="{minRows:2,maxRows:6}" @update:model-value="set('root_cause', $event)" /></el-form-item>
      <el-form-item label="解决说明"><el-input :model-value="modelValue.resolution_note" type="textarea" :autosize="{minRows:2,maxRows:6}" @update:model-value="set('resolution_note', $event)" /></el-form-item>
      <div class="attribute-grid">
        <el-form-item label="研发确认结果"><el-input :model-value="modelValue.developer_result" type="textarea" :autosize="{minRows:2,maxRows:6}" @update:model-value="set('developer_result', $event)" /></el-form-item>
        <el-form-item label="验证确认结果"><el-input :model-value="modelValue.verification_result" type="textarea" :autosize="{minRows:2,maxRows:6}" @update:model-value="set('verification_result', $event)" /></el-form-item>
      </div>
    </section>
  </el-form>
</template>
<script setup>
import { computed, nextTick, onBeforeUnmount, ref, shallowRef, watch } from 'vue'
import { Editor, Toolbar } from '@wangeditor/editor-for-vue'
import '@wangeditor/editor/dist/css/style.css'
import { getRequirements } from '../../api/requirement'
import { cleanRequirementHtml, hasRequirementContent } from '../requirements/requirementRichText'
import { destroyRequirementEditor } from '../requirements/requirementEditorLifecycle'
const props = defineProps({ modelValue: {type:Object,required:true}, metadata: {type:Object,default:()=>({})}, projectId: [Number,String], disabled:Boolean, creating:Boolean })
const emit = defineEmits(['update:modelValue','description-ready'])
const formRef=ref(null), titleRef=ref(null), editorRef=shallowRef(null), requirementResults=ref([]), requirementsLoading=ref(false), requirementsError=ref('')
let requirementSequence=0, disposed=false
const classificationFields=[{key:'terminal_type',label:'终端分类'},{key:'issue_type',label:'问题类型'},{key:'discovery_stage',label:'发现阶段'},{key:'discovery_method',label:'发现方式'},{key:'environment',label:'发生环境'}]
const requirementOptions=computed(()=>[...new Map([...(props.modelValue.related_requirements||[]),...requirementResults.value].map(item=>[item.id,item])).values()])
const toolbarConfig={toolbarKeys:['headerSelect','bold','italic','underline','|','bulletedList','numberedList','blockquote','insertLink','insertTable','codeBlock','undo','redo']}
const editorConfig={placeholder:'是否必现、前置条件、问题背景与影响范围…',readOnly:props.disabled}
const rules={
 title:[{validator:(_rule,value,callback)=>{const title=String(value||'').trim();if(!title)return callback(new Error('请输入缺陷名称'));if(Array.from(title).length>200)return callback(new Error('缺陷名称不能超过 200 字'));callback()},trigger:['blur','change']}],
 priority:[{required:true,message:'请选择优先级',trigger:'change'}],
 description:[{validator:(_rule,value,callback)=>{if(props.creating&&!hasRequirementContent(value))callback(new Error('请填写问题描述'));else callback()},trigger:'blur'}],
 planned_end_date:[{validator:(_rule,value,callback)=>{if(value&&props.modelValue.planned_start_date&&value<props.modelValue.planned_start_date)callback(new Error('计划结束日期不能早于开始日期'));else callback()},trigger:'change'}],
}
function set(key,value){emit('update:modelValue',{...props.modelValue,[key]:value})}
function options(key){const list=props.metadata.options?.[key]||[];const current=props.modelValue[key];return current&&!list.some(item=>item.value===current)?[{value:current,label:current},...list]:list}
async function searchRequirements(keyword){const projectId=Number(props.projectId||props.metadata.project_id);if(!Number.isSafeInteger(projectId)||projectId<1)return;const sequence=++requirementSequence;requirementsLoading.value=true;requirementsError.value='';try{const {data}=await getRequirements({project_id:projectId,keyword,page:1,per_page:30},{silentError:true});if(!disposed&&sequence===requirementSequence)requirementResults.value=data.items||[]}catch(error){if(!disposed&&sequence===requirementSequence)requirementsError.value=error.response?.data?.message||'需求列表加载失败，请重新搜索'}finally{if(!disposed&&sequence===requirementSequence)requirementsLoading.value=false}}
function editorCreated(editor){editorRef.value=editor;const html=editor.getHtml();set('description',html);emit('description-ready',html);if(props.disabled)editor.disable()}
function handlePaste(editor,event,callback){const html=event.clipboardData?.getData('text/html');if(!html){callback(true);return}event.preventDefault();editor.dangerouslyInsertHtml(cleanRequirementHtml(html));callback(false)}
function handleEditorEscape(event){const popup=[...(formRef.value?.$el?.querySelectorAll('.w-e-drop-panel, .w-e-select-list, .w-e-modal')||[])].find(element=>{const style=window.getComputedStyle(element);return style.display!=='none'&&style.visibility!=='hidden'&&element.getClientRects().length>0});if(popup){event.preventDefault();event.stopPropagation();editorRef.value?.hidePanelOrModal();editorRef.value?.focus()}}
async function validate(){set('title',String(props.modelValue.title||'').trim());await nextTick();try{await formRef.value.validate();return true}catch(fields){const first=Object.keys(fields||{})[0];if(first)formRef.value?.scrollToField(first);if(first==='title')titleRef.value?.focus();return false}}
async function resetEditorState(){await nextTick();const editor=editorRef.value;if(!editor||editor.isDestroyed)return;const html=props.modelValue.description||'';if(editor.getHtml()!==html)editor.setHtml(html);editor.hidePanelOrModal();editor.deselect();if(editor.history){editor.history.undos=[];editor.history.redos=[]}formRef.value?.clearValidate();set('description',editor.getHtml());emit('description-ready',editor.getHtml())}
watch(()=>props.disabled,value=>{if(editorRef.value)value?editorRef.value.disable():editorRef.value.enable()})
watch(()=>props.projectId,()=>{requirementSequence++;requirementResults.value=[];requirementsLoading.value=false;requirementsError.value=''})
onBeforeUnmount(()=>{disposed=true;requirementSequence++;const editor=editorRef.value;editorRef.value=null;destroyRequirementEditor(editor)})
defineExpose({validate,resetEditorState,getCleanDescription:()=>cleanRequirementHtml(props.modelValue.description)})
</script>
<style scoped>
.bug-form section+section{margin-top:26px}.bug-form h3{margin:0 0 16px;color:var(--el-text-color-primary);font-size:15px}.attribute-grid{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:0 20px}.bug-form :deep(.el-form-item__label){font-size:13px;color:var(--el-text-color-regular)}.bug-form :deep(.el-select),.bug-form :deep(.el-date-editor){width:100%}.description-editor{
  --w-e-textarea-bg-color: var(--el-bg-color);
  --w-e-textarea-color: var(--el-text-color-primary);
  --w-e-textarea-border-color: var(--el-border-color);
  --w-e-textarea-slight-border-color: var(--el-border-color-light);
  --w-e-textarea-slight-color: var(--el-text-color-placeholder);
  --w-e-textarea-slight-bg-color: var(--el-fill-color-light);
  --w-e-textarea-selected-border-color: var(--el-color-primary);
  --w-e-textarea-handler-bg-color: var(--el-color-primary);
  --w-e-toolbar-color: var(--el-text-color-regular);
  --w-e-toolbar-bg-color: var(--el-bg-color);
  --w-e-toolbar-active-color: var(--app-accent-text, var(--el-color-primary));
  --w-e-toolbar-active-bg-color: var(--el-fill-color);
  --w-e-toolbar-disabled-color: var(--el-text-color-placeholder);
  --w-e-toolbar-border-color: var(--el-border-color);
  --w-e-modal-button-bg-color: var(--el-fill-color-light);
  --w-e-modal-button-border-color: var(--el-border-color);
width:100%;border:1px solid var(--el-border-color);border-radius:8px;overflow:hidden;line-height:1.6}.description-toolbar{border-bottom:1px solid var(--el-border-color-lighter)}.description-content{height:320px;overflow-y:hidden}.description-editor:focus-within{border-color:var(--el-color-primary)}.field-error{margin:6px 0 0;color:var(--el-color-danger);font-size:12px}@media(max-width:600px){.attribute-grid{grid-template-columns:1fr}}
</style>
