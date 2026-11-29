// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createApp, defineComponent, h, nextTick, ref } from 'vue'
import BugViews from './BugViews.vue'
const api=vi.hoisted(()=>({getBugViews:vi.fn(),createBugView:vi.fn(),updateBugView:vi.fn(),deleteBugView:vi.fn()}))
const confirm=vi.hoisted(()=>vi.fn())
vi.mock('../../api/bug',()=>api)
vi.mock('vue-router',()=>({useRoute:()=>({path:'/projects/3/bugs',query:{projectName:'test'}}),useRouter:()=>({resolve:()=>({href:'/projects/3/bugs?view_id=1'})})}))
vi.mock('element-plus',()=>({ElMessage:{success:vi.fn()}}))
vi.mock('../../utils/requirementConfirmation',()=>({useRequirementConfirm:()=>confirm}))
let app,host,sendCommand
const flush=async()=>{await Promise.resolve();await nextTick();await Promise.resolve();await nextTick()}
const deferred=()=>{let resolve,reject;const promise=new Promise((yes,no)=>{resolve=yes;reject=no});return{promise,resolve,reject}}
const view=(overrides={})=>({id:1,owner_id:2,name:'待验证',visibility:'personal',revision:4,config:{scope:'all',status:'resolved',layout:'board'},can_edit:true,...overrides})
beforeEach(()=>{api.getBugViews.mockResolvedValue({data:[view()]});confirm.mockResolvedValue('confirm')})
afterEach(()=>{app?.unmount();host?.remove();vi.resetAllMocks()})
function mount(props={}){
 host=document.createElement('div');document.body.append(host);const context=ref({projectId:3,userId:2,selectedId:1,available:true,canShare:true,config:{scope:'created',priority:'high',sort_by:'priority',sort_order:'desc',group_by:'status',layout:'board',density:'standard',columns:['status','priority'],advanced_filter:{logic:'and',conditions:[{field:'title',operator:'contains',value:'登录'}]}},...props}),apply=vi.fn(),clear=vi.fn()
 app=createApp({render:()=>h(BugViews,{...context.value,onApply:apply,onClear:clear})})
 const container=defineComponent({setup:(_p,{slots})=>()=>h('div',slots.default?.())})
 for(const name of ['el-icon','el-form','el-form-item','el-dropdown-menu','el-dropdown-item'])app.component(name,container)
 app.component('el-dropdown',defineComponent({emits:['command'],setup:(_p,{slots,emit})=>{sendCommand=value=>emit('command',value);return()=>h('div',[slots.default?.(),slots.dropdown?.()])}}))
 app.component('el-select',defineComponent({props:['modelValue','disabled'],emits:['change'],setup:(props,{emit,slots,attrs})=>()=>h('select',{...attrs,value:props.modelValue,disabled:props.disabled,onChange:event=>emit('change',Number(event.target.value)||'')},slots.default?.())}))
 app.component('el-option',defineComponent({props:['value','label'],setup:props=>()=>h('option',{value:props.value},props.label)}))
 app.component('el-radio-group',defineComponent({props:['modelValue','disabled'],emits:['update:modelValue'],setup:(props,{emit,slots})=>()=>h('select',{'data-visibility':true,value:props.modelValue,disabled:props.disabled,onChange:event=>emit('update:modelValue',event.target.value)},slots.default?.())}))
 app.component('el-radio',defineComponent({props:['value'],setup:(props,{slots})=>()=>h('option',{value:props.value},slots.default?.())}))
 app.component('el-input',defineComponent({props:['modelValue','disabled'],emits:['update:modelValue'],setup:(props,{emit,attrs})=>()=>h('input',{...attrs,value:props.modelValue,disabled:props.disabled,onInput:event=>emit('update:modelValue',event.target.value)})}))
 app.component('el-button',defineComponent({props:['disabled','loading'],setup:(props,{slots,attrs})=>()=>h('button',{...attrs,disabled:props.disabled||props.loading},slots.default?.())}))
 app.component('el-dialog',defineComponent({props:['modelValue'],setup:(props,{slots})=>()=>props.modelValue?h('aside',[slots.default?.(),slots.footer?.()]):null}))
 app.component('el-alert',defineComponent({props:['title'],setup:props=>()=>h('p',{role:'alert'},props.title)}))
 app.mount(host);return{context,apply,clear}
}
const button=text=>[...host.querySelectorAll('button')].find(item=>item.textContent.trim()===text)
async function prepareSave(){button('另存为视图').click();await flush();const input=host.querySelector('input');input.value='个人优先级看板';input.dispatchEvent(new Event('input',{bubbles:true}));await flush()}
describe('bug saved views',()=>{
 it('persists a complete independent configuration with personal visibility by default',async()=>{
  const{context,apply}=mount();await flush();const original=JSON.parse(JSON.stringify(context.value.config));api.createBugView.mockResolvedValue({data:view({id:2,config:original})});await prepareSave();button('保存视图').click();await flush()
  expect(api.createBugView).toHaveBeenCalledWith(3,{name:'个人优先级看板',visibility:'personal',config:original},{silentError:true});expect(apply).toHaveBeenCalledWith(expect.objectContaining({id:2,config:original}));expect(context.value.config).toEqual(original)
 })
 it('does not apply a created view after the project changes during list refresh',async()=>{
  const{context,apply}=mount();await flush();api.createBugView.mockResolvedValue({data:view({id:2})});const pending=deferred();api.getBugViews.mockImplementationOnce(()=>pending.promise).mockResolvedValueOnce({data:[]});await prepareSave();button('保存视图').click();await vi.waitFor(()=>expect(api.getBugViews).toHaveBeenCalledTimes(2));context.value={...context.value,projectId:4,selectedId:undefined};await flush();pending.resolve({data:[view({id:2})]});await flush();expect(apply).not.toHaveBeenCalled();expect(host.textContent).not.toContain('待验证');expect(host.querySelector('aside')).toBeNull()
 })
 it('blocks update/delete for a read-only shared view despite owning a stale option',async()=>{
  api.getBugViews.mockResolvedValue({data:[view({visibility:'project',can_edit:false,permissions:{edit:false}})]});mount();await flush();sendCommand('update');sendCommand('delete');await flush();expect(confirm).not.toHaveBeenCalled();expect(api.updateBugView).not.toHaveBeenCalled();expect(api.deleteBugView).not.toHaveBeenCalled()
 })
 it('stops a confirmed update when the project changed while confirmation was pending',async()=>{
  const{context}=mount();await flush();const pending=deferred();confirm.mockReturnValueOnce(pending.promise);sendCommand('update');await flush();context.value={...context.value,projectId:4};await flush();pending.resolve('confirm');await flush();expect(api.updateBugView).not.toHaveBeenCalled()
 })
 it('does not silently publish when project-share permission is revoked in the dialog',async()=>{
  const{context}=mount();await flush();await prepareSave();const input=host.querySelector('[data-visibility]');input.value='project';input.dispatchEvent(new Event('change',{bubbles:true}));await flush();context.value={...context.value,canShare:false};await flush();button('保存视图').click();await flush();expect(api.createBugView).not.toHaveBeenCalled();expect(host.textContent).toContain('不能创建项目共享视图')
 })
 it('uses the selected view revision when deleting and leaves defects untouched',async()=>{
  const{clear}=mount();await flush();api.deleteBugView.mockResolvedValue({code:0});sendCommand('delete');await flush();expect(api.deleteBugView).toHaveBeenCalledWith(3,1,4,{silentError:true});expect(clear).toHaveBeenCalledTimes(1)
 })
})
