// @vitest-environment jsdom
import {afterEach,beforeEach,describe,expect,it,vi} from 'vitest'
import {createApp,defineComponent,h,nextTick,reactive} from 'vue'
import ElDialog from 'element-plus/es/components/dialog/index'
import RequirementAlternateViews from './RequirementAlternateViews.vue'

const api=vi.hoisted(()=>({getRequirementGroups:vi.fn(),getRequirement:vi.fn(),updateRequirement:vi.fn()}))
vi.mock('../../api/requirement',()=>api)
const statuses=[{value:'draft',label:'草稿'},{value:'approved',label:'已评审'},{value:'testing',label:'测试中'},{value:'done',label:'已完成'}]
const original={id:11,project_id:3,req_number:'REQ-11',title:'需求甲',status:'draft',priority:'medium',version:'REQ-11:1',planned_start_date:'2026-11-01',planned_end_date:'2026-11-03'}
let app,host
const flush=async()=>{await Promise.resolve();await nextTick();await new Promise(resolve=>setTimeout(resolve,5));await nextTick()}
function deferred(){let resolve,reject;const promise=new Promise((yes,no)=>{resolve=yes;reject=no});return{promise,resolve,reject}}
beforeEach(()=>{vi.resetAllMocks();api.getRequirementGroups.mockResolvedValue({data:{groups:[{key:'draft',count:12},{key:'testing',count:4}]}})})
afterEach(()=>{app?.unmount();host?.remove()})
async function mount(options={}){
 const props=reactive({mode:'board',rows:[{...original}],statuses,priorities:[],editable:true,contextKey:'all',projectId:3,userId:2,params:{scope:'all',page:2,per_page:20,group_key:'draft'},...options}),saved=vi.fn(),open=vi.fn()
 host=document.createElement('div');document.body.append(host);app=createApp({render:()=>h(RequirementAlternateViews,{...props,onSaved:saved,onOpen:open})})
 app.component('el-dialog',ElDialog)
 app.component('el-button',defineComponent({props:['disabled','loading'],setup:(props,{slots,attrs})=>()=>h('button',{...attrs,type:'button',disabled:props.disabled||props.loading},slots.default?.())}))
 app.component('el-empty',defineComponent({props:['description'],setup:props=>()=>h('p',props.description)}))
 app.mount(host);await flush();return{props,saved,open}
}
function button(text){return [...document.querySelectorAll('button')].find(item=>item.textContent.trim()===text)}
function selectStatus(status){const select=host.querySelector('.card-status select');select.value=status;select.dispatchEvent(new Event('change',{bubbles:true}))}
function changeDate(index,value){const input=document.querySelectorAll('.plan-fields input')[index];input.value=value;input.dispatchEvent(new Event('input',{bubbles:true}))}
function dragTo(status){const card=host.querySelector('.board-card'),event=new Event('dragstart',{bubbles:true});Object.defineProperty(event,'dataTransfer',{value:{setData:vi.fn(),effectAllowed:''}});card.dispatchEvent(event);host.querySelector(`[aria-label="${statuses.find(item=>item.value===status).label}"]`).dispatchEvent(new Event('drop',{bubbles:true,cancelable:true}))}

