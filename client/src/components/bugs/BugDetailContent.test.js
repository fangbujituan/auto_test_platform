// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createApp, defineComponent, h, nextTick, ref } from 'vue'
import BugDetailContent from './BugDetailContent.vue'
const api=vi.hoisted(()=>({getBug:vi.fn(),updateBug:vi.fn(),deleteBug:vi.fn(),updateBugPersonal:vi.fn()}))
const confirm=vi.hoisted(()=>vi.fn())
const push=vi.hoisted(()=>vi.fn())
vi.mock('../../api/bug',()=>api)
vi.mock('vue-router',()=>({useRouter:()=>({push})}))
vi.mock('../../utils/requirementConfirmation',()=>({useRequirementConfirm:()=>confirm}))
vi.mock('element-plus',()=>({ElMessage:{success:vi.fn()}}))
vi.mock('../requirements/RequirementDescription.vue',()=>({default:{props:['content'],render(){return h('div',this.content)}}}))
vi.mock('./BugActivity.vue',async()=>{const{defineComponent,h}=await import('vue');return{default:defineComponent({setup:(_p,{expose})=>{expose({isDirty:false,sending:false,discardDraft:()=>{}});return()=>h('div')}})}})
vi.mock('./BugForm.vue',async()=>{const{defineComponent,h}=await import('vue');return{default:defineComponent({props:['modelValue'],emits:['update:modelValue'],setup:(props,{expose,emit})=>{expose({validate:async()=>true});return()=>h('input',{'data-title':true,value:props.modelValue.title,onInput:event=>emit('update:modelValue',{...props.modelValue,title:event.target.value})})}})}})
let app,host
const flush=async()=>{await Promise.resolve();await nextTick();await Promise.resolve();await nextTick()}
const record=(overrides={})=>({id:7,project_id:3,title:'原始标题',description:'说明',revision:1,status:'open',priority:'medium',severity:'normal',category:'账户',permissions:{edit:true,delete:true,comment:true},allowed_transitions:['in_progress','resolved'],related_requirements:[],...overrides})
beforeEach(()=>{api.getBug.mockResolvedValue({data:record()});confirm.mockResolvedValue('confirm')})
afterEach(()=>{app?.unmount();host?.remove();vi.resetAllMocks()})
function mount(props={}){
 host=document.createElement('div');document.body.append(host);const component=ref(null),context=ref({bugId:7,projectId:3,metadata:{statuses:[{value:'open',label:'待处理'},{value:'resolved',label:'已解决'}]},...props}),loaded=vi.fn(),saved=vi.fn()
 app=createApp({render:()=>h(BugDetailContent,{ref:component,...context.value,onLoaded:loaded,onSaved:saved})})
 const container=defineComponent({setup:(_props,{slots})=>()=>h('div',[slots.default?.(),slots.dropdown?.(),slots.footer?.()])})
 for(const name of ['el-skeleton','el-tag','el-dropdown','el-dropdown-menu','el-dropdown-item','el-tabs','el-tab-pane','el-form','el-form-item'])app.component(name,container)
 app.component('el-dialog',defineComponent({props:['modelValue'],setup:(props,{slots})=>()=>props.modelValue?h('div',[slots.default?.(),slots.footer?.()]):null}))
 app.component('el-button',defineComponent({props:['disabled','loading'],setup:(props,{slots,attrs})=>()=>h('button',{...attrs,disabled:props.disabled||props.loading},slots.default?.())}))
 app.component('el-alert',defineComponent({props:['title'],setup:(props,{slots})=>()=>h('p',[props.title,slots.default?.()])}))
 app.component('el-input',defineComponent({props:['modelValue'],emits:['update:modelValue'],setup:(props,{attrs,emit})=>()=>h('textarea',{...attrs,value:props.modelValue,onInput:event=>emit('update:modelValue',event.target.value)})}))
 app.mount(host);return{component,context,loaded,saved}
}
function typeTitle(title){const input=host.querySelector('[data-title]');input.value=title;input.dispatchEvent(new Event('input',{bubbles:true}))}
describe('bug detail editing and workflow',()=>{
 it('loads read-only detail without mutating personal or business state',async()=>{const{component}=mount();await flush();expect(component.value.detail.id).toBe(7);expect(api.updateBug).not.toHaveBeenCalled();expect(api.updateBugPersonal).not.toHaveBeenCalled()})
 it('sends only changed fields with the loaded revision',async()=>{api.updateBug.mockResolvedValue({data:record({title:'修正后的标题',revision:2})});const{component,saved}=mount();await flush();component.value.startEdit();await flush();typeTitle('修正后的标题');await flush();expect(component.value.isDirty).toBe(true);expect(await component.value.save()).toBe(true);expect(api.updateBug).toHaveBeenCalledWith(3,7,{title:'修正后的标题',revision:1},{silentError:true});expect(saved).toHaveBeenCalledWith(expect.objectContaining({revision:2}));expect(component.value.isDirty).toBe(false)})
 it('retains local edits on conflict and rebases against the latest revision only after refresh',async()=>{api.updateBug.mockRejectedValueOnce({response:{status:409,data:{message:'版本冲突'}}}).mockResolvedValueOnce({data:record({title:'我的修改',category:'最新分类',revision:3})});const{component}=mount();await flush();component.value.startEdit();await flush();typeTitle('我的修改');await flush();expect(await component.value.save()).toBe(false);expect(host.querySelector('[data-title]').value).toBe('我的修改');api.getBug.mockResolvedValueOnce({data:record({title:'他人修改',category:'最新分类',revision:2})});await component.value.refreshConflict();await flush();expect(host.textContent).toContain('他人修改');expect(host.querySelector('[data-title]').value).toBe('我的修改');expect(await component.value.save()).toBe(true);expect(api.updateBug.mock.calls[1][2]).toEqual({title:'我的修改',revision:2})})
 it('requires an explicit resolution note and submits one transition with revision',async()=>{api.updateBug.mockResolvedValue({data:record({status:'resolved',revision:2})});const{component}=mount();await flush();component.value.beginTransition('resolved');await flush();expect(await component.value.commitTransition()).toBe(false);expect(api.updateBug).not.toHaveBeenCalled();const input=host.querySelector('textarea');input.value='已修复空值处理';input.dispatchEvent(new Event('input',{bubbles:true}));await flush();expect(await component.value.commitTransition()).toBe(true);expect(api.updateBug.mock.calls[0][2]).toEqual({status:'resolved',revision:1,resolution_note:'已修复空值处理'})})
 it('keeps edits when leaving is cancelled and discards only after confirmation',async()=>{const{component}=mount();await flush();component.value.startEdit();await flush();typeTitle('未保存');await flush();confirm.mockRejectedValueOnce('cancel');expect(await component.value.beforeClose()).toBe(false);expect(component.value.isDirty).toBe(true);expect(await component.value.beforeClose()).toBe(true);expect(component.value.isDirty).toBe(false);expect(api.updateBug).not.toHaveBeenCalled()})
 it('ignores a stale detail response after route context changes',async()=>{let finish;api.getBug.mockImplementationOnce(()=>new Promise(resolve=>{finish=resolve})).mockResolvedValueOnce({data:record({id:8,title:'新的缺陷'})});const{component,context,loaded}=mount();await flush();context.value={...context.value,bugId:8};await flush();finish({data:record()});await flush();expect(component.value.detail.title).toBe('新的缺陷');expect(loaded).toHaveBeenCalledTimes(1)})
 it('does not offer editing when the server rejects edit permission',async()=>{api.getBug.mockResolvedValue({data:record({permissions:{edit:false,delete:false,comment:false}})});const{component}=mount();await flush();component.value.startEdit();await flush();expect(host.querySelector('[data-title]')).toBeNull();expect(await component.value.save()).toBe(false)})
})
