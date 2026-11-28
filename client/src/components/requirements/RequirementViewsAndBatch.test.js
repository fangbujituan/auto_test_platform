// @vitest-environment jsdom
import { createApp, defineComponent, h, nextTick, reactive } from 'vue'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { defaultRequirementPreferences, defaultRequirementState, requirementViewConfig } from '../../utils/requirementWorkbench'
const api = vi.hoisted(() => Object.fromEntries(['getRequirementViews','createRequirementView','updateRequirementView','deleteRequirementView','batchUpdateRequirements','getRequirement'].map(name => [name,vi.fn()])))
vi.mock('../../api/requirement', () => api)
vi.mock('element-plus', () => ({ElMessage:{success:vi.fn()},ElMessageBox:{confirm:vi.fn(async () => true)}}))
import RequirementViews from './RequirementViews.vue'
import RequirementBatchActions from './RequirementBatchActions.vue'
const apps = []
const Slot = defineComponent({setup:(_,{slots}) => () => h('div',slots.default?.())})
const Button = defineComponent({props:['disabled','loading'],setup:(props,{slots}) => () => h('button',{disabled:props.disabled || props.loading},slots.default?.())})
const Input = defineComponent({props:['modelValue'],emits:['update:modelValue'],setup:(props,{emit}) => () => h('input',{value:props.modelValue,onInput:event => emit('update:modelValue',event.target.value)})})
const Dialog = defineComponent({props:['modelValue'],setup:(props,{slots}) => () => props.modelValue ? h('section',{'data-dialog':true},[slots.default?.(),slots.footer?.()]) : null})
const Alert = defineComponent({props:['title'],setup:props => () => h('p',{role:'alert'},props.title)})
async function flush() { for (let count=0;count<8;count++) { await Promise.resolve(); await nextTick() } }
async function mount(component,values) {
  const props = reactive(values), events = []
  const app = createApp({render:() => h(component,{...props,onApply:(...args) => events.push(['apply',...args]),onCompleted:value => events.push(['completed',value]),onClear:() => events.push(['clear'])})})
  app.config.warnHandler = () => {}
  app.component('ElButton',Button); app.component('ElInput',Input); app.component('ElDialog',Dialog)
  app.component('ElAlert',Alert)
  for (const name of ['ElForm','ElFormItem','ElDropdown','ElDropdownMenu','ElDropdownItem']) app.component(name,Slot)
  const host = document.createElement('div'); document.body.append(host); app.mount(host); apps.push({app,host}); await flush()
  return {props,events,host,state:app._instance.subTree.component.setupState,button:label => [...host.querySelectorAll('button')].find(button => button.textContent.trim() === label)}
}
const baseConfig = () => requirementViewConfig(defaultRequirementState(),defaultRequirementPreferences())
beforeEach(() => { for (const mock of Object.values(api)) mock.mockReset(); api.getRequirementViews.mockResolvedValue({data:{items:[]}}) })
afterEach(() => apps.splice(0).forEach(({app,host}) => {app.unmount();host.remove()}))