describe('alternate requirement views',()=>{
 it('rolls an optimistic status change and native select back when saving fails',async()=>{
  const save=deferred();api.updateRequirement.mockReturnValue(save.promise);await mount();selectStatus('testing');await flush()
  expect(host.querySelector('[aria-label="测试中"] .board-card')).toBeTruthy();expect(host.querySelector('.card-status select').disabled).toBe(true)
  save.reject(new Error('网络不可用'));await flush()
  expect(host.querySelector('[aria-label="草稿"] .board-card')).toBeTruthy();expect(host.querySelector('.card-status select').value).toBe('draft');expect(host.textContent).toContain('状态未变更：网络不可用');expect(button('确认重试')).toBeTruthy()
 })
 it('sends the project and current version on a native drag status change',async()=>{
  api.updateRequirement.mockResolvedValue({data:{...original,status:'testing',version:'REQ-11:2'}});const{saved}=await mount();dragTo('testing');await flush()
  expect(api.updateRequirement).toHaveBeenCalledWith(11,{project_id:3,status:'testing',version:'REQ-11:1'},{silentError:true});expect(saved).toHaveBeenCalledWith(expect.objectContaining({status:'testing',version:'REQ-11:2'}))
 })
 it('keeps the target after a conflict and retries only after loading the latest version',async()=>{
  api.updateRequirement.mockRejectedValueOnce({response:{status:409,data:{message:'版本冲突'}}}).mockResolvedValueOnce({data:{...original,status:'done',version:'REQ-11:4'}})
  api.getRequirement.mockResolvedValue({data:{...original,status:'testing',version:'REQ-11:3'}})
  const{saved}=await mount();selectStatus('done');await flush();expect(button('确认重试')).toBeUndefined();button('获取最新状态，保留目标状态').click();await flush()
  expect(host.textContent).toContain('移至 已完成');expect(host.querySelector('.card-status select').value).toBe('testing');expect(api.updateRequirement).toHaveBeenCalledTimes(1)
  button('确认重试').click();await flush();expect(api.updateRequirement.mock.calls[1][1]).toEqual({project_id:3,status:'done',version:'REQ-11:3'});expect(saved).toHaveBeenCalledTimes(1)
 })
 it('does not reapply a move if the refreshed requirement is already in the target status',async()=>{
  api.updateRequirement.mockRejectedValue({response:{status:409,data:{message:'版本冲突'}}});api.getRequirement.mockResolvedValue({data:{...original,status:'done',version:'REQ-11:2'}})
  await mount();selectStatus('done');await flush();button('获取最新状态，保留目标状态').click();await flush();button('确认重试').click();await flush();expect(api.updateRequirement).toHaveBeenCalledTimes(1);expect(host.textContent).toContain('当前需求已处于目标状态')
 })
 it('abandons preparation before mutation when project context changes',async()=>{
  const preparation=deferred(),beforeSave=vi.fn(()=>preparation.promise);const{props,saved}=await mount({beforeSave});selectStatus('testing');await flush();expect(beforeSave).toHaveBeenCalledWith(expect.objectContaining({id:11,status:'draft'}))
  props.projectId=7;props.contextKey='project-seven';props.rows=[{...original,id:21,project_id:7,title:'项目七需求'}];await flush();preparation.resolve();await flush();expect(api.updateRequirement).not.toHaveBeenCalled();expect(saved).not.toHaveBeenCalled();expect(host.textContent).toContain('项目七需求');expect(host.textContent).not.toContain('需求甲')
 })
 it('does not emit or overlay a late save into a different project',async()=>{
  const save=deferred();api.updateRequirement.mockReturnValue(save.promise);const{props,saved}=await mount();selectStatus('testing');await flush();expect(api.updateRequirement).toHaveBeenCalledTimes(1)
  props.projectId=7;props.rows=[{...original,id:21,project_id:7,title:'项目七需求'}];await flush();save.resolve({data:{...original,status:'testing'}});await flush();expect(saved).not.toHaveBeenCalled();expect(host.textContent).not.toContain('需求甲');expect(host.querySelector('.card-status select').value).toBe('draft')
 })
 it('gets full filtered counts without page or active group narrowing and shows failures honestly',async()=>{
  api.getRequirementGroups.mockRejectedValueOnce(new Error('统计失败'));await mount();expect(api.getRequirementGroups.mock.calls[0][0]).toEqual({scope:'all',project_id:3,group_by:'status'});expect([...host.querySelectorAll('h3 span')].map(item=>item.textContent)).toEqual(['—','—','—','—'])
  button('统计加载失败，重试').click();await flush();expect(host.querySelector('h3 span').textContent).toBe('12');expect(host.textContent).not.toContain('统计加载失败')
 })
 it('does not allow row edits with invalid account context or denied row permission',async()=>{
  await mount({userId:0});expect(api.getRequirementGroups).not.toHaveBeenCalled();expect(host.querySelector('.card-status')).toBeNull();expect(host.querySelector('.board-card').draggable).toBe(false)
 })
 it('validates date order and lets both dates be explicitly cleared',async()=>{
  api.updateRequirement.mockResolvedValue({data:{...original,planned_start_date:null,planned_end_date:null}});const{saved}=await mount({mode:'gantt'});button('调整排期').click();await flush();changeDate(0,'2026-11-10');changeDate(1,'2026-11-05');await flush();button('保存').click();await flush();expect(document.body.textContent).toContain('结束日期不能早于开始日期');expect(api.updateRequirement).not.toHaveBeenCalled()
  changeDate(0,'');changeDate(1,'');await flush();button('保存').click();await flush();expect(api.updateRequirement.mock.calls[0][1]).toEqual({project_id:3,version:'REQ-11:1',planned_start_date:null,planned_end_date:null});expect(saved).toHaveBeenCalledTimes(1)
 })
 it('preserves entered plan dates during conflict recovery and saves against the new version',async()=>{
  api.updateRequirement.mockRejectedValueOnce({response:{status:409,data:{message:'版本冲突'}}}).mockResolvedValueOnce({data:{...original,version:'REQ-11:3'}})
  api.getRequirement.mockResolvedValue({data:{...original,version:'REQ-11:2',planned_start_date:'2026-12-01',planned_end_date:'2026-12-02'}})
  await mount({mode:'gantt'});button('调整排期').click();await flush();changeDate(0,'2026-11-12');changeDate(1,'2026-11-18');await flush();button('保存').click();await flush();expect(button('保存').disabled).toBe(true)
  button('获取最新原排期，保留我的日期').click();await flush();expect([...document.querySelectorAll('.plan-fields input')].map(item=>item.value)).toEqual(['2026-11-12','2026-11-18']);expect(document.body.textContent).toContain('原排期：2026-12-01');button('保存').click();await flush();expect(api.updateRequirement.mock.calls[1][1]).toEqual({project_id:3,version:'REQ-11:2',planned_start_date:'2026-11-12',planned_end_date:'2026-11-18'})
 })
 it('distinguishes missing and invalid dates without inventing a current schedule',async()=>{
  const{props}=await mount({mode:'gantt',rows:[{...original,planned_start_date:null,planned_end_date:null}]});expect(host.textContent).toContain('未设置排期');expect(host.querySelector('.timeline-bar')).toBeNull()
  props.rows=[{...original,planned_start_date:'2026-02-31',planned_end_date:'2026-03-03'},{...original,id:12,planned_start_date:'2026-11-10',planned_end_date:'2026-11-01'}];await flush();expect(host.querySelectorAll('.timeline-bar')).toHaveLength(0);expect(host.querySelectorAll('.unscheduled')).toHaveLength(2);expect(host.textContent).toContain('排期无效')
 })
 it('renders every tree node once, including external parents and malformed cycles',async()=>{
  await mount({mode:'tree',rows:[{...original,id:11,parent_id:999,parent_title:'外部父需求'},{...original,id:12,parent_id:13},{...original,id:13,parent_id:12}]});expect(host.querySelectorAll('.tree-row')).toHaveLength(4);expect(host.textContent).toContain('父需求不符合当前筛选，仅展示关联关系');expect(host.textContent).toContain('层级关系异常')
 })
})

