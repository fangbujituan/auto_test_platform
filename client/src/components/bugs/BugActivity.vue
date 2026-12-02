<template>
  <section class="bug-activity" :aria-label="mode === 'comments' ? '评论与备注' : '操作记录'">
    <template v-if="mode === 'comments'">
      <div v-if="canComment" class="comment-composer">
        <el-input v-model="draft" type="textarea" :autosize="{ minRows: 3, maxRows: 8 }" :disabled="sending" maxlength="20000" placeholder="补充讨论内容，Ctrl / ⌘ + Enter 发送" aria-label="评论内容" @keydown="handleCommentKey" />
        <div class="composer-actions"><span>Enter 换行</span><el-button type="primary" :loading="sending" :disabled="!draft.trim()" @click="submit">{{ sendError ? '重试发送' : '发送评论' }}</el-button></div>
        <el-alert v-if="sendError" :title="sendError" type="error" :closable="false" show-icon />
      </div>
      <el-skeleton v-if="commentsLoading && !comments.length" :rows="3" animated />
      <el-alert v-if="commentsError" :title="commentsError" type="error" :closable="false"><el-button link @click="loadComments(true)">重新加载</el-button></el-alert>
      <el-empty v-else-if="!commentsLoading && !comments.length" description="暂无评论与备注" :image-size="70" />
      <article v-for="comment in comments" :key="comment.id" class="entry">
        <div class="entry-heading"><strong>{{ comment.author?.username || comment.author_name || '未知用户' }}</strong><time>{{ formatDate(comment.created_at) }}</time></div>
        <p class="comment-content">{{ comment.content }}</p>
      </article>
      <el-button v-if="comments.length < commentTotal" :loading="commentsLoading" @click="loadComments(false)">加载更多评论</el-button>
    </template>
    <template v-else>
      <div class="activity-filters">
        <el-input v-model="keyword" placeholder="搜索操作记录" clearable aria-label="搜索操作记录" @keyup.enter="loadActivities(true)" @clear="loadActivities(true)" />
        <el-select v-model="actorId" clearable filterable placeholder="全部操作人" aria-label="操作人" @change="loadActivities(true)"><el-option v-for="member in metadata.members || []" :key="member.id ?? member.user_id" :value="member.id ?? member.user_id" :label="member.username || member.name" /></el-select>
        <el-button @click="loadActivities(true)">查询</el-button>
      </div>
      <el-skeleton v-if="activitiesLoading && !activities.length" :rows="3" animated />
      <el-alert v-if="activitiesError" :title="activitiesError" type="error" :closable="false"><el-button link @click="loadActivities(true)">重新加载</el-button></el-alert>
      <el-empty v-else-if="!activitiesLoading && !activities.length" description="暂无匹配的操作记录" :image-size="70" />
      <article v-for="activity in activities" :key="activity.id" class="entry">
        <div class="entry-heading"><strong>{{ activity.actor_name || activity.actor?.username || '系统' }}</strong><time>{{ formatDate(activity.created_at) }}</time></div>
        <p class="activity-action">{{ actionLabels[activity.action] || activity.action || '更新缺陷' }}</p>
        <el-collapse v-if="activity.changes?.length" class="change-list">
          <el-collapse-item v-for="change in activity.changes" :key="change.field" :name="`${activity.id}-${change.field}`" :title="fieldLabels[change.field] || change.field">
            <template #title><span class="change-heading"><span class="change-field">{{ fieldLabels[change.field] || change.field }}</span><span class="change-preview" :title="`${summaryValue(change.field, change.before)} → ${summaryValue(change.field, change.after)}`">{{ summaryValue(change.field, change.before) }} → {{ summaryValue(change.field, change.after) }}</span></span></template>
            <div class="change-values">
              <div><span>修改前</span><RequirementDescription v-if="change.field === 'description' && isRichText(change.before)" :content="change.before" /><p v-else>{{ formatValue(change.field, change.before) }}</p></div>
              <div><span>修改后</span><RequirementDescription v-if="change.field === 'description' && isRichText(change.after)" :content="change.after" /><p v-else>{{ formatValue(change.field, change.after) }}</p></div>
            </div>
          </el-collapse-item>
        </el-collapse>
      </article>
      <el-button v-if="activities.length < activityTotal" :loading="activitiesLoading" @click="loadActivities(false)">加载更多记录</el-button>
    </template>
  </section>
