<template>
  <section class="activity-section" aria-label="协作与活动记录">
    <el-tabs v-model="activeTab">
      <el-tab-pane label="评论" name="comments">
        <div v-if="canComment" class="comment-composer">
          <el-input v-model="draft" type="textarea" :autosize="{minRows:3,maxRows:8}" :disabled="sending" placeholder="补充讨论内容，Ctrl / ⌘ + Enter 发送" aria-label="评论内容" @keydown="handleCommentKey" />
          <div class="composer-actions"><span>Enter 换行</span><el-button type="primary" :loading="sending" :disabled="!draft.trim()" @click="submit">{{ sendError ? '重试发送' : '发送评论' }}</el-button></div>
          <el-alert v-if="sendError" :title="sendError" type="error" :closable="false" show-icon />
        </div>
        <el-skeleton v-if="commentsLoading && !comments.length" :rows="3" animated />
        <el-alert v-if="commentsError" :title="commentsError" type="error" :closable="false"><el-button link @click="loadComments(true)">重新加载</el-button></el-alert>
        <p v-else-if="!commentsLoading && !comments.length" class="empty-copy">暂无评论</p>
        <article v-for="comment in comments" :key="comment.id" class="comment-item">
          <div class="entry-heading"><strong>{{ authorName(comment) }}</strong><time>{{ formatDate(comment.created_at) }}</time></div>
          <p class="comment-content">{{ comment.content }}</p>
        </article>
        <el-button v-if="comments.length < commentTotal" :loading="commentsLoading" @click="loadComments(false)">加载更多评论</el-button>
      </el-tab-pane>
      <el-tab-pane label="活动记录" name="activities">
        <el-skeleton v-if="activitiesLoading && !activities.length" :rows="3" animated />
        <el-alert v-if="activitiesError" :title="activitiesError" type="error" :closable="false"><el-button link @click="loadActivities(true)">重新加载</el-button></el-alert>
        <p v-else-if="!activitiesLoading && !activities.length" class="empty-copy">暂无活动记录</p>
        <article v-for="activity in activities" :key="activity.id" class="activity-item">
          <div class="entry-heading"><strong>{{ authorName(activity) }}</strong><time>{{ formatDate(activity.created_at) }}</time></div>
          <p class="activity-action">{{ activity.action || '更新需求' }}</p>
          <el-collapse v-if="changesFor(activity).length" class="change-list">
            <el-collapse-item v-for="change in changesFor(activity)" :key="change.field" :name="`${activity.id}-${change.field}`" :title="`修改${fieldLabels[change.field] || change.field}`">
              <div class="change-values"><div><span>修改前</span><RequirementDescription v-if="change.field === 'description'" :content="change.before || ''" /><p v-else>{{ formatValue(change.field, change.before) }}</p></div><div><span>修改后</span><RequirementDescription v-if="change.field === 'description'" :content="change.after || ''" /><p v-else>{{ formatValue(change.field, change.after) }}</p></div></div>
            </el-collapse-item>
          </el-collapse>
          <p v-else-if="activity.detail" class="legacy-detail">{{ typeof activity.detail === 'string' ? activity.detail : JSON.stringify(activity.detail) }}</p>
        </article>
        <el-button v-if="activities.length < activityTotal" :loading="activitiesLoading" @click="loadActivities(false)">加载更多记录</el-button>
      </el-tab-pane>
    </el-tabs>
  </section>
