// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { createApp, defineComponent, h, nextTick, ref } from 'vue'
import BugActivity from './BugActivity.vue'
const api=vi.hoisted(()=>({getBugComments:vi.fn(),createBugComment:vi.fn(),getBugActivities:vi.fn()}))
vi.mock('../../api/bug',()=>api)
vi.mock('../requirements/RequirementDescription.vue',()=>({default:{render:()=>null}}))
let app,host
const flush=async()=>{await Promise.resolve();await nextTick();await Promise.resolve();await nextTick()}
afterEach(()=>{app?.unmount();host?.remove();vi.clearAllMocks()})
function mount(props={}){
 api.getBugComments.mockResolvedValue({data:{items:[],total:0}});api.getBugActivities.mockResolvedValue({data:{items:[],total:0}})
 host=document.createElement('div');document.body.append(host);const component=ref(null),context=ref({bugId:7,projectId:3,canComment:true,...props})
 app=createApp({render:()=>h(BugActivity,{ref:component,...context.value})})
 const container=defineComponent({setup:(_props,{slots})=>()=>h('div',slots.default?.())})
 for(const name of ['el-skeleton','el-collapse','el-select','el-option'])app.component(name,container)
 app.component('el-collapse-item',defineComponent({props:['title'],setup:(props,{slots})=>()=>h('section',[h('header',slots.title?.() || props.title),slots.default?.()])}))
 app.component('el-input',defineComponent({props:['modelValue','disabled'],emits:['update:modelValue'],setup:(props,{emit,attrs})=>()=>h('textarea',{...attrs,value:props.modelValue,disabled:props.disabled,onInput:event=>emit('update:modelValue',event.target.value)})}))
 app.component('el-button',defineComponent({props:['disabled','loading'],setup:(props,{slots,attrs})=>()=>h('button',{...attrs,disabled:props.disabled||props.loading},slots.default?.())}))
 app.component('el-alert',defineComponent({props:['title'],setup:(props,{slots})=>()=>h('p',[props.title,slots.default?.()])}))
 app.component('el-empty',defineComponent({props:['description'],setup:props=>()=>h('p',props.description)}))
 app.mount(host);return{component,context}
}
function typeComment(value){const input=host.querySelector('[aria-label="评论内容"]');input.value=value;input.dispatchEvent(new Event('input',{bubbles:true}));return input}
describe('bug collaboration',()=>{
 it('retains a failed comment and retries with the same idempotency key',async()=>{
  api.createBugComment.mockRejectedValueOnce(new Error('网络中断')).mockResolvedValueOnce({data:{id:1}})
  const{component}=mount();await flush();typeComment('  请确认复现范围  ');await flush();expect(component.value.isDirty).toBe(true)
  expect(await component.value.submit()).toBe(false);expect(host.querySelector('textarea').value).toBe('  请确认复现范围  ')
  const first=api.createBugComment.mock.calls[0];expect(first.slice(0,2)).toEqual([3,7]);expect(first[2].content).toBe('请确认复现范围')
  expect(await component.value.submit()).toBe(true);expect(api.createBugComment.mock.calls[1][2].client_request_id).toBe(first[2].client_request_id);expect(component.value.isDirty).toBe(false)
 })
 it('uses Ctrl+Enter while Enter and IME confirmation do not send',async()=>{
  api.createBugComment.mockResolvedValue({data:{id:1}});mount();await flush();const input=typeComment('评论');await flush()
  input.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',bubbles:true,cancelable:true}));input.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',ctrlKey:true,isComposing:true,bubbles:true,cancelable:true}));await flush();expect(api.createBugComment).not.toHaveBeenCalled()
  input.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',ctrlKey:true,bubbles:true,cancelable:true}));await flush();expect(api.createBugComment).toHaveBeenCalledTimes(1)
 })
 it('does not submit without comment permission',async()=>{
  const{component}=mount({canComment:false});await flush();expect(host.querySelector('textarea')).toBeNull();expect(await component.value.submit()).toBe(false);expect(api.createBugComment).not.toHaveBeenCalled()
 })
 it('does not replace another defect comments when an old request returns',async()=>{
  let finish;const{context}=mount();await flush();api.getBugComments.mockImplementationOnce(()=>new Promise(resolve=>{finish=resolve}));context.value={...context.value,bugId:8};await flush();context.value={...context.value,bugId:9};await flush();finish({data:{items:[{id:1,content:'old defect comment'}],total:1}});await flush();expect(host.textContent).not.toContain('old defect comment')
 })
 it('renders service-shaped status activities with Chinese system fields and visible before/after summaries',async()=>{
  api.getBugActivities.mockResolvedValueOnce({data:{items:[{id:12,action:'status',actor_id:9,actor_name:'成员 9',created_at:'2026-11-29T12:01:02',changes:[
   {field:'status',before:'open',after:'resolved'},
   {field:'resolution',before:null,after:'fixed'},
   {field:'status_changed_at',before:'2026-11-29T12:00:01',after:'2026-11-29T12:01:02'},
   {field:'resolved_at',before:null,after:'2026-11-29T12:01:02'},
   {field:'resolved_by',before:null,after:9},
   {field:'closed_at',before:null,after:'2026-11-29T12:02:03'},
  ]}],total:1,page:1,per_page:20}})
  mount({mode:'activities',metadata:{statuses:[{value:'open',label:'待处理'},{value:'resolved',label:'已解决'}],members:[{id:9,username:'成员 9'}]}});await flush()
  expect(host.querySelector('.activity-action').textContent).toBe('状态流转')
  expect([...host.querySelectorAll('.change-field')].map(item=>item.textContent)).toEqual(['状态','解决方案','状态更新时间','解决时间','解决人','关闭时间'])
  expect([...host.querySelectorAll('.change-preview')].map(item=>item.textContent)).toEqual(['待处理 → 已解决','未设置 → 已修复','2026-11-29 12:00:01 → 2026-11-29 12:01:02','未设置 → 2026-11-29 12:01:02','未设置 → 成员 9','未设置 → 2026-11-29 12:02:03'])
  expect([...host.querySelectorAll('.change-values p')].map(item=>item.textContent)).toEqual(['待处理','已解决','未设置','已修复','2026-11-29 12:00:01','2026-11-29 12:01:02','未设置','2026-11-29 12:01:02','未设置','成员 9','未设置','2026-11-29 12:02:03'])
 })
 it('distinguishes null, zero, false, empty strings and arrays without replacing falsy values',async()=>{
  api.getBugActivities.mockResolvedValueOnce({data:{items:[{id:13,action:'update',changes:[
   {field:'expected_result',before:null,after:0},
   {field:'actual_result',before:false,after:''},
   {field:'description',before:0,after:false},
   {field:'tags',before:[],after:['回归']},
  ]}],total:1}})
  mount({mode:'activities'});await flush()
  expect([...host.querySelectorAll('.change-values p')].map(item=>item.textContent)).toEqual(['未设置','0','false','空文本','0','false','空列表','["回归"]'])
  expect([...host.querySelectorAll('.change-preview')].map(item=>item.textContent)).toEqual(['未设置 → 0','false → 空文本','0 → false','空列表 → ["回归"]'])
 })

})