describe('full query visual projections',()=>{
 it('uses the complete query date domain while remaining rows load and distinguishes partial completion',async()=>{
  const{props}=await mount({mode:'gantt',summary:{total:900,status_counts:{draft:900},date_range:{start:'2025-01-01',end:'2028-01-01'}},complete:false})
  expect(host.textContent).toContain('已载入 1 / 900');expect(host.querySelector('.timeline-heading').textContent).toContain('2025-01-01');expect(host.querySelector('.timeline-heading').textContent).toContain('2028-01-01')
  props.complete=true;props.summary.total=1;await flush();expect(host.textContent).toContain('已完整载入 1 条')
 })
 it('joins a child to a parent from another original table page and resolves a pending parent placeholder',async()=>{
  const rows=Array.from({length:150},(_,index)=>({...original,id:1000+index,title:`需求 ${index}`,parent_id:index===0?1149:null,parent_title:'父需求',parent_matches:index===0}))
  const{props}=await mount({mode:'tree',rows:rows.slice(0,100),summary:{total:150,status_counts:{},date_range:{}}})
  expect(host.textContent).toContain('匹配当前查询的父需求尚未载入');expect(button('载入该父需求')).toBeTruthy()
  props.rows=rows;props.complete=true;await flush();expect(host.querySelectorAll('.tree-row')).toHaveLength(150);expect(host.textContent).not.toContain('尚未载入')
  const elements=[...host.querySelectorAll('.tree-row')];const parent=elements.findIndex(row=>row.querySelector('[data-requirement-id="1149"]'))
  expect(elements[parent+1].querySelector('[data-requirement-id="1000"]')).toBeTruthy()
 })
 it('marks a changed snapshot stale and disables editing instead of pretending data is complete',async()=>{
  await mount({summary:{total:200,status_counts:{draft:200},date_range:{}},stale:true,loadError:'查询结果已变化',complete:false})
  expect(host.textContent).toContain('已载入内容已过期');expect(host.querySelector('.card-status')).toBeNull();expect(host.querySelector('.board-card').draggable).toBe(false);expect(api.getRequirementGroups).not.toHaveBeenCalled()
 })
})
