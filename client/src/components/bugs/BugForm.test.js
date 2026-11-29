// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { createApp, defineComponent, h, nextTick, ref } from 'vue'
import BugForm from './BugForm.vue'
const editor=vi.hoisted(()=>({getHtml:vi.fn(()=>'<p></p>'),setHtml:vi.fn(),deselect:vi.fn(),history:{undos:[],redos:[]},hidePanelOrModal:vi.fn(),focus:vi.fn(),enable:vi.fn(),disable:vi.fn(),destroy:vi.fn()}))
const scroll=vi.hoisted(()=>vi.fn())
vi.mock('@wangeditor/editor',()=>({DomEditor:{getTextarea:()=>({})}}))
vi.mock('@wangeditor/editor-for-vue',async()=>{const{defineComponent,h,onMounted}=await import('vue');return{Toolbar:{render:()=>h('div')},Editor:defineComponent({emits:['onCreated'],setup:(_props,{emit})=>{onMounted(()=>emit('onCreated',editor));return()=>h('div',[h('div',{class:'editor-input',contenteditable:'true'}),h('div',{class:'w-e-select-list',style:{display:'none'}},'选项')])}})}})
vi.mock('../../api/requirement',()=>({getRequirements:vi.fn().mockResolvedValue({data:{items:[]}})}))
let app,host
const flush=async()=>{await Promise.resolve();await nextTick();await Promise.resolve();await nextTick()}
afterEach(()=>{app?.unmount();host?.remove();vi.clearAllMocks()})
function mount(model={},props={}){
 host=document.createElement('div');document.body.append(host);const component=ref(null),form=ref({title:'缺陷',description:'',priority:'medium',...model}),escape=vi.fn()
 app=createApp({render:()=>h('div',{onKeydown:escape},[h(BugForm,{ref:component,modelValue:form.value,'onUpdate:modelValue':value=>{form.value=value},...props})])})
 const container=defineComponent({setup:(_props,{slots})=>()=>h('div',slots.default?.())})
 for(const name of ['el-form-item','el-input','el-select','el-option','el-date-picker'])app.component(name,container)
 app.component('el-form',defineComponent({props:['rules','model'],setup:(props,{slots,expose})=>{expose({validate:()=>new Promise((resolve,reject)=>{for(const field of ['title','description','planned_end_date']){let error;props.rules[field][0].validator({},props.model[field],err=>{error=err});if(error)return reject({[field]:error})}resolve(true)}),scrollToField:scroll,clearValidate:vi.fn()});return()=>h('form',slots.default?.())}}))
 app.mount(host);return{component,form,escape}
}
describe('bug form validation and editor',()=>{
 it('blocks missing reproduction context when creating and locates the description error',async()=>{const{component}=mount({}, {creating:true});await flush();expect(await component.value.validate()).toBe(false);expect(scroll).toHaveBeenCalledWith('description')})
 it('keeps legacy records editable without forcing a newly required description',async()=>{const{component}=mount({}, {creating:false});await flush();expect(await component.value.validate()).toBe(true)})
 it('rejects an end date before the start date',async()=>{const{component}=mount({planned_start_date:'2026-12-10',planned_end_date:'2026-12-01'});await flush();expect(await component.value.validate()).toBe(false);expect(scroll).toHaveBeenCalledWith('planned_end_date')})
 it('closes a rich text popup before Escape can leave the defect',async()=>{const{escape}=mount();await flush();const popup=host.querySelector('.w-e-select-list');popup.style.display='block';popup.getClientRects=()=>[{width:100,height:100}];host.querySelector('.editor-input').dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true,cancelable:true}));expect(editor.hidePanelOrModal).toHaveBeenCalledTimes(1);expect(escape).not.toHaveBeenCalled()})
 it('resets continuous-create undo history without carrying content into a new defect',async()=>{const{component,form}=mount();await flush();editor.history={undos:[{operation:'old'}],redos:[{operation:'old'}]};editor.getHtml.mockReturnValueOnce('<p>previous</p>').mockReturnValue('<p></p>');form.value={...form.value,title:'',description:''};await component.value.resetEditorState();expect(editor.setHtml).toHaveBeenCalledWith('');expect(editor.history).toEqual({undos:[],redos:[]});expect(editor.destroy).not.toHaveBeenCalled()})
})
