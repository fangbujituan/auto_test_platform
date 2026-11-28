import {describe,expect,it,vi} from 'vitest'
import {createRequirementProjectionLoader} from './requirementProjection'
const row=id=>({id,project_id:1,title:`Requirement ${id}`,version:`R${id}:1`})
function response(items,total,{cursor=null,complete=true,snapshot='stable'}={}){return{data:{items,summary:{total,status_counts:{draft:total},date_range:{start:'2020-01-01',end:'2030-01-01'}},next_cursor:cursor,complete,snapshot}}}
function deferred(){let resolve,reject;const promise=new Promise((yes,no)=>{resolve=yes;reject=no});return{promise,resolve,reject}}
async function flush(){for(let index=0;index<8;index++)await Promise.resolve()}
function source(count){return vi.fn(async params=>{const start=params.cursor?Number(params.cursor):0,end=Math.min(count,start+params.limit);return response(Array.from({length:end-start},(_,index)=>row(start+index+1)),count,{complete:end===count,cursor:end===count?null:String(end)})})}
describe('complete requirement query traversal',()=>{
 it('loads over one hundred records without table pagination, explicitly continues and reaches a verified complete state',async()=>{
  const fetch=source(1205),view=createRequirementProjectionLoader(fetch)
  await view.reload({project_id:1,page:9,per_page:20,layout:'board',statuses:'draft'})
  expect(view.rows.value).toHaveLength(1000);expect(view.complete.value).toBe(false);expect(view.summary.value.total).toBe(1205)
  expect(fetch.mock.calls[0][0]).toEqual({project_id:1,statuses:'draft',limit:500})
  await view.more();expect(view.rows.value).toHaveLength(1205);expect(view.complete.value).toBe(true);expect(new Set(view.rows.value.map(row=>row.id)).size).toBe(1205)
  expect(fetch.mock.calls).toHaveLength(3)
 })
 it('keeps the verified prefix after a network failure and retries the same cursor',async()=>{
  const fetch=source(1205),normal=fetch.getMockImplementation();fetch.mockImplementationOnce(normal).mockRejectedValueOnce(new Error('network failure'))
  const view=createRequirementProjectionLoader(fetch);await view.reload({project_id:1})
  expect(view.rows.value).toHaveLength(500);expect(view.stale.value).toBe(false);expect(view.error.value).toBe('network failure')
  await view.more();expect(view.complete.value).toBe(true);expect(fetch.mock.calls[1][0].cursor).toBe(fetch.mock.calls[2][0].cursor)
 })
 it('preserves but labels a stale snapshot and requires a fresh traversal after conflict',async()=>{
  const fetch=source(1500),view=createRequirementProjectionLoader(fetch);await view.reload({project_id:1})
  fetch.mockRejectedValueOnce({response:{status:409,data:{message:'查询结果已变化'}}});await view.more()
  expect(view.rows.value).toHaveLength(1000);expect(view.stale.value).toBe(true);expect(view.complete.value).toBe(false)
  const calls=fetch.mock.calls.length;await view.more();expect(fetch.mock.calls).toHaveLength(calls)
  await view.reload({project_id:1},{retain:true});expect(view.stale.value).toBe(false);expect(fetch.mock.calls.at(-2)[0]).not.toHaveProperty('cursor')
 })
 it('rejects a falsely complete result when matching records were lost between server queries',async()=>{
  const view=createRequirementProjectionLoader(async()=>response([row(1)],2))
  await view.reload({project_id:1});expect(view.complete.value).toBe(false);expect(view.stale.value).toBe(true);expect(view.error.value).toContain('未完整载入')
 })
 it('ignores an old project response and keeps project isolation after cancellation',async()=>{
  const old=deferred(),fetch=vi.fn().mockReturnValueOnce(old.promise).mockResolvedValueOnce(response([{...row(2),project_id:2}],1,{snapshot:'p2'})),view=createRequirementProjectionLoader(fetch)
  const first=view.reload({project_id:1});await view.reload({project_id:2});old.resolve(response([row(1)],1));await first
  expect(view.rows.value.map(item=>item.project_id)).toEqual([2]);expect(fetch.mock.calls[0][1].signal.aborted).toBe(true)
 })
 it('can cancel loading all and resume from the last verified batch without duplication',async()=>{
  const fetch=source(1800),view=createRequirementProjectionLoader(fetch);await view.reload({project_id:1})
  const delayed=deferred();fetch.mockReturnValueOnce(delayed.promise);const pending=view.all();await flush();view.cancel();delayed.resolve(response(Array.from({length:500},(_,index)=>row(1001+index)),1800,{cursor:'1500',complete:false}));await pending
  expect(view.rows.value).toHaveLength(1000);expect(view.paused.value).toBe(true);expect(view.loading.value).toBe(false)
  await view.all();expect(view.rows.value).toHaveLength(1800);expect(view.complete.value).toBe(true)
 })
 it.each([401,403,404])('clears revoked or deleted project data for status %s',async status=>{
  const fetch=source(1500),view=createRequirementProjectionLoader(fetch);await view.reload({project_id:1})
  fetch.mockRejectedValueOnce({response:{status,data:{message:'权限已撤销'}}});await view.more()
  expect(view.rows.value).toEqual([]);expect(view.forbidden.value).toBe(true);expect(view.error.value).toBe('权限已撤销')
 })
 it('keeps a previously complete view complete when a refresh adds more matches',async()=>{
  const fetch=source(200),view=createRequirementProjectionLoader(fetch);await view.reload({project_id:1});expect(view.complete.value).toBe(true)
  fetch.mockImplementation(source(1800));await view.reload({project_id:1},{retain:true})
  expect(view.rows.value).toHaveLength(1800);expect(view.complete.value).toBe(true)
 })
 it('does not request additional batches for an already loaded DOM dataset identifier',async()=>{
  const fetch=source(2500),view=createRequirementProjectionLoader(fetch);await view.reload({project_id:1});const calls=fetch.mock.calls.length
  await view.until('100');expect(fetch.mock.calls).toHaveLength(calls);expect(view.rows.value).toHaveLength(1000)
 })
 it.each([1400,'1400'])('stops at the cross-batch parent %s without silently claiming the remaining query is complete',async parentId=>{
  const view=createRequirementProjectionLoader(source(2500));await view.reload({project_id:1});await view.until(parentId)
  expect(view.rows.value).toHaveLength(1500);expect(view.rows.value.some(item=>item.id===1400)).toBe(true);expect(view.complete.value).toBe(false)
 })
})
