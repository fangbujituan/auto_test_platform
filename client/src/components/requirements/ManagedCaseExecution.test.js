// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { computed, createApp, defineComponent, h, inject, nextTick, provide, reactive, ref } from 'vue'
import ManagedCaseExecution from './ManagedCaseExecution.vue'

const api=vi.hoisted(()=>({getManagedExecutionMetadata:vi.fn(),getManagedExecutionRounds:vi.fn(),createManagedExecutionRound:vi.fn(),getManagedExecutions:vi.fn(),createManagedExecution:vi.fn()}))
vi.mock('../../api/managedCaseExecution',()=>api)
const guards=vi.hoisted(()=>({onBeforeRouteLeave:vi.fn(),onBeforeRouteUpdate:vi.fn()}))
const ui=vi.hoisted(()=>({confirm:vi.fn(),warning:vi.fn()}))
vi.mock('vue-router',()=>guards)
vi.mock('element-plus',()=>({ElMessageBox:{confirm:ui.confirm},ElMessage:{warning:ui.warning}}))
let app,host,props,recorded,componentRef
const flush=async()=>{for(let i=0;i<5;i++){await Promise.resolve();await nextTick()}}
const metadata={can_record:true,environments:[{id:2,name:'测试环境'}],statuses:[{value:'passed',label:'通过'},{value:'failed',label:'失败'},{value:'error',label:'执行异常'}]}
const round={id:9,name:'共享回归',environment_id:2,environment_name:'测试环境'}
const result={id:13,project_id:3,case_id:7,case_title:'人工用例',case_no:'TC7',round_id:9,round,status:'passed',actor_name:'alice',created_at:'2026-11-28T10:00:00',environment_name:'测试环境',notes:'captured'}
beforeEach(()=>{
 api.getManagedExecutionMetadata.mockResolvedValue({data:metadata});api.getManagedExecutionRounds.mockResolvedValue({data:{items:[round],total:1}});api.getManagedExecutions.mockResolvedValue({data:{items:[],total:0}});api.createManagedExecution.mockResolvedValue({data:result});api.createManagedExecutionRound.mockResolvedValue({data:round})
})
afterEach(()=>{app?.unmount();host?.remove();vi.resetAllMocks()})
function mount(){
 props=reactive({projectId:3,caseId:7,caseTitle:'人工用例'});recorded=vi.fn();host=document.createElement('div');document.body.append(host)
 componentRef=ref(null);app=createApp({render:()=>h(ManagedCaseExecution,{...props,onRecorded:recorded,ref:componentRef})})
 const container=defineComponent({setup:(_,{slots})=>()=>h('div',slots.default?.())})
 for(const name of ['el-form-item','el-tag','el-skeleton','el-pagination'])app.component(name,container)
 app.component('el-form',defineComponent({emits:['submit'],setup:(_,{slots,emit})=>()=>h('form',{onSubmit:e=>{e.preventDefault();emit('submit',e)}},slots.default?.())}))
 app.component('el-button',defineComponent({props:['disabled','loading','nativeType'],setup:(p,{slots,attrs})=>()=>h('button',{...attrs,type:p.nativeType||'button',disabled:p.disabled||p.loading},slots.default?.())}))
 app.component('el-input',defineComponent({props:['modelValue','disabled','type'],emits:['update:modelValue'],setup:(p,{attrs,emit})=>()=>h(p.type==='textarea'?'textarea':'input',{...attrs,value:p.modelValue,disabled:p.disabled,onInput:e=>emit('update:modelValue',e.target.value)})}))
 app.component('el-select',defineComponent({props:['modelValue','disabled'],emits:['update:modelValue'],setup:(p,{slots,attrs,emit})=>()=>h('select',{...attrs,value:p.modelValue,disabled:p.disabled,onSearch:e=>(attrs.remoteMethod||attrs['remote-method'])?.(e.detail),onChange:e=>emit('update:modelValue',/^\d+$/.test(e.target.value)?Number(e.target.value):e.target.value)},[h('option',{value:''},'请选择'),slots.default?.()])}))
 app.component('el-option',defineComponent({props:['value','label'],setup:p=>()=>h('option',{value:p.value},p.label)}))
 app.component('el-alert',defineComponent({props:['title'],setup:p=>()=>h('p',p.title)}))
 app.component('el-dialog',defineComponent({props:['modelValue'],setup:(p,{slots})=>()=>p.modelValue?h('section',slots.default?.()):null}))
 app.component('el-table',defineComponent({props:['data'],setup:(p,{slots})=>{provide('rows',computed(()=>p.data||[]));return()=>h('div',slots.default?.())}}))
 app.component('el-table-column',defineComponent({setup:(_,{slots})=>{const rows=inject('rows');return()=>h('div',rows.value.map(row=>slots.default?.({row})))}}))
 app.mount(host)
}
function button(label){return [...host.querySelectorAll('button')].find(item=>item.textContent===label)}
function input(label,value){const el=host.querySelector(`[aria-label="${label}"]`);el.value=value;el.dispatchEvent(new Event(el.tagName==='SELECT'?'change':'input',{bubbles:true}))}
async function openForm(){button('记录执行').click();await flush();input('测试轮次','9');await flush()}
describe('manual managed case evidence',()=>{
 it('shares a single leave confirmation across overlapping close and route attempts',async()=>{
  mount();await flush();await openForm();input('执行说明','keep draft');await flush()
  let reject;ui.confirm.mockImplementationOnce(()=>new Promise((_resolve,fail)=>{reject=fail}))
  const close=componentRef.value.confirmLeave(),route=componentRef.value.confirmLeave()
  expect(close).toBe(route);expect(ui.confirm).toHaveBeenCalledOnce()
  reject('cancel');expect(await close).toBe(false);expect(await route).toBe(false)
  expect(host.querySelector('textarea').value).toBe('keep draft')
  ui.confirm.mockResolvedValueOnce('confirm');expect(await componentRef.value.confirmLeave()).toBe(true)
  expect(ui.confirm).toHaveBeenCalledTimes(2);expect(componentRef.value.isDirty).toBe(false)
 })
 it('shares an existing round and saves only the selected case result',async()=>{
  mount();await flush();await openForm();input('执行说明','Observed actual pass');button('保存执行记录').click();await flush()
  expect(api.createManagedExecution).toHaveBeenCalledWith(expect.objectContaining({project_id:3,case_id:7,round_id:9,status:'passed',notes:'Observed actual pass',client_request_id:expect.any(String)}),{silentError:true});expect(api.createManagedExecutionRound).not.toHaveBeenCalled();expect(recorded).toHaveBeenCalledWith(result)
 })
 it('requires a failure explanation and keeps the same idempotency key after a lost response',async()=>{
  api.createManagedExecution.mockRejectedValueOnce(new Error('Response lost'))
  mount();await flush();await openForm();input('实际执行结果','failed');await flush();expect(button('保存执行记录').disabled).toBe(true)
  input('执行说明','Actual failure evidence');await flush();button('保存执行记录').click();await flush();expect(host.textContent).toContain('Response lost');expect(host.querySelector('textarea').value).toBe('Actual failure evidence');button('保存执行记录').click();await flush();expect(api.createManagedExecution.mock.calls[0][0]).toEqual(api.createManagedExecution.mock.calls[1][0]);expect(recorded).toHaveBeenCalledTimes(1)
 })
 it('creates and selects a shared round with a fixed environment before saving',async()=>{
  mount();await flush();button('记录执行').click();await flush();button('新建轮次').click();await flush();input('轮次名称','本期第一轮');input('新轮次环境','2');await flush();button('创建并选中').click();await flush();expect(api.createManagedExecutionRound).toHaveBeenCalledWith(expect.objectContaining({name:'本期第一轮',environment_id:2,project_id:3}),{silentError:true});expect(host.textContent).toContain('共享轮次 #9');expect(api.createManagedExecution).not.toHaveBeenCalled()
 })
 it('allows readers to inspect evidence without a recording entry',async()=>{
  api.getManagedExecutionMetadata.mockResolvedValue({data:{...metadata,can_record:false}});api.getManagedExecutions.mockResolvedValue({data:{items:[result],total:1}})
  mount();await flush();expect(button('记录执行')).toBeUndefined();button('共享回归').click();await flush();expect(host.textContent).toContain('alice');expect(host.textContent).toContain('captured');expect(host.textContent).toContain('TC7')
 })
 it('ignores a pending old-case response after changing case identity',async()=>{
  let resolveOld;api.getManagedExecutionMetadata.mockImplementationOnce(()=>new Promise(resolve=>{resolveOld=resolve}))
  mount();await flush();props.caseId=8;await flush();resolveOld({data:{...metadata,can_record:false}});await flush();expect(button('记录执行')).toBeTruthy();expect(api.getManagedExecutions).toHaveBeenLastCalledWith(expect.objectContaining({case_id:8}),{silentError:true})
 })
 it('guards dirty route/object exits and refuses leaving while a result is saving',async()=>{
  mount();await flush();await openForm();input('执行说明','keep draft');await flush();ui.confirm.mockRejectedValueOnce('cancel');expect(await componentRef.value.confirmLeave()).toBe(false);expect(host.querySelector('textarea').value).toBe('keep draft');expect(guards.onBeforeRouteLeave).toHaveBeenCalledWith(componentRef.value.confirmLeave);expect(guards.onBeforeRouteUpdate).toHaveBeenCalledWith(componentRef.value.confirmLeave)
  let resolveSave;api.createManagedExecution.mockImplementationOnce(()=>new Promise(resolve=>{resolveSave=resolve}));button('保存执行记录').click();await flush();expect(componentRef.value.saving).toBe(true);expect(await componentRef.value.confirmLeave()).toBe(false);expect(ui.warning).toHaveBeenCalled();resolveSave({data:result});await flush();expect(componentRef.value.isDirty).toBe(false);expect(await componentRef.value.confirmLeave()).toBe(true)
 })
 it('keeps pagination available with a pinned round and retries the failed page',async()=>{
  mount();await flush();await openForm();api.getManagedExecutionRounds.mockResolvedValueOnce({data:{items:Array.from({length:20},(_,i)=>({...round,id:20+i,name:`Round ${20+i}`})),total:21}})
  host.querySelector('[aria-label="测试轮次"]').dispatchEvent(new CustomEvent('search',{detail:'new search'}));await flush();expect(button('加载更多轮次')).toBeTruthy();api.getManagedExecutionRounds.mockRejectedValueOnce(new Error('page failed'));button('加载更多轮次').click();await flush();expect(api.getManagedExecutionRounds).toHaveBeenLastCalledWith(expect.objectContaining({page:2}),{silentError:true});api.getManagedExecutionRounds.mockResolvedValueOnce({data:{items:[{...round,id:40}],total:21}});button('加载更多轮次').click();await flush();expect(api.getManagedExecutionRounds).toHaveBeenLastCalledWith(expect.objectContaining({page:2}),{silentError:true});expect(button('加载更多轮次')).toBeUndefined()
 })
})
