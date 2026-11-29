// @vitest-environment jsdom
import {afterEach,describe,expect,it,vi} from 'vitest'
import {computed,createApp,defineComponent,h,inject,nextTick,provide} from 'vue'
import RequirementTracking from './RequirementTracking.vue'
const api=vi.hoisted(()=>({getRequirementTracking:vi.fn(),getRequirementTrackingCandidates:vi.fn(),addRequirementRelations:vi.fn(),removeRequirementRelations:vi.fn(),getLinkedApiCase:vi.fn(),getRequirementExecutionResult:vi.fn()}))
const navigate=vi.hoisted(()=>vi.fn())
const manualApi=vi.hoisted(()=>({getManagedExecution:vi.fn()}))
vi.mock('../../api/requirement',()=>api)
vi.mock('../../api/managedCaseExecution',()=>manualApi)
vi.mock('./ManagedCaseExecution.vue',()=>({default:{render:()=>null}}))
vi.mock('./LinkedRequirements.vue',()=>({default:{render:()=>null}}))
vi.mock('vue-router',()=>({useRoute:()=>({query:{projectName:'项目'}}),useRouter:()=>({push:navigate})}))
vi.mock('element-plus',()=>({ElMessageBox:{confirm:vi.fn().mockResolvedValue('confirm')}}))
let app,host
const flush=async()=>{await Promise.resolve();await nextTick();await Promise.resolve();await nextTick()}
afterEach(()=>{app?.unmount();host?.remove();vi.clearAllMocks()})
function mount(extra={}){
 const data={cases:[],bugs:[],environments:[{id:2,name:'测试环境'}],executions:[],permissions:{managed_cases:true,api_cases:true,bugs:true},summary:{linked_cases:0,completed:0,passed:0,failed:0,error:0,running:0,cancelled:0,skipped:0,unexecuted:0,open_bugs:0,pass_rate:null,execution_coverage:null},...extra}
 api.getRequirementTracking.mockResolvedValue({data});api.getRequirementTrackingCandidates.mockResolvedValue({data:{items:[{id:9,title:'新API用例'}],total:1}})
 host=document.createElement('div');document.body.append(host)
 app=createApp({render:()=>h(RequirementTracking,{requirementId:7,projectId:3,canEdit:true})})
 const container=defineComponent({setup:(_p,{slots})=>()=>h('div',slots.default?.())})
 for(const name of ['el-tabs','el-tab-pane','el-select','el-option','el-tag','el-checkbox','el-skeleton','el-pagination','el-dropdown-menu','el-dropdown-item'])app.component(name,container)
 app.component('el-input',{render:()=>h('input')})
 app.component('el-dialog',defineComponent({props:['modelValue'],setup:(props,{slots})=>()=>props.modelValue?h('section',[slots.default?.(),slots.footer?.()]):null}))
 app.component('el-button',defineComponent({props:['disabled','loading'],setup:(props,{slots,attrs})=>()=>h('button',{...attrs,disabled:props.disabled||props.loading},slots.default?.())}))
 app.component('el-alert',defineComponent({props:['title'],setup:props=>()=>h('p',props.title)}))
 app.component('el-dropdown',defineComponent({emits:['command'],setup:(_p,{emit})=>()=>h('button',{onClick:()=>emit('command','api')},'添加 API 关联')}))
 app.component('el-table',defineComponent({props:['data'],emits:['selection-change'],setup:(props,{slots,emit,expose})=>{provide('tableRows',computed(()=>props.data||[]));provide('selectRows',()=>emit('selection-change',props.data));expose({clearSelection:()=>emit('selection-change',[])});return()=>h('div',slots.default?.())}}))
 app.component('el-table-column',defineComponent({props:['type','prop'],setup:(props,{slots})=>{const rows=inject('tableRows'),select=inject('selectRows');return()=>props.type==='selection'?h('button',{onClick:select},'选择候选'):h('div',rows.value.map(row=>slots.default?slots.default({row}):row[props.prop]))}}))
 app.mount(host)
}
function button(text){return [...host.querySelectorAll('button')].find(item=>item.textContent.includes(text))}
describe('requirement tracking',()=>{
 it('shows undefined rates and missing coverage honestly for an empty scope',async()=>{
  mount();await flush();expect(host.textContent).toContain('未建立覆盖');expect(host.textContent).not.toContain('100.0%');expect(host.querySelector('.tracking-stats').textContent).toContain('执行通过率—');expect(host.querySelector('.tracking-stats').textContent).toContain('执行覆盖率—')
 })
 it('keeps managed and API case identities separate and opens API evidence in a dialog',async()=>{
  api.getLinkedApiCase.mockResolvedValue({data:{id:7,project_id:3,name:'API原始用例',method:'GET',url:'/health',expected_status:200}})
  mount({cases:[{id:7,case_type:'managed',case_no:'TC7',title:'管理同号',status:'unexecuted'},{id:7,case_type:'api',title:'API同号',status:'passed'}]});await flush();button('管理同号').click();expect(navigate).toHaveBeenCalledWith(expect.objectContaining({name:'TestCaseManagement',query:expect.objectContaining({case_type:'managed',case_id:'7'})}))
  button('API同号').click();await flush();expect(api.getLinkedApiCase).toHaveBeenCalledWith(7,{silentError:true});expect(host.textContent).toContain('API原始用例');expect(navigate).toHaveBeenCalledTimes(1)
 })
 it('sends the selected API relation type and object IDs explicitly',async()=>{
  api.addRequirementRelations.mockResolvedValue({data:{changed:1}})
  mount();await flush();button('添加 API 关联').click();await flush();expect(api.getRequirementTrackingCandidates).toHaveBeenCalledWith(7,expect.objectContaining({kind:'cases',case_type:'api',project_id:3,page:1}),{silentError:true})
  button('选择候选').click();await flush();button('关联所选').click();await flush();expect(api.addRequirementRelations).toHaveBeenCalledWith(7,{kind:'cases',case_type:'api',ids:[9],project_id:3},{silentError:true})
 })
 it('keeps actionable bugs and excludes inactive bugs using the server classification',async()=>{
  mount({bugs:[{id:1,title:'已解决待关闭',status:'resolved',is_open:true},{id:2,title:'关闭的缺陷',status:'closed',is_open:false},{id:3,title:'无效的缺陷',status:'invalid',is_open:false},{id:4,title:'终止的缺陷',status:'terminated',is_open:false},{id:5,title:'延后处理缺陷',status:'deferred',is_open:true}]});await flush();button('待处理缺陷').click();await flush();expect(host.textContent).toContain('已解决待关闭');expect(host.textContent).toContain('延后处理缺陷');for(const title of ['关闭的缺陷','无效的缺陷','终止的缺陷'])expect(host.textContent).not.toContain(title)
 })
 it('loads the actual execution result endpoint instead of inventing a page link',async()=>{
  api.getRequirementExecutionResult.mockResolvedValue({data:{id:5,status:'failed',actual_status:500,created_at:'2026-11-28 10:00:00'}})
  mount({cases:[{id:7,case_type:'api',title:'失败用例',status:'failed',execution:{result_url:'/api/results/5',environment_id:2,created_at:'2026-11-28 10:00:00'}}]});await flush();button('2026-11-28 10:00').click();await flush();expect(api.getRequirementExecutionResult).toHaveBeenCalledWith('/api/results/5',{silentError:true});expect(host.textContent).toContain('响应状态码 500')
 })
 it('opens manual evidence with immutable environment, shared round, actor and notes',async()=>{
  manualApi.getManagedExecution.mockResolvedValue({data:{id:8,project_id:3,status:'failed',source:'manual',notes:'Actual assertion failed',actor_name:'alice',environment_name:'原环境名',round:{name:'共享回归'},created_at:'2026-11-28 11:00:00'}})
  mount({cases:[{id:7,case_type:'managed',title:'人工失败',status:'failed',execution:{source:'manual',record_id:8,result_url:'/api/managed-case-executions/8',environment_id:2,environment_name:'原环境名',created_at:'2026-11-28 11:00:00'}}]});await flush();expect(host.textContent).toContain('人工 · 原环境名');button('2026-11-28 11:00').click();await flush();expect(manualApi.getManagedExecution).toHaveBeenCalledWith(8,{project_id:3},{silentError:true});expect(api.getRequirementExecutionResult).not.toHaveBeenCalled();expect(host.textContent).toContain('alice');expect(host.textContent).toContain('共享回归');expect(host.textContent).toContain('Actual assertion failed')
 })
})
