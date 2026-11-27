import { ref } from 'vue'
import { skillEvaluationDemo } from '../fixtures/skillEvaluationDemo.js'
import { authState } from './auth'

const stores = new Map()
const storagePrefix = 'atp_skill_evaluations_v1:'

function createDemoEvaluation() {
  return {
    id: 'skill-evaluation-1',
    name: 'Skill 验证',
    objectType: 'Skill',
    objectValue: skillEvaluationDemo.skillName,
    version: skillEvaluationDemo.version,
    status: 'running',
    createdBy: '—',
    createdAt: null,
    isDemo: true,
    stages: JSON.parse(JSON.stringify(skillEvaluationDemo.stages))
  }
}

function createStore(storage, storageKey, initialError = null) {
  const evaluations = ref([])
  const loadError = ref(initialError)
  let deletedIds = []

  if (!initialError) {
    try {
      const saved = storage?.getItem(storageKey)
      if (saved != null) {
        const parsed = JSON.parse(saved)
        if (
          parsed?.version !== 1 ||
          !Array.isArray(parsed.deletedIds) ||
          !parsed.deletedIds.every(id => typeof id === 'string')
        ) {
          throw new Error('无效的本地测评记录')
        }
        deletedIds = parsed.deletedIds
      }

      const demo = createDemoEvaluation()
      evaluations.value = deletedIds.includes(demo.id) ? [] : [demo]
    } catch (cause) {
      loadError.value = new Error('读取本地测评记录失败，请检查浏览器存储后刷新页面。', { cause })
    }
  }

  function getEvaluation(id) {
    return evaluations.value.find(evaluation => evaluation.id === id)
  }

  function removeEvaluation(id) {
    if (!getEvaluation(id)) return false
    if (!storage) {
      throw new Error('当前环境不支持本地存储，测评记录未删除。')
    }

    // 当前只有只读示例数据，因此仅保存已删除的记录 ID。
    const nextDeletedIds = [...new Set([...deletedIds, id])]
    try {
      storage.setItem(storageKey, JSON.stringify({ version: 1, deletedIds: nextDeletedIds }))
    } catch (cause) {
      throw new Error('保存本地测评记录失败，测评记录未删除。', { cause })
    }

    deletedIds = nextDeletedIds
    evaluations.value = evaluations.value.filter(evaluation => evaluation.id !== id)
    return true
  }

  return { evaluations, loadError, getEvaluation, removeEvaluation }
}

export function useSkillEvaluations() {
  // 服务端或 Node 环境不共享跨请求状态，也不尝试访问浏览器存储。
  if (typeof window === 'undefined') return createStore(null, null)

  try {
    const storage = window.localStorage
    const storageKey = `${storagePrefix}${encodeURIComponent(authState.user?.id || 'anonymous')}`

    if (!stores.has(storageKey)) {
      stores.set(storageKey, createStore(storage, storageKey))
    }
    return stores.get(storageKey)
  } catch (cause) {
    return createStore(null, null, new Error('无法读取浏览器存储，暂时无法加载本地测评记录。', { cause }))
  }
}
