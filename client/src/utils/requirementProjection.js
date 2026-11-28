import { ref } from 'vue'
import { parseRequirementId } from './requirementWorkbench'

const INITIAL_LIMIT = 1000
const BATCH_LIMIT = 500

// A cancellable traversal of one immutable query snapshot. The caller owns route lifecycle.
export function createRequirementProjectionLoader(fetchBatch) {
  const rows = ref([]), summary = ref({total:0,status_counts:{},date_range:{start:null,end:null}})
  const loading = ref(false), complete = ref(false), stale = ref(false), error = ref(''), paused = ref(false), forbidden = ref(false)
  let generation = 0, controller = null, params = null, cursor = null, snapshot = null
  function stop() { generation++; controller?.abort(); controller=null; loading.value=false }
  function cancel() { stop(); paused.value=true }
  function reset() { stop(); rows.value=[]; summary.value={total:0,status_counts:{},date_range:{start:null,end:null}}; complete.value=false;stale.value=false;error.value='';paused.value=false;forbidden.value=false;params=null;cursor=null;snapshot=null }
  function invalid(message) { const failure=new Error(message);failure.stale=true;throw failure }
  async function traverse(target, fresh=false, untilId=null) {
    if (!params || loading.value || (!fresh && (stale.value || complete.value))) return false
    const current=++generation
    controller=new AbortController();loading.value=true;paused.value=false;error.value='';forbidden.value=false
    let published=false
    let collected=fresh?[]:[...rows.value], nextCursor=fresh?null:cursor, nextSnapshot=fresh?null:snapshot
    try {
      do {
        const request={...params,limit:BATCH_LIMIT}
        if(nextCursor){request.cursor=nextCursor;request.snapshot=nextSnapshot}
        const response=await fetchBatch(request,{silentError:true,signal:controller.signal})
        if(current!==generation)return false
        const data=response.data
        if(!Array.isArray(data?.items)||!Number.isInteger(data.summary?.total)||data.summary.total<0||typeof data.snapshot!=='string')invalid('视图数据格式异常，请刷新重试。')
        if(nextSnapshot && (data.snapshot!==nextSnapshot || data.summary.total!==summary.value.total))invalid('查询结果已变化，请刷新整个视图。')
        const ids=new Set(collected.map(row=>row.id))
        for(const row of data.items){if(!Number.isInteger(row.id)||row.project_id!==params.project_id||ids.has(row.id))invalid('视图数据出现重复或项目不匹配，请刷新重试。');ids.add(row.id)}
        const merged=[...collected,...data.items]
        if(merged.length>data.summary.total)invalid('查询结果数量已变化，请刷新整个视图。')
        if(data.complete && (data.next_cursor || merged.length!==data.summary.total))invalid('查询结果未完整载入，请刷新整个视图。')
        if(!data.complete && (!data.next_cursor || data.next_cursor===nextCursor || !data.items.length))invalid('继续加载游标异常，请刷新整个视图。')
        collected=merged;nextCursor=data.next_cursor;nextSnapshot=data.snapshot
        published=true;rows.value=collected;summary.value=data.summary;cursor=nextCursor;snapshot=nextSnapshot;complete.value=!!data.complete;stale.value=false
        if(complete.value || (untilId && ids.has(untilId)))break
      } while(collected.length<target)
      return true
    } catch(failure) {
      if(current!==generation)return false
      const status=failure.response?.status
      if([401,403,404].includes(status)){rows.value=[];summary.value={total:0,status_counts:{},date_range:{start:null,end:null}};forbidden.value=true;cursor=null;snapshot=null}
      stale.value=!!failure.stale || status===409 || (fresh && !published && rows.value.length>0)
      complete.value=false
      error.value=failure.response?.data?.message || failure.message || '加载失败，请重试。'
      return false
    } finally {if(current===generation){loading.value=false;controller=null}}
  }
  function reload(query,{retain=false,target=INITIAL_LIMIT,untilId=null}={}) {
    const previousCount=rows.value.length, wasComplete=complete.value
    stop();params={...query};for(const key of ['page','per_page','layout','cursor','snapshot','limit'])delete params[key]
    if(!retain){rows.value=[];summary.value={total:0,status_counts:{},date_range:{start:null,end:null}}}
    stale.value=retain&&rows.value.length>0;complete.value=false;error.value='';cursor=null;snapshot=null
    return traverse(retain && wasComplete ? Infinity : retain ? Math.max(target,previousCount) : target,true,untilId)
  }
  function more(){return traverse(rows.value.length+INITIAL_LIMIT)}
  function all(){return traverse(Infinity)}
  function until(id){const target=parseRequirementId(id);if(!target)return Promise.resolve(false);return rows.value.some(row=>row.id===target)?Promise.resolve(true):traverse(Infinity,false,target)}
  return {rows,summary,loading,complete,stale,error,paused,forbidden,reload,more,all,until,cancel,reset}
}