describe('saved view interactions', () => {
  it('keeps changes as a draft and lets a readonly shared-view user save a personal copy', async () => {
    api.getRequirementViews.mockResolvedValue({data:{items:[{id:1,name:'Team',visibility:'project',version:'1',can_edit:false,config:baseConfig()}]}})
    api.createRequirementView.mockImplementation(async body => ({data:{...body,id:2,version:'1',can_edit:true}}))
    const page = await mount(RequirementViews,{projectId:1,userId:7,selectedId:1,currentConfig:baseConfig(),canShare:false})
    page.props.currentConfig.keyword = 'draft filter'; await flush()
    expect(page.host.textContent).toContain('有未保存的视图修改')
    expect(page.button('保存')).toBeUndefined()
    expect(api.updateRequirementView).not.toHaveBeenCalled()
    page.button('另存为').click(); await flush()
    const name = page.host.querySelector('input'); name.value = 'My filter'; name.dispatchEvent(new Event('input',{bubbles:true}))
    page.button('创建视图').click(); await flush()
    expect(api.createRequirementView.mock.calls[0][0]).toMatchObject({name:'My filter',visibility:'personal',project_id:1,config:{keyword:'draft filter'}})
  })

  it('retains the draft through a version conflict and uses the refreshed version only on the next explicit save', async () => {
    const view = {id:1,name:'Mine',visibility:'personal',version:'1',can_edit:true,config:baseConfig()}
    api.getRequirementViews.mockResolvedValue({data:{items:[view]}})
    api.updateRequirementView.mockRejectedValueOnce({response:{status:409}}).mockImplementationOnce(async (id,body) => ({data:{...view,...body,version:'3'}}))
    const page = await mount(RequirementViews,{projectId:1,userId:7,selectedId:1,currentConfig:baseConfig(),canShare:true})
    page.props.currentConfig.keyword = 'my draft'; await flush(); page.button('保存').click(); await flush()
    expect(page.host.textContent).toContain('当前草案已保留')
    api.getRequirementViews.mockResolvedValue({data:{items:[{...view,version:'2',config:{...baseConfig(),keyword:'someone else'}}]}})
    page.button('重新加载视图').click(); await flush()
    expect(page.props.currentConfig.keyword).toBe('my draft')
    expect(api.updateRequirementView).toHaveBeenCalledTimes(1)
    page.button('保存').click(); await flush()
    expect(api.updateRequirementView.mock.calls[1][1]).toMatchObject({version:'2',config:{keyword:'my draft'}})
  })

  it('ignores an old project response after switching project', async () => {
    let resolveOld
    api.getRequirementViews.mockImplementation(({project_id}) => project_id === 1 ? new Promise(resolve => {resolveOld=resolve}) : Promise.resolve({data:{items:[{id:2,name:'New project'}]}}))
    const page = await mount(RequirementViews,{projectId:1,userId:7,currentConfig:baseConfig()})
    page.props.projectId = 2; await flush(); resolveOld({data:{items:[{id:1,name:'Old project'}]}}); await flush()
    expect(page.state.views.map(view => view.id)).toEqual([2])
  })
})

describe('batch update interactions', () => {
  const props = () => ({projectId:1,userId:7,contextKey:'query-1',rows:[{id:1,title:'One',version:'1'},{id:2,title:'Two',version:'2'}],priorities:[{value:'high',label:'高'},{value:'low',label:'低'}],sprints:[],members:[],tags:[]})
  it('previews selected changes and retries only failed items after the user reviews refreshed versions', async () => {
    api.batchUpdateRequirements.mockResolvedValueOnce({data:{items:[{id:1,success:true},{id:2,success:false,code:409,message:'版本冲突'}]}}).mockResolvedValueOnce({data:{items:[{id:2,success:true}]}})
    api.getRequirement.mockResolvedValue({data:{id:2,title:'Two latest',version:'4',priority:'low'}})
    const page = await mount(RequirementBatchActions,props())
    page.button('批量修改').click(); await flush(); page.state.enabled.priority=true; page.state.draft.priority='high'
    page.button('预览修改').click(); await flush()
    expect(page.host.textContent).toContain('优先级设为：高')
    expect(api.batchUpdateRequirements).not.toHaveBeenCalled()
    page.button('确认修改 2 条').click(); await flush()
    const first = api.batchUpdateRequirements.mock.calls[0][0]
    expect(first.items).toEqual([{id:1,version:'1'},{id:2,version:'2'}]); expect(first.changes).toEqual({priority:'high'})
    expect(page.host.textContent).toContain('1 条成功'); expect(page.host.textContent).toContain('1 条失败')
    page.button('仅重试失败的 1 条').click(); await flush()
    expect(api.getRequirement.mock.calls.map(([id]) => id)).toEqual([2]); expect(api.batchUpdateRequirements).toHaveBeenCalledTimes(1)
    expect(page.host.textContent).toContain('当前：优先级：低')
    page.button('确认修改 1 条').click(); await flush()
    const retry = api.batchUpdateRequirements.mock.calls[1][0]
    expect(retry.items).toEqual([{id:2,version:'4'}]); expect(retry.client_request_id).toBe(first.client_request_id)
    expect(page.host.textContent).toContain('2 条成功')
  })

  it('distinguishes empty replacement from empty additions and closes stale query selections', async () => {
    const page = await mount(RequirementBatchActions,props())
    page.button('批量修改').click(); await flush(); page.state.enabled.tag_ids=true
    page.button('预览修改').click(); await flush(); expect(page.host.textContent).toContain('至少选择一个对象')
    page.state.draft.tag_ids.mode='replace'; page.button('预览修改').click(); await flush()
    expect(page.host.textContent).toContain('清空全部关联')
    page.props.contextKey='other-query'; await flush(); await page.state.submit()
    expect(page.state.visible).toBe(false); expect(api.batchUpdateRequirements).not.toHaveBeenCalled()
  })
})
