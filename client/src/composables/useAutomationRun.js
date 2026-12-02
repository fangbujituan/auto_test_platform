import { ref, onUnmounted } from 'vue'
import { getActiveAutomationRuns, cancelAutomation } from '../api/automation'
import { submissionFor, waitForEngineResult } from '../api/apiEngine'

// Each task selection owns a generation. Late requests from previous selections
// cannot mutate the visible run or start another watcher.
export function useAutomationRun(onError = () => {}) {
  const activeRun = ref(null)
  let generation = 0
  let controller = null
  let selectedTask = null
  function reset(taskId = null) {
    generation += 1
    controller?.abort()
    controller = null
    selectedTask = taskId
    activeRun.value = null
  }
  async function watchRun(runId, taskId) {
    if (selectedTask !== taskId) return
    controller?.abort()
    const own = new AbortController()
    controller = own
    const version = generation
    try {
      const result = await waitForEngineResult(runId, {
        signal: own.signal,
        onUpdate: run => {
          if (!own.signal.aborted && version === generation) activeRun.value = run
        }
      })
      if (result && !own.signal.aborted && version === generation) {
        activeRun.value = result.data
        submissionFor(`automation:${taskId}`).clear()
      }
    } catch (error) {
      if (!own.signal.aborted && version === generation) onError(error)
    }
  }
  async function restore(projectId, taskId) {
    reset(taskId)
    const version = generation
    try {
      const response = await getActiveAutomationRuns(projectId, taskId)
      if (version !== generation) return
      const run = response.data?.[0]
      activeRun.value = run || null
      const runId = run?.run_id || submissionFor(`automation:${taskId}`).run_id
      if (runId) void watchRun(runId, taskId)
    } catch (error) {
      if (version === generation) onError(error)
    }
  }
  async function cancel(run) {
    const taskId = run.task_id || selectedTask
    const version = generation
    const response = await cancelAutomation(taskId, run.run_id)
    if (version !== generation || taskId !== selectedTask) return
    activeRun.value = response.data
    void watchRun(run.run_id, taskId)
  }
  onUnmounted(() => reset())
  return { activeRun, watchRun, restore, reset, cancel }
}
