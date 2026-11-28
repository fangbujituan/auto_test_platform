// @vitest-environment jsdom
import {afterEach,describe,expect,it,vi} from 'vitest'
import {computed,createApp,defineComponent,h,inject,nextTick,provide,ref} from 'vue'
import {createMemoryHistory,createRouter,RouterView,useRoute} from 'vue-router'
import ElDialog from 'element-plus/es/components/dialog/index'
import RequirementConfiguration from './RequirementConfiguration.vue'
const api=vi.hoisted(()=>({getRequirementSettings:vi.fn(),getRequirementMetadata:vi.fn(),updateRequirementSettings:vi.fn()}))
const confirm=vi.hoisted(()=>vi.fn())
vi.mock('../../api/requirement',()=>api)
vi.mock('element-plus',()=>({ElMessage:{success:vi.fn()},ElMessageBox:{confirm}}))
let app,host
const flush=async()=>{await Promise.resolve();await nextTick();await new Promise(resolve=>setTimeout(resolve,10));await nextTick()}
afterEach(()=>{app?.unmount();host?.remove();vi.clearAllMocks()})
function deferred(){let resolve;return{promise:new Promise(done=>{resolve=done}),resolve}}
async function mount(){
 const settings={version:'settings:3:1',roles:[],fields:[{key:'business',label:'业务线',type:'text',required:false,options:[]}],workflow:{enabled:true,nodes:[{status:'draft',label:'草稿',required_fields:['custom.business']}],transitions:[{from:'draft',to:'pending',role_ids:[],required_fields:['custom.business']}]}}
 api.getRequirementSettings.mockResolvedValue({data:settings});api.getRequirementMetadata.mockResolvedValue({data:{statuses:[{value:'draft',label:'草稿'},{value:'pending',label:'待评审'}]}});confirm.mockResolvedValue('confirm')
 const visible=ref(true),saved=vi.fn(),parentEscape=vi.fn()
 const page=defineComponent({setup(){const route=useRoute();return()=>h('aside',{class:'parent-drawer',onKeydown:parentEscape},[h(RequirementConfiguration,{modelValue:visible.value,projectId:route.params.projectId,'onUpdate:modelValue':value=>{visible.value=value},onSaved:saved})])}})
 const router=createRouter({history:createMemoryHistory(),routes:[{path:'/projects/:projectId/requirements',component:page},{path:'/other',component:{render:()=>h('p','other')}}]})
 host=document.createElement('div');document.body.append(host);app=createApp({render:()=>h(RouterView)});app.use(router)
 app.component('el-dialog',ElDialog)
 const container=defineComponent({setup:(_p,{slots})=>()=>h('div',slots.default?.())})
 for(const name of ['el-skeleton','el-tabs','el-tab-pane','el-empty'])app.component(name,container)
 app.component('el-form',defineComponent({props:['disabled'],setup:(props,{slots})=>{provide('testDisabled',computed(()=>props.disabled));return()=>h('form',slots.default?.())}}))
 app.component('el-input',defineComponent({props:['modelValue','disabled'],emits:['update:modelValue'],setup:(props,{emit,attrs})=>{const disabled=inject('testDisabled',ref(false));return()=>h('input',{...attrs,value:props.modelValue,disabled:props.disabled||disabled.value,onInput:e=>emit('update:modelValue',e.target.value)})}}))
 app.component('el-select',defineComponent({props:['modelValue','disabled','multiple'],emits:['update:modelValue'],setup:(props,{slots,attrs,emit})=>{const disabled=inject('testDisabled',ref(false));return()=>h('select',{...attrs,value:props.modelValue,multiple:props.multiple,disabled:props.disabled||disabled.value,onChange:e=>emit('update:modelValue',props.multiple?[...e.target.selectedOptions].map(option=>option.value):e.target.value)},slots.default?.())}}))
 app.component('el-option',defineComponent({props:['value','label'],setup:props=>()=>h('option',{value:props.value},props.label)}))
 const check=defineComponent({props:['modelValue'],emits:['update:modelValue'],setup:(props,{slots,emit})=>{const disabled=inject('testDisabled',ref(false));return()=>h('label',[h('input',{type:'checkbox',checked:props.modelValue,disabled:disabled.value,onChange:e=>emit('update:modelValue',e.target.checked)}),slots.default?.()])}})
 app.component('el-checkbox',check);app.component('el-switch',check)
 app.component('el-button',defineComponent({props:['disabled','loading'],setup:(props,{slots,attrs})=>{const disabled=inject('testDisabled',ref(false));return()=>h('button',{...attrs,type:'button',disabled:props.disabled||props.loading||disabled.value},slots.default?.())}}))
 app.component('el-alert',defineComponent({props:['title'],setup:(props,{slots})=>()=>h('div',[props.title,slots.default?.()])}))
 await router.push('/projects/3/requirements');app.mount(host);await router.isReady();await flush();return{router,visible,saved,parentEscape,settings}
}
function button(label){return [...document.querySelectorAll('button')].find(item=>item.textContent.trim()===label)}
function input(label){return document.querySelector(`[aria-label="${label}"]`)}
function type(element,value){element.value=value;element.dispatchEvent(new Event('input',{bubbles:true}))}
describe('requirement configuration',()=>{
 it('validates node progress and preserves an explicit not-applicable milestone',async()=>{
  api.updateRequirementSettings.mockResolvedValue({data:{}})
  await mount();type(input('草稿节点进度'),'101');await flush();button('保存配置').click();await flush()
  expect(api.updateRequirementSettings).not.toHaveBeenCalled();expect(document.body.textContent).toContain('0–100')
  type(input('草稿节点进度'),'');await flush();button('保存配置').click();await flush()
  expect(api.updateRequirementSettings.mock.calls[0][0].workflow.nodes[0].progress).toBeNull()
 })
 it('preserves a conflicted draft until reloading is explicitly confirmed',async()=>{
  api.updateRequirementSettings.mockRejectedValue({response:{status:409,data:{message:'配置版本冲突'}}})
  const{visible}=await mount();type(input('字段名称'),'我的业务线');await flush();button('保存配置').click();await flush()
  expect(visible.value).toBe(true);expect(input('字段名称').value).toBe('我的业务线');expect(button('重新加载最新配置')).toBeTruthy()
  confirm.mockRejectedValueOnce('cancel');button('重新加载最新配置').click();await flush();expect(input('字段名称').value).toBe('我的业务线');expect(api.getRequirementSettings).toHaveBeenCalledTimes(1)
 })
 it('blocks leaving with a dirty draft when the user chooses to continue editing',async()=>{
  const{router}=await mount();type(input('字段名称'),'未保存名称');await flush();confirm.mockRejectedValueOnce('cancel');await router.push('/other');await flush();expect(router.currentRoute.value.path).toBe('/projects/3/requirements');expect(input('字段名称').value).toBe('未保存名称')
 })
 it('removes workflow references along with a deleted field',async()=>{
  api.updateRequirementSettings.mockResolvedValue({data:{}})
  await mount();document.querySelector('.field-row button').click();await flush();button('保存配置').click();await flush();const payload=api.updateRequirementSettings.mock.calls[0][0]
  expect(payload.fields).toEqual([]);expect(payload.workflow.nodes.every(node=>!node.required_fields.includes('custom.business'))).toBe(true);expect(payload.workflow.transitions[0].required_fields).toEqual([])
 })
 it('keeps the new key input mounted and editable even when temporarily matching an existing key',async()=>{
  await mount();button('添加字段').click();await flush();const key=[...document.querySelectorAll('[aria-label="字段标识"]')].at(-1);type(key,'business');await flush();expect([...document.querySelectorAll('[aria-label="字段标识"]')].at(-1)).toBe(key);expect(key.disabled).toBe(false)
 })
 it('locks all configuration controls while a versioned save is in flight',async()=>{
  const pending=deferred();api.updateRequirementSettings.mockReturnValue(pending.promise)
  await mount();type(input('字段名称'),'提交名称');await flush();button('保存配置').click();await flush();expect(input('字段名称').disabled).toBe(true);expect(button('添加字段').disabled).toBe(true)
  pending.resolve({data:{}});await flush();expect(api.updateRequirementSettings.mock.calls[0][0]).toMatchObject({version:'settings:3:1',fields:[{label:'提交名称'}]})
 })
 it('closes the teleported secondary dialog on Escape without bubbling to a parent drawer',async()=>{
  const{visible,parentEscape}=await mount();input('字段名称').dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',code:'Escape',bubbles:true,cancelable:true}));await flush();expect(visible.value).toBe(false);expect(parentEscape).not.toHaveBeenCalled()
 })
})
