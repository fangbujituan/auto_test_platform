// @vitest-environment jsdom
import { createApp, defineComponent, h, nextTick, reactive } from 'vue'
import { afterEach, describe, expect, it } from 'vitest'
import RequirementAdvancedFilter from './RequirementAdvancedFilter.vue'
const apps=[]
const Button=defineComponent({props:['disabled'],setup:(props,{slots})=>()=>h('button',{disabled:props.disabled},slots.default?.())})
const Dialog=defineComponent({props:['modelValue'],setup:(props,{slots})=>()=>props.modelValue?h('section',[slots.default?.(),slots.footer?.()]):null})
async function flush(){await nextTick();await nextTick()}
async function mount(modelValue=''){
 const props=reactive({modelValue,statuses:[{value:'draft',label:'草稿'},{value:'testing',label:'测试中'}],priorities:[{value:'critical',label:'紧急'}],members:[{user_id:4,username:'Ada'}]})
 const results=[],app=createApp({render:()=>h(RequirementAdvancedFilter,{...props,'onUpdate:modelValue':value=>results.push(value)})})
 app.component('ElButton',Button);app.component('ElDialog',Dialog)
 const host=document.createElement('div');document.body.append(host);app.mount(host);apps.push({app,host})
 const button=text=>[...host.querySelectorAll('button')].find(item=>item.textContent===text)
 button('高级筛选').click();await flush();return{props,results,host,button}
}
function select(element,value){element.value=value;element.dispatchEvent(new Event('change',{bubbles:true}))}
afterEach(()=>apps.splice(0).forEach(({app,host})=>{app.unmount();host.remove()}))
describe('advanced filter editing',()=>{
 it('builds a nested OR/AND expression through real field controls',async()=>{
  const page=await mount()
  select(page.host.querySelector('[aria-label="条件组合方式"]'),'or')
  select(page.host.querySelector('[aria-label="筛选值"]'),'testing')
  page.button('添加条件组').click();await flush()
  const fields=page.host.querySelectorAll('[aria-label="筛选字段"]');select(fields[1],'owner_id');await flush()
  select(page.host.querySelectorAll('[aria-label="筛选值"]')[1],'4')
  page.button('应用').click();await flush()
  expect(JSON.parse(page.results[0])).toEqual({op:'or',conditions:[{field:'status',operator:'eq',value:'testing'},{op:'and',conditions:[{field:'owner_id',operator:'eq',value:4}]}]})
 })
 it('keeps edits local until apply, validates empty groups, and supports explicit clear',async()=>{
  const original=JSON.stringify({op:'and',conditions:[{field:'status',operator:'eq',value:'draft'}]})
  const page=await mount(original)
  page.button('移除').click();await flush();page.button('应用').click();await flush()
  expect(page.host.textContent).toContain('条件组不能为空');expect(page.results).toEqual([]);expect(page.props.modelValue).toBe(original)
  page.button('取消').click();await flush();page.button('高级筛选').click();await flush()
  expect(page.host.querySelector('[aria-label="筛选值"]').value).toBe('draft')
  page.button('清除高级筛选').click();await flush();expect(page.results).toEqual([''])
 })
 it('opens an invalid deeply nested expression as an explicit error without rendering recursive data',async()=>{
  let node={field:'status',operator:'eq',value:'draft'};for(let level=0;level<20;level++)node={op:'and',conditions:[node]}
  const page=await mount(JSON.stringify(node))
  expect(page.host.textContent).toContain('已有筛选格式无效');expect(page.host.querySelectorAll('fieldset')).toHaveLength(1)
  expect(page.results).toEqual([])
 })
})