</template>
<script setup>
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { getBugComments, createBugComment, getBugActivities } from '../../api/bug'
import RequirementDescription from '../requirements/RequirementDescription.vue'
import { cleanRequirementHtml } from '../requirements/requirementRichText'
const props = defineProps({ bugId: [Number, String], projectId: [Number, String], canComment: Boolean, refreshKey: [String, Number], mode: {type:String,default:'comments'}, metadata: {type:Object,default:()=>({})} })
const draft = ref(''), sending = ref(false), sendError = ref(''), keyword = ref(''), actorId = ref(null)
const comments = ref([]), commentTotal = ref(0), commentPage = ref(0), commentsLoading = ref(false), commentsError = ref('')
const activities = ref([]), activityTotal = ref(0), activityPage = ref(0), activitiesLoading = ref(false), activitiesError = ref('')
let generation = 0, commentsSequence = 0, activitiesSequence = 0, sentContent = '', requestKey = ''
const isDirty = computed(() => Boolean(draft.value.trim()) || sending.value)
const fieldLabels = { title:'名称',description:'描述',status:'状态',priority:'优先级',severity:'严重程度',assignee_id:'经办人',verifier_id:'验证人员',reporter_id:'报告人',category:'业务分类',module:'模块',terminal_type:'终端分类',issue_type:'问题类型',discovery_stage:'发现阶段',discovery_method:'发现方式',environment:'发生环境',version:'发现版本',planned_start_date:'计划开始日期',planned_end_date:'计划结束日期',root_cause:'产生归因',developer_result:'研发确认结果',verification_result:'验证确认结果',resolution_note:'解决说明',steps_to_reproduce:'复现步骤',expected_result:'预期结果',actual_result:'实际结果',related_requirement_ids:'关联需求',tags:'标签',resolution:'解决方案',current_owner_id:'当前负责人',status_changed_at:'状态更新时间',resolved_at:'解决时间',closed_at:'关闭时间',resolved_by:'解决人',created_at:'创建时间',updated_at:'更新时间',attachments:'附件',related_apis:'关联接口',related_test_cases:'关联测试用例' }
const actionLabels = {create:'创建缺陷',update:'更新缺陷',status:'状态流转',transition:'状态流转',comment:'发表评论',delete:'删除缺陷'}
const message = (error, fallback) => error.response?.data?.message || error.message || fallback
const formatDate = value => value == null ? '未设置' : String(value).replace('T',' ').slice(0,19)
const isRichText = value => typeof value === 'string' && value !== ''
const resolutionLabels = {fixed:'已修复',wont_fix:'不修复',duplicate:'重复问题',cannot_reproduce:'无法复现',by_design:'符合设计'}
const validContext = () => [props.projectId,props.bugId].every(value => Number.isSafeInteger(Number(value)) && Number(value) > 0)
function formatValue(field, value) {
  if (value === null || value === undefined) return '未设置'
  if (value === '') return '空文本'
  if (Array.isArray(value) && !value.length) return '空列表'
  if (typeof value === 'boolean' || value === 0) return String(value)
  if (field === 'status' || field === 'priority' || field === 'severity') return props.metadata[{status:'statuses',priority:'priorities',severity:'severities'}[field]]?.find(item => item.value === value)?.label || value
  if (['assignee_id','verifier_id','reporter_id','current_owner_id','resolved_by'].includes(field)) return props.metadata.members?.find(member => Number(member.id ?? member.user_id) === Number(value))?.username || `用户 ${value}`
  if (['status_changed_at','resolved_at','closed_at','created_at','updated_at'].includes(field)) return formatDate(value)
  if (field === 'resolution') return resolutionLabels[value] ?? String(value)
  const option = props.metadata.options?.[field]?.find(item => item.value === value)
  return option?.label || (typeof value === 'object' ? JSON.stringify(value) : String(value))
}
function summaryValue(field, value) {
  let text
  if (field === 'description' && isRichText(value)) {
    const container = document.createElement('div')
    container.innerHTML = cleanRequirementHtml(value)
    text = container.textContent.trim() || (container.querySelector('img') ? '图片内容' : '空文本')
  } else text = String(formatValue(field, value))
  return text.length > 100 ? `${text.slice(0,100)}…` : text
}
function mergeEntries(previous, incoming) { return [...new Map([...previous,...incoming].map(item => [item.id,item])).values()] }
async function loadComments(reset = false) {
  if (!validContext()) return
  const current = generation, sequence = ++commentsSequence, page = reset ? 1 : commentPage.value + 1
  commentsLoading.value = true; commentsError.value = ''
  try {
    const {data} = await getBugComments(props.projectId,props.bugId,{page,per_page:20},{silentError:true})
    if (current !== generation || sequence !== commentsSequence) return
    comments.value = mergeEntries(reset ? [] : comments.value,data.items || []); commentTotal.value = data.total; commentPage.value = page
  } catch(error) { if(current === generation && sequence === commentsSequence) commentsError.value = message(error,'评论加载失败') }
  finally { if(current === generation && sequence === commentsSequence) commentsLoading.value = false }
}
async function loadActivities(reset = false) {
  if (!validContext()) return
  const current = generation, sequence = ++activitiesSequence, page = reset ? 1 : activityPage.value + 1
  activitiesLoading.value = true; activitiesError.value = ''
  try {
    const {data} = await getBugActivities(props.projectId,props.bugId,{page,per_page:20,keyword:keyword.value.trim() || undefined,actor_id:actorId.value || undefined},{silentError:true})
    if(current !== generation || sequence !== activitiesSequence) return
    activities.value = mergeEntries(reset ? [] : activities.value,data.items || []); activityTotal.value = data.total; activityPage.value = page
  } catch(error) { if(current === generation && sequence === activitiesSequence) activitiesError.value = message(error,'操作记录加载失败') }
  finally { if(current === generation && sequence === activitiesSequence) activitiesLoading.value = false }
}
async function submit() {
  if(sending.value || !props.canComment || !draft.value.trim() || !validContext()) return false
  const current = generation, content = draft.value.trim()
  if(content.length > 20000) {sendError.value='评论不能超过 20000 字';return false}
  if(sentContent !== content || !requestKey) {sentContent=content;requestKey=globalThis.crypto?.randomUUID?.() || `comment-${Date.now()}-${Math.random().toString(36).slice(2)}`}
  sending.value=true;sendError.value=''
  try {
    await createBugComment(props.projectId,props.bugId,{content,client_request_id:requestKey},{silentError:true})
    if(current !== generation)return false
    draft.value='';requestKey='';sentContent='';await Promise.all([loadComments(true),loadActivities(true)]);return true
  } catch(error) {if(current === generation)sendError.value=message(error,'发送失败，内容已保留');return false}
  finally {if(current === generation)sending.value=false}
}
function handleCommentKey(event) {if(event.key==='Enter' && !event.isComposing && (event.ctrlKey || event.metaKey)){event.preventDefault();submit()}}
function discardDraft() {if(!sending.value){draft.value='';sendError.value='';requestKey='';sentContent=''}}
watch(()=>[props.bugId,props.projectId],()=>{generation++;comments.value=[];activities.value=[];commentTotal.value=0;activityTotal.value=0;commentPage.value=0;activityPage.value=0;draft.value='';sendError.value='';requestKey='';sentContent='';sending.value=false;keyword.value='';actorId.value=null;loadComments(true);loadActivities(true)},{immediate:true})
watch(()=>props.refreshKey,()=>loadActivities(true))
onBeforeUnmount(()=>{generation++;commentsSequence++;activitiesSequence++})
defineExpose({isDirty,sending,submit,discardDraft,reload:()=>Promise.all([loadComments(true),loadActivities(true)])})
</script>
<style scoped>
.bug-activity{padding:16px 0}.comment-composer{margin-bottom:20px}.composer-actions{display:flex;justify-content:space-between;align-items:center;margin:8px 0;font-size:12px;color:var(--el-text-color-secondary)}.entry{padding:18px 0;border-bottom:1px solid var(--el-border-color-lighter)}.entry-heading{display:flex;align-items:center;gap:12px;font-size:13px}.entry-heading time{font-size:12px;color:var(--el-text-color-secondary)}.comment-content{white-space:pre-wrap;overflow-wrap:anywhere;font-size:14px;line-height:1.7;margin:8px 0 0}.activity-action{font-size:14px;margin:8px 0}.change-values{display:grid;grid-template-columns:1fr 1fr;gap:16px}.change-values>div{min-width:0;padding:12px;border-radius:6px;background:var(--el-fill-color-light)}.change-values>div>span{display:block;font-size:12px;color:var(--el-text-color-secondary);margin-bottom:8px}.change-values p{white-space:pre-wrap;overflow-wrap:anywhere;margin:0}.change-list{border:0}.change-heading{display:flex;align-items:center;gap:14px;width:100%;min-width:0;text-align:left}.change-field{flex-shrink:0;font-size:13px}.change-preview{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:var(--el-text-color-regular);font-size:12px;font-weight:400}.activity-filters{display:flex;gap:8px;margin-bottom:16px}.activity-filters .el-select{width:160px;flex-shrink:0}@media(max-width:640px){.change-values{grid-template-columns:1fr}.activity-filters{flex-wrap:wrap}}
</style>
