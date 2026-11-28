// @vitest-environment jsdom
import {afterEach,describe,expect,it,vi} from 'vitest'
import {createApp,defineComponent,h,nextTick,ref} from 'vue'
import RequirementExtensions from './RequirementExtensions.vue'
const api=vi.hoisted(()=>({getRequirementExtensions:vi.fn(),updateRequirementExtensions:vi.fn(),updateRequirementPersonal:vi.fn(),updateRequirement:vi.fn(),getRequirements:vi.fn()}))
vi.mock('../../api/requirement',()=>api)
vi.mock('vue-router',()=>({useRoute:()=>({name:'RequirementDetail',query:{}}),useRouter:()=>({push:vi.fn()})}))
vi.mock('element-plus',()=>({ElMessageBox:{confirm:vi.fn().mockResolvedValue('confirm')}}))
let app,host
const flush=async()=>{await Promise.resolve();await nextTick();await Promise.resolve();await nextTick()}
afterEach(()=>{app?.unmount();host?.remove();vi.clearAllMocks()})
function mount(){
 const initial={version:'ATP000007:1',parent_id:null,custom_values:{note:'原内容',accepted:false},followed:false,favorited:false,fields:[{key:'note',label:'备注',type:'text'},{key:'accepted',label:'确认',type:'boolean',required:true}],workflow:{enabled:true,nodes:[{status:'draft',label:'草稿'}]},history:[],children:[],available_transitions:[{to:'testing',label:'测试中',allowed:true,required_fields:[]}]}
 api.getRequirementExtensions.mockResolvedValue({data:initial});api.getRequirements.mockResolvedValue({data:{items:[]}})
 host=document.createElement('div');document.body.append(host);const component=ref(null),saved=vi.fn()
 app=createApp({render:()=>h(RequirementExtensions,{ref:component,requirementId:7,projectId:3,requirement:{id:7,status:'draft'},canEdit:true,onSaved:saved})})
 const container=defineComponent({setup:(_p,{slots})=>()=>h('div',slots.default?.())})
 for(const name of ['el-skeleton','el-form-item','el-select','el-option','el-input-number','el-date-picker'])app.component(name,container)
 app.component('el-form',defineComponent({setup:(_p,{slots,expose})=>{expose({validate:async()=>true});return()=>h('form',slots.default?.())}}))
 app.component('el-button',defineComponent({props:['disabled','loading'],setup:(props,{slots,attrs})=>()=>h('button',{...attrs,disabled:props.disabled||props.loading},slots.default?.())}))
 app.component('el-input',defineComponent({props:['modelValue'],emits:['update:modelValue'],setup:(props,{emit})=>()=>h('input',{value:props.modelValue,onInput:e=>emit('update:modelValue',e.target.value)})}))
 app.component('el-alert',defineComponent({props:['title'],setup:(props,{slots})=>()=>h('p',[props.title,slots.default?.()])}))
 app.mount(host);return{component,saved,initial}
}
function button(label){return [...host.querySelectorAll('button')].find(item=>item.textContent.trim()===label)}
describe('requirement extension editing',()=>{
 it('renders configured stage progress without fabricating missing historical times',async()=>{
  const{initial}=mount()
  initial.progress={enabled:true,percent:75,outcome:'active',history_complete:false,actual_started_at:null,actual_finished_at:null,elapsed_seconds:null}
  await flush()
  expect(host.querySelector('progress').value).toBe(75)
  expect(host.textContent).toContain('节点进度 75%')
  expect(host.textContent).toContain('未推算流程开始时间和总历时')
  expect(host.textContent).toContain('不代表实际工作量或测试通过率')
 })
 it('keeps unsaved custom values on version conflicts and preserves a false boolean value',async()=>{
  api.updateRequirementExtensions.mockRejectedValue({response:{status:409,data:{message:'版本冲突'}}})
  const{component,saved}=mount();await flush();button('编辑').click();await flush();const input=host.querySelector('input');input.value='我的修改';input.dispatchEvent(new Event('input',{bubbles:true}));await flush()
  expect(await component.value.submit()).toBe(false)
  expect(api.updateRequirementExtensions.mock.calls[0][1]).toEqual({version:'ATP000007:1',parent_id:null,custom_values:{note:'我的修改',accepted:false}})
  expect(host.querySelector('input').value).toBe('我的修改');expect(component.value.isDirty).toBe(true);expect(saved).not.toHaveBeenCalled()
 })
 it('does not claim a personal mark was saved before the API succeeds',async()=>{
  api.updateRequirementPersonal.mockRejectedValueOnce(new Error('网络错误')).mockResolvedValueOnce({data:{favorited:true,followed:false}})
  mount();await flush();button('收藏').click();await flush();expect(button('已收藏')).toBeUndefined();expect(button('收藏')).toBeTruthy()
  button('收藏').click();await flush();expect(button('已收藏')).toBeTruthy()
 })
 it('submits workflow transitions with the current server version and does not invent history',async()=>{
  api.updateRequirement.mockResolvedValue({data:{id:7,project_id:3,status:'testing',version:'ATP000007:2'}})
  const{saved}=mount();await flush();expect(host.textContent).toContain('尚未记录实际流转时间')
  button('流转到 测试中').click();await flush()
  expect(api.updateRequirement).toHaveBeenCalledWith(7,{status:'testing',version:'ATP000007:1',project_id:3},{silentError:true});expect(saved).toHaveBeenCalledWith(expect.objectContaining({version:'ATP000007:2'}))
 })
})
