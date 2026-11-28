// @vitest-environment jsdom
import {afterEach,beforeEach,describe,expect,it,vi} from 'vitest'
import {createApp,defineComponent,h,nextTick,reactive} from 'vue'
import {createMemoryHistory,createRouter} from 'vue-router'
import LinkedRequirements from './LinkedRequirements.vue'

const api=vi.hoisted(()=>({getLinkedRequirements:vi.fn()}))
vi.mock('../../api/requirementLinks',()=>api)
let app,host
const flush=async()=>{await Promise.resolve();await nextTick();await new Promise(resolve=>setTimeout(resolve,1));await nextTick()}
const row=(id,title=`需求 ${id}`,project_id=3)=>({id,title,project_id,req_number:`ATP${id}`,status:'testing',status_label:'测试中',priority:'high',priority_label:'高'})
const response=(items=[row(11)],total=items.length,page=1)=>({data:{items,total,page,per_page:20,pages:Math.ceil(total/20)}})
function deferred(){let resolve,reject;return{promise:new Promise((yes,no)=>{resolve=yes;reject=no}),resolve,reject}}
beforeEach(()=>{vi.resetAllMocks();api.getLinkedRequirements.mockResolvedValue(response())})
afterEach(()=>{app?.unmount();app=null;host?.remove()})
async function mount(options={},path='/projects/3/test-cases?case_id=5'){
 const props=reactive({kind:'managed',targetId:5,projectId:3,...options})
 const page={render:()=>h('div')},router=createRouter({history:createMemoryHistory(),routes:[{name:'TestCaseManagement',path:'/projects/:projectId/test-cases',component:page},{name:'RequirementManagement',path:'/projects/:projectId/requirements',component:page}]})
 await router.push(path);host=document.createElement('div');document.body.append(host);app=createApp({render:()=>h(LinkedRequirements,props)});app.use(router)
 app.component('el-button',defineComponent({props:['loading'],setup:(props,{slots,attrs})=>()=>h('button',{...attrs,disabled:props.loading},slots.default?.())}))
 app.component('el-skeleton',defineComponent({setup:()=>()=>h('div','加载中')}))
 app.component('el-alert',defineComponent({props:['title'],setup:(props,{slots})=>()=>h('div',{role:'alert'},[props.title,slots.default?.()])}))
 app.component('el-tag',defineComponent({setup:(_props,{slots})=>()=>h('span',slots.default?.())}))
 app.component('el-pagination',defineComponent({props:['currentPage','total','disabled'],emits:['current-change'],setup:(props,{emit})=>()=>h('button',{class:'next-page',disabled:props.disabled,onClick:()=>emit('current-change',props.currentPage+1)},`下一页（${props.total}）`)}))
 app.mount(host);await flush();return{props,router}
}
function button(label){return [...host.querySelectorAll('button')].find(item=>item.textContent.trim()===label)}
describe('linked requirements from independent case and bug entry points',()=>{
 it('loads all typed links and follows server pagination rather than the originating requirement',async()=>{
  api.getLinkedRequirements.mockResolvedValueOnce(response([row(11),row(12)],23)).mockResolvedValueOnce(response([row(31)],23,2))
  await mount();expect(api.getLinkedRequirements.mock.calls[0].slice(0,3)).toEqual(['managed',5,{project_id:3,page:1,per_page:20}]);expect(host.textContent).toContain('关联需求 · 23');expect(host.querySelectorAll('.linked-title')).toHaveLength(2)
  host.querySelector('.next-page').click();await flush();expect(api.getLinkedRequirements.mock.calls[1][2].page).toBe(2);expect(host.textContent).toContain('需求 31');expect(host.textContent).not.toContain('需求 11')
 })
 it('opens the chosen linked requirement from an ordinary case page',async()=>{
  const{router}=await mount();host.querySelector('.linked-title').click();await flush();expect(router.currentRoute.value.name).toBe('RequirementManagement');expect(router.currentRoute.value.params.projectId).toBe('3');expect(router.currentRoute.value.query.detail).toBe('11')
 })
 it('preserves existing workbench filters when following links from an API case popup',async()=>{
  const{router}=await mount({kind:'api'},'/projects/3/requirements?scope=participating&page=2&detail=9');host.querySelector('.linked-title').click();await flush();expect(router.currentRoute.value.query).toMatchObject({scope:'participating',page:'2',detail:'11'})
 })
 it('clears previous links and ignores a stale response when the selected target changes',async()=>{
  const old=deferred();api.getLinkedRequirements.mockReturnValueOnce(old.promise).mockResolvedValueOnce(response([row(22,'新的缺陷需求')]))
  const{props}=await mount();props.kind='bugs';props.targetId=8;await flush();old.resolve(response([row(11,'旧用例需求')]));await flush()
  expect(api.getLinkedRequirements.mock.calls[0][3].signal.aborted).toBe(true);expect(host.textContent).toContain('新的缺陷需求');expect(host.textContent).not.toContain('旧用例需求');expect(api.getLinkedRequirements.mock.calls[1].slice(0,2)).toEqual(['bugs',8])
 })
 it('shows permission and network failures with retry instead of an empty association list',async()=>{
  api.getLinkedRequirements.mockRejectedValueOnce({response:{status:403,data:{message:'无权查看关联需求'}}});await mount();expect(host.querySelector('[role="alert"]').textContent).toContain('无权查看关联需求');expect(host.textContent).not.toContain('暂无关联需求')
  button('重试').click();await flush();expect(host.querySelectorAll('.linked-title')).toHaveLength(1);expect(host.querySelector('[role="alert"]')).toBeNull()
 })
 it('does not request invalid context or display cross-project response rows',async()=>{
  const{props}=await mount({projectId:0});expect(api.getLinkedRequirements).not.toHaveBeenCalled();expect(host.textContent).toContain('关联对象地址无效')
  api.getLinkedRequirements.mockResolvedValue(response([row(8,'其他项目需求',9)]));props.projectId=3;await flush();expect(host.textContent).toContain('关联需求响应无效');expect(host.textContent).not.toContain('其他项目需求')
 })
 it('moves to the last remaining page when relationship changes remove the current page',async()=>{
  api.getLinkedRequirements.mockResolvedValueOnce(response([row(11)],21)).mockResolvedValueOnce(response([],1,2)).mockResolvedValueOnce(response([row(12)],1,1))
  await mount();host.querySelector('.next-page').click();await flush();expect(api.getLinkedRequirements.mock.calls.map(call=>call[2].page)).toEqual([1,2,1]);expect(host.textContent).toContain('需求 12');expect(host.querySelector('.next-page')).toBeNull()
 })
 it('aborts in-flight reads on unmount without touching the next screen',async()=>{
  const pending=deferred();api.getLinkedRequirements.mockReturnValue(pending.promise);await mount();const signal=api.getLinkedRequirements.mock.calls[0][3].signal;app.unmount();app=null;expect(signal.aborted).toBe(true);pending.resolve(response());await flush();expect(host.textContent).toBe('')
 })
})
