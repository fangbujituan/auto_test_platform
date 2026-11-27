import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { getDashboardOverview } from '../api/dashboard'

export function useDashboard() {
  const days = ref(30)
  const projectId = ref('')
  const autoRefresh = ref(true)
  const snapshot = ref(null)
  const projects = ref([])
  const loading = ref(false)
  const error = ref('')
  const updatedAt = ref(null)
  const stale = computed(() => Boolean(error.value && snapshot.value))
  let controller
  let timer
  let disposed = false

  async function refresh({ clear = false } = {}) {
    controller?.abort()
    const activeController = new AbortController()
    controller = activeController
    if (clear) {
      snapshot.value = null
      updatedAt.value = null
    }
    loading.value = true
    error.value = ''
    try {
      const params = { days: days.value }
      if (projectId.value) params.project_id = projectId.value
      const response = await getDashboardOverview(
        params,
        activeController.signal,
      )
      if (disposed || activeController !== controller) return
      if (!response.data || response.code !== 0)
        throw new Error(response.message || '指标数据不可用')
      snapshot.value = response.data
      projects.value = response.data.projects || []
      updatedAt.value = response.data.updated_at
    } catch (cause) {
      if (
        disposed ||
        activeController !== controller ||
        activeController.signal.aborted
      )
        return
      error.value =
        cause.response?.data?.message || cause.message || '连接失败，请稍后重试'
    } finally {
      if (!disposed && activeController === controller) loading.value = false
    }
  }

  function onVisible() {
    if (!document.hidden && autoRefresh.value && !loading.value) refresh()
  }
  watch([days, projectId], () => refresh({ clear: true }))
  onMounted(() => {
    refresh()
    timer = window.setInterval(() => {
      if (autoRefresh.value && !document.hidden && !loading.value) refresh()
    }, 60_000)
    document.addEventListener('visibilitychange', onVisible)
  })
  onBeforeUnmount(() => {
    disposed = true
    controller?.abort()
    window.clearInterval(timer)
    document.removeEventListener('visibilitychange', onVisible)
  })
  return {
    days,
    projectId,
    autoRefresh,
    snapshot,
    projects,
    loading,
    error,
    updatedAt,
    stale,
    refresh,
  }
}
