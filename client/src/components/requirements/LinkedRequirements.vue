<template>
  <section class="linked-requirements" aria-label="关联需求" :aria-busy="loading">
    <div class="linked-heading"><h3>关联需求 <span v-if="!loading && !error">· {{ total }}</span></h3><el-button link type="primary" :loading="loading" @click="load(page)">刷新</el-button></div>
    <el-skeleton v-if="loading" :rows="3" animated />
    <el-alert v-else-if="error" :title="error" type="error" :closable="false" show-icon><el-button link @click="load(page)">重试</el-button></el-alert>
    <p v-else-if="!items.length" class="empty-copy">暂无关联需求</p>
    <ul v-else class="linked-list"><li v-for="item in items" :key="item.id"><button type="button" class="linked-title" @click="openRequirement(item)"><span>{{ item.req_number }}</span>{{ item.title }}</button><div class="linked-meta"><el-tag size="small" type="info">{{ item.status_label || item.status }}</el-tag><span>{{ item.priority_label || item.priority }}</span></div></li></ul>
    <el-pagination v-if="total > perPage" small layout="total, prev, pager, next" :total="total" :current-page="page" :page-size="perPage" :disabled="loading" @current-change="load" />
  </section>
</template>

<script setup>
import { onBeforeUnmount, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { getLinkedRequirements } from '../../api/requirementLinks'
import { parseRequirementId } from '../../utils/requirementWorkbench'

const props = defineProps({ kind: {type:String,required:true}, targetId: {type:[Number,String],required:true}, projectId: {type:[Number,String],required:true} })
const route = useRoute(), router = useRouter()
const items = ref([]), total = ref(0), page = ref(1), loading = ref(false), error = ref('')
const perPage = 20
let sequence = 0, controller, disposed = false
async function load(requestedPage = 1) {
  const current = ++sequence
  controller?.abort(); controller = null
  items.value = []; error.value = ''; loading.value = false
  if (disposed) return
  const projectId = parseRequirementId(props.projectId), targetId = parseRequirementId(props.targetId)
  if (!projectId || !targetId || !['managed','api','bugs'].includes(props.kind)) { total.value = 0; error.value = '关联对象地址无效'; return }
  const nextPage = Number.isInteger(requestedPage) && requestedPage > 0 ? requestedPage : 1
  controller = new AbortController(); loading.value = true
  try {
    const {data} = await getLinkedRequirements(props.kind,targetId,{project_id:projectId,page:nextPage,per_page:perPage},{signal:controller.signal,silentError:true})
    if (disposed || current !== sequence) return
    if (!Array.isArray(data?.items) || data.items.some(item => Number(item.project_id) !== projectId)) throw new Error('关联需求响应无效')
    total.value = data.total
    if (nextPage > 1 && nextPage > Math.max(1,data.pages)) { await load(Math.max(1,data.pages)); return }
    items.value = data.items; page.value = nextPage
  } catch (failure) { if (!disposed && current === sequence) { total.value = 0; error.value = failure.response?.data?.message || failure.message || '关联需求加载失败，请重试' } }
  finally { if (current === sequence) loading.value = false }
}
function openRequirement(item) {
  const projectId = parseRequirementId(props.projectId), id = parseRequirementId(item.id)
  if (!id || !projectId || Number(item.project_id) !== projectId) return
  const query = route.name === 'RequirementManagement' && Number(route.params.projectId) === projectId ? {...route.query} : {projectName:route.query.projectName}
  router.push({name:'RequirementManagement',params:{projectId},query:{...query,detail:String(id)}})
}
watch(() => [props.kind,props.targetId,props.projectId], () => { page.value = 1; total.value = 0; load(1) }, {immediate:true})
onBeforeUnmount(() => { disposed = true; sequence++; controller?.abort() })
defineExpose({reload:()=>load(page.value)})
</script>

<style scoped>
.linked-requirements{margin-top:24px;padding-top:20px;border-top:1px solid var(--el-border-color-light)}.linked-heading{display:flex;justify-content:space-between;align-items:center;margin-bottom:12px}.linked-heading h3{font-size:14px;font-weight:600;margin:0}.linked-heading h3 span,.empty-copy{color:var(--el-text-color-regular);font-weight:400;font-size:13px}.linked-list{list-style:none;padding:0;margin:0 0 12px}.linked-list li{padding:12px 0;border-bottom:1px solid var(--el-border-color-lighter);display:flex;align-items:center;justify-content:space-between;gap:12px}.linked-title{display:flex;flex-direction:column;gap:4px;text-align:left;border:0;background:none;color:var(--el-text-color-primary);font:inherit;font-size:14px;padding:0;cursor:pointer;overflow-wrap:anywhere;min-width:0}.linked-title:hover{color:var(--app-accent-text, var(--el-color-primary))}.linked-title:focus-visible{outline:2px solid var(--el-color-primary);outline-offset:3px}.linked-title>span{font-size:12px;color:var(--el-text-color-secondary)}.linked-meta{display:flex;gap:8px;align-items:center;flex-shrink:0;font-size:12px;color:var(--el-text-color-regular)}@media(max-width:640px){.linked-list li{align-items:flex-start;flex-direction:column}}
</style>
