// @vitest-environment jsdom
import {afterEach,describe,expect,it,vi} from 'vitest'
import {createApp,defineComponent,h,nextTick,ref} from 'vue'
import RequirementForm from './RequirementForm.vue'
const editor=vi.hoisted(()=>({getHtml:vi.fn(()=>'<p></p>'),setHtml:vi.fn(),deselect:vi.fn(),history:{undos:[],redos:[]},hidePanelOrModal:vi.fn(),focus:vi.fn(),enable:vi.fn(),disable:vi.fn(),destroy:vi.fn()}))
const scroll=vi.hoisted(()=>vi.fn())
const clearValidate=vi.hoisted(()=>vi.fn())
vi.mock('@wangeditor/editor',()=>({DomEditor:{getTextarea:()=>({})}}))
vi.mock('@wangeditor/editor-for-vue',async()=>{const{defineComponent,h,onMounted}=await import('vue');return{Toolbar:{render:()=>h('div')},Editor:defineComponent({emits:['onCreated'],setup:(_props,{emit})=>{onMounted(()=>emit('onCreated',editor));return()=>h('div',[h('div',{class:'editor-input',contenteditable:'true'},'正文'),h('div',{class:'w-e-select-list',style:{display:'none'}},'下拉选项')])}})}})
let app,host
const flush=async()=>{await Promise.resolve();await nextTick();await new Promise(resolve=>setTimeout(resolve,1))}
afterEach(()=>{app?.unmount();host?.remove();vi.clearAllMocks()})
function mount(model={}){
 host=document.createElement('div');document.body.append(host);const component=ref(null),form=ref({title:'需求',status:'draft',priority:'medium',description:'',...model}),escape=vi.fn()
 app=createApp({render:()=>h('div',{onKeydown:escape},[h(RequirementForm,{ref:component,modelValue:form.value,'onUpdate:modelValue':value=>{form.value=value}})])})
 const container=defineComponent({setup:(_p,{slots})=>()=>h('div',slots.default?.())})
 for(const name of ['el-form-item','el-input','el-select','el-option','el-date-picker'])app.component(name,container)
 app.component('el-form',defineComponent({props:['rules','model'],setup:(props,{slots,expose})=>{expose({validate:()=>new Promise((resolve,reject)=>props.rules.planned_end_date[0].validator({},props.model.planned_end_date,error=>error?reject({planned_end_date:error}):resolve(true))),scrollToField:scroll,clearValidate});return()=>h('form',slots.default?.())}}))
 app.mount(host);return{component,escape,form}
}
describe('requirement form keyboard and scheduling',()=>{
 it('closes an editor popup before allowing Escape to reach the detail guard',async()=>{
  const{escape}=mount();await flush();const popup=host.querySelector('.w-e-select-list');popup.style.display='block';popup.getClientRects=()=>[{width:100,height:100}]
  host.querySelector('.editor-input').dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true,cancelable:true}))
  expect(editor.hidePanelOrModal).toHaveBeenCalledTimes(1);expect(escape).not.toHaveBeenCalled()
 })
 it('lets Escape in the rich-text body reach the parent when no popup is open',async()=>{
  const{escape}=mount();await flush();host.querySelector('.editor-input').dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true,cancelable:true}))
  expect(editor.hidePanelOrModal).not.toHaveBeenCalled();expect(escape).toHaveBeenCalledTimes(1)
 })
 it('blocks an end date earlier than the start and locates its error',async()=>{
  const{component}=mount({planned_start_date:'2026-12-10',planned_end_date:'2026-12-01'});await flush();expect(await component.value.validate()).toBe(false);expect(scroll).toHaveBeenCalledWith('planned_end_date')
 })
 it('resets continuous creation content, validation and undo history without destroying the editor',async()=>{
  const{component,form}=mount();await flush();editor.history={undos:[{operations:['old content']}],redos:[{operations:['old redo']}]};editor.getHtml.mockReturnValueOnce('<p>上次已提交的描述</p>').mockReturnValue('<p></p>')
  form.value={...form.value,title:'',description:''};await component.value.resetEditorState()
  expect(editor.setHtml).toHaveBeenCalledWith('');expect(editor.history).toEqual({undos:[],redos:[]});expect(clearValidate).toHaveBeenCalledTimes(1);expect(form.value.description).toBe('<p></p>');expect(editor.destroy).not.toHaveBeenCalled()
 })
})