</template>
<script setup>
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { getRequirementComments, createRequirementComment, getRequirementActivities } from '../../api/requirement'
import { parseRequirementId } from '../../utils/requirementWorkbench'
import RequirementDescription from './RequirementDescription.vue'
const props = defineProps({ requirementId: [Number, String], projectId: [Number, String], canComment: Boolean, refreshKey: [String, Number], metadata: { type: Object, default: () => ({}) }, members: { type: Array, default: () => [] }, tags: { type: Array, default: () => [] } })
const activeTab = ref('comments'), draft = ref(''), sending = ref(false), sendError = ref('')
const comments = ref([]), commentTotal = ref(0), commentPage = ref(0), commentsLoading = ref(false), commentsError = ref('')
const activities = ref([]), activityTotal = ref(0), activityPage = ref(0), activitiesLoading = ref(false), activitiesError = ref('')
let generation = 0, commentsSequence = 0, activitiesSequence = 0, sentContent = '', requestKey = ''
const isDirty = computed(() => Boolean(draft.value.trim()) || sending.value)
const fieldLabels = { title: '名称', description: '描述', status: '状态', priority: '优先级', sprint_id: '冲刺', assignee_ids: '关联人', tag_ids: '标签', owner_id: '负责人', planned_start_date: '计划开始日期', planned_end_date: '计划结束日期' }
const message = (error, fallback) => error.response?.data?.message || error.message || fallback
const formatDate = value => String(value || '').replace('T', ' ').slice(0, 16)
const authorName = entry => entry.author?.username || entry.actor?.username || entry.author_name || entry.actor_name || entry.username || '系统'
function changesFor(activity) {
  if (Array.isArray(activity.changes)) return activity.changes
  let changes = activity.changes || activity.detail
  if (typeof changes === 'string') { try { changes = JSON.parse(changes) } catch { return [] } }
  return changes && typeof changes === 'object' ? Object.entries(changes).filter(([, value]) => value && typeof value === 'object' && ('before' in value || 'after' in value)).map(([field, value]) => ({ field, ...value })) : []
}
function formatValue(field, value) {
  if (value == null || value === '' || (Array.isArray(value) && !value.length)) return '未设置'
  if (field === 'status' || field === 'priority') return props.metadata[field === 'status' ? 'statuses' : 'priorities']?.find(item => item.value === value)?.label || value
  if (field === 'owner_id' || field === 'assignee_ids') return (Array.isArray(value) ? value : [value]).map(id => props.members.find(member => (member.user_id ?? member.id) === id)?.username || `用户 ${id}`).join('、')
  if (field === 'tag_ids') return value.map(id => props.tags.find(tag => tag.id === id)?.name || `标签 ${id}`).join('、')
  return typeof value === 'object' ? JSON.stringify(value) : String(value)
}
function mergeEntries(previous, incoming) { return [...new Map([...previous, ...incoming].map(item => [item.id, item])).values()] }
async function loadComments(reset = false) {
  if (!parseRequirementId(props.requirementId) || !parseRequirementId(props.projectId)) return
  const current = generation, sequence = ++commentsSequence, page = reset ? 1 : commentPage.value + 1
  commentsLoading.value = true; commentsError.value = ''
  try {
    const { data } = await getRequirementComments(props.requirementId, { project_id: props.projectId, page, per_page: 20 }, { silentError: true })
    if (current !== generation || sequence !== commentsSequence) return
    comments.value = mergeEntries(reset ? [] : comments.value, data.items || []); commentTotal.value = data.total; commentPage.value = page
  } catch (error) { if (current === generation && sequence === commentsSequence) commentsError.value = message(error, '评论加载失败') }
  finally { if (current === generation && sequence === commentsSequence) commentsLoading.value = false }
}
async function loadActivities(reset = false) {
  if (!parseRequirementId(props.requirementId) || !parseRequirementId(props.projectId)) return
  const current = generation, sequence = ++activitiesSequence, page = reset ? 1 : activityPage.value + 1
  activitiesLoading.value = true; activitiesError.value = ''
  try {
    const { data } = await getRequirementActivities(props.requirementId, { project_id: props.projectId, page, per_page: 20 }, { silentError: true })
    if (current !== generation || sequence !== activitiesSequence) return
    activities.value = mergeEntries(reset ? [] : activities.value, data.items || []); activityTotal.value = data.total; activityPage.value = page
  } catch (error) { if (current === generation && sequence === activitiesSequence) activitiesError.value = message(error, '活动记录加载失败') }
  finally { if (current === generation && sequence === activitiesSequence) activitiesLoading.value = false }
}
async function submit() {
  if (sending.value || !props.canComment || !draft.value.trim() || !parseRequirementId(props.requirementId)) return false
  const current = generation, content = draft.value.trim()
  if (sentContent !== content || !requestKey) { sentContent = content; requestKey = globalThis.crypto?.randomUUID?.() || `comment-${Date.now()}-${Math.random().toString(36).slice(2)}` }
  sending.value = true; sendError.value = ''
  try {
    await createRequirementComment(props.requirementId, { content, client_request_id: requestKey, project_id: props.projectId }, { silentError: true })
    if (current !== generation) return false
    draft.value = ''; requestKey = ''; sentContent = ''; await Promise.all([loadComments(true), loadActivities(true)]); return true
  } catch (error) { if (current === generation) sendError.value = message(error, '发送失败，内容已保留'); return false }
  finally { if (current === generation) sending.value = false }
}
function handleCommentKey(event) { if (event.key === 'Enter' && (event.ctrlKey || event.metaKey)) { event.preventDefault(); submit() } }
function discardDraft() { if (!sending.value) { draft.value = ''; sendError.value = ''; requestKey = ''; sentContent = '' } }
watch(() => [props.requirementId, props.projectId], () => { generation++; comments.value = []; activities.value = []; commentTotal.value = 0; activityTotal.value = 0; draft.value = ''; sendError.value = ''; requestKey = ''; sending.value = false; loadComments(true); loadActivities(true) }, { immediate: true })
watch(() => props.refreshKey, () => loadActivities(true))
onBeforeUnmount(() => { generation++ })
defineExpose({ isDirty, sending, submit, discardDraft, reload: () => Promise.all([loadComments(true), loadActivities(true)]) })
</script>
<style scoped>
.activity-section{margin-top:32px;border-top:1px solid var(--el-border-color-light);padding-top:12px}.comment-composer{margin-bottom:20px}.composer-actions{display:flex;justify-content:space-between;align-items:center;margin:8px 0;font-size:12px;color:var(--el-text-color-secondary)}.comment-item,.activity-item{padding:16px 0;border-bottom:1px solid var(--el-border-color-lighter)}.entry-heading{display:flex;align-items:center;gap:12px;font-size:13px}.entry-heading time{font-size:12px;color:var(--el-text-color-secondary)}.comment-content,.legacy-detail{white-space:pre-wrap;overflow-wrap:anywhere;font-size:14px;line-height:1.7;margin:8px 0 0}.activity-action{font-size:14px;margin:8px 0}.empty-copy{font-size:14px;color:var(--el-text-color-secondary)}.change-values{display:grid;grid-template-columns:1fr 1fr;gap:16px}.change-values>div{min-width:0;padding:12px;border-radius:6px;background:var(--el-fill-color-light)}.change-values>div>span{display:block;font-size:12px;color:var(--el-text-color-secondary);margin-bottom:8px}.change-values p{white-space:pre-wrap;overflow-wrap:anywhere;margin:0}.change-list{border:0}@media(max-width:640px){.change-values{grid-template-columns:1fr}}
</style>
