// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { createApp, defineComponent, h, nextTick } from 'vue'
import BugAdvancedFilter from './BugAdvancedFilter.vue'
let app,host
const flush=async()=>{await Promise.resolve();await nextTick();await Promise.resolve();await nextTick()}
afterEach(()=>{app?.unmount();host?.remove()})
async function mount(modelValue){host=document.createElement('div');document.body.append(host);const update=vi.fn();app=createApp({render:()=>h(BugAdvancedFilter,{modelValue,metadata:{statuses:[{value:'open',label:'待处理'}],priorities:[{value:'high',label:'P1'}]},'onUpdate:modelValue':update})});const container=defineComponent({setup:(_p,{slots})=>()=>h('div',slots.default?.())});app.component('el-popover',defineComponent({emits:['before-enter'],setup:(_p,{slots,emit})=>()=>h('div',[h('div',{class:'trigger',onClick:()=>emit('before-enter')},slots.reference?.()),slots.default?.()])}));for(const name of ['el-select','el-option','el-input'])app.component(name,container);app.component('el-button',defineComponent({props:['disabled'],setup:(props,{slots,attrs})=>()=>h('button',{...attrs,disabled:props.disabled},slots.default?.())}));app.component('el-alert',defineComponent({props:['title'],setup:props=>()=>h('p',props.title)}));app.mount(host);host.querySelector('.trigger button').click();await flush();return update}
const apply=async()=>{[...host.querySelectorAll('button')].find(button=>button.textContent==='应用').click();await flush()}
describe('bug advanced filter validation',()=>{
 it('keeps nested rules and numeric values unchanged rather than dropping complex conditions',async()=>{const rules={logic:'or',conditions:[{field:'assignee_id',operator:'eq',value:7},{logic:'and',conditions:[{field:'priority',op:'in',value:['high']},{field:'module',operator:'empty'}]}]};const update=await mount(rules);await apply();expect(update).toHaveBeenCalledWith(rules);expect(rules.conditions[1].conditions).toHaveLength(2)})
 it.each([
  [{logic:'and'},'字段'],
  [{logic:'and',conditions:[{field:'folder_id',operator:'eq',value:1}]},'字段'],
  [{logic:'and',conditions:[{field:'assignee_id',operator:'eq',value:'not-a-person'}]},'正整数'],
  [{logic:'and',conditions:[{field:'title',operator:'eq',value:''}]},'筛选值'],
  [{logic:'and',conditions:[{field:'assignee_id',operator:'contains',value:1}]},'不支持文本包含'],
  [{logic:'and',conditions:[{field:'status',operator:'eq',value:'invented'}]},'有效的状态'],
  [{logic:'and',conditions:[{field:'planned_start_date',operator:'gte',value:'2026-02-31'}]},'有效的 YYYY-MM-DD'],
 ])('rejects invalid rules %# without submitting',async(rules,error)=>{const update=await mount(rules);await apply();expect(update).not.toHaveBeenCalled();expect(host.querySelector('[role="alert"]').textContent).toContain(error)})
 it('supports an empty operator without requiring a value',async()=>{const rules={logic:'and',conditions:[{field:'assignee_id',operator:'empty',value:''}]};const update=await mount(rules);await apply();expect(update).toHaveBeenCalledWith(rules)})
 it('clears complex rules only after the user explicitly clears and applies',async()=>{const update=await mount({logic:'and',conditions:[{field:'id',operator:'gte',value:3}]});[...host.querySelectorAll('button')].find(button=>button.textContent==='清空条件').click();await flush();expect(update).not.toHaveBeenCalled();await apply();expect(update).toHaveBeenCalledWith(null)})
})
