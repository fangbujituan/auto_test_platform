import { computed, getCurrentScope, onScopeDispose, reactive, ref, toRaw } from 'vue'
import { ElMessage } from 'element-plus'

/** Editable environment rows, with snapshots of the last successful request. */
export function useEnvironmentRows({ load, create, update, remove, fields, defaults = {}, validate, trailingBlank = false }) {
  const rows = ref([])
  const pendingDeletions = ref([])
  const loading = ref(false)
  const loadError = ref('')
  const batchSaving = ref(false)
  const snapshots = reactive(new WeakMap())
  let loadVersion = 0
  let draftSequence = 0
  let disposed = false
  const emptyValues = typeof defaults === 'function' ? defaults() : { ...defaults }

  const payloadFor = row => Object.fromEntries(fields.map(field => {
    const value = row[field]
    return [field, (field === 'name' || field === 'url') && typeof value === 'string' ? value.trim() : value]
  }))
  const snapshotFor = row => JSON.stringify(payloadFor(row))
  // Only new, untouched rows are placeholders. Clearing a persisted row is
  // still an edit and must go through the normal validation/save path.
  const isBlankRow = row => Boolean(trailingBlank && row._isNew && fields.every(field =>
    String(row[field] ?? '').trim() === String(emptyValues[field] ?? '').trim(),
  ))
  const isRowDirty = row => !isBlankRow(row) && (row._isNew || snapshotFor(row) !== snapshots.get(toRaw(row)))
  const rowCount = computed(() => rows.value.filter(row => !isBlankRow(row)).length)
  const deletionCount = computed(() => pendingDeletions.value.length)
  const pendingCount = computed(() => rows.value.filter(isRowDirty).length + deletionCount.value)
  const isDirty = computed(() => pendingCount.value > 0)
  const isSaving = computed(() => batchSaving.value || rows.value.some(row => row._saving || row._deleting))

  const makeDraft = () => ({
    ...emptyValues,
    id: null,
    _key: `draft-${++draftSequence}`,
    _isNew: true,
    _saving: false,
    _deleting: false,
  })

  function appendBlankRowIfNeeded() {
    if (trailingBlank && !isBlankRow(rows.value.at(-1) || {})) rows.value.push(makeDraft())
  }

  function ensureTrailingEmptyRow(editedRow) {
    if (disposed || loading.value || loadError.value || isSaving.value) return
    if (!trailingBlank) return
    const last = rows.value.at(-1)
    const keep = rows.value.includes(editedRow) && isBlankRow(editedRow)
      ? editedRow
      : last && isBlankRow(last) ? last : null
    // Keep the focused row when text is cleared. On blur, discard any extra
    // blank drafts without touching persisted rows or rebuilding input DOM.
    for (let index = rows.value.length - 1; index >= 0; index -= 1) {
      if (isBlankRow(rows.value[index]) && rows.value[index] !== keep) rows.value.splice(index, 1)
    }
    appendBlankRowIfNeeded()
  }

  if (getCurrentScope()) {
    onScopeDispose(() => {
      disposed = true
      loadVersion += 1
    })
  }

  async function loadRows() {
    if (disposed || isSaving.value || isDirty.value) return false
    const version = ++loadVersion
    loading.value = true
    loadError.value = ''
    try {
      const response = await load()
      if (disposed || version !== loadVersion) return false
      if (!Array.isArray(response.data)) throw new Error('Invalid environment rows')
      rows.value = response.data.map(item => {
        const row = { ...item, _key: `saved-${item.id}`, _isNew: false, _saving: false, _deleting: false }
        snapshots.set(row, snapshotFor(row))
        return row
      })
      appendBlankRowIfNeeded()
      return true
    } catch {
      if (!disposed && version === loadVersion) loadError.value = '加载失败，请重试'
      return false
    } finally {
      if (!disposed && version === loadVersion) loading.value = false
    }
  }

  function addRow() {
    if (disposed || loading.value || loadError.value || isSaving.value) return null
    rows.value.unshift(makeDraft())
    return rows.value[0]
  }

  function checkPayload(payload) {
    const error = validate?.(payload)
    if (error) ElMessage.warning(error)
    return !error
  }

  async function persistRow(row, payload, silent) {
    row._saving = true
    try {
      if (row._isNew) {
        const response = await create(payload)
        if (response.data?.id == null) throw new Error('Missing created row ID')
        row.id = response.data.id
        row._isNew = false
      } else {
        await update(row.id, payload)
      }
      // Do not overwrite edits made while this request was in flight.
      snapshots.set(toRaw(row), JSON.stringify(payload))
      if (!silent && !disposed) ElMessage.success('保存成功')
      return true
    } catch {
      // The shared request interceptor reports API errors; keep the draft intact.
      return false
    } finally {
      row._saving = false
    }
  }

  async function saveRow(row, { silent = false } = {}) {
    if (disposed || loading.value || loadError.value || isSaving.value || !rows.value.includes(row)) return false
    if (!isRowDirty(row)) return true
    const payload = payloadFor(row)
    if (!checkPayload(payload)) return false
    return persistRow(row, payload, silent)
  }

  function validateAll() {
    if (disposed || loading.value || loadError.value || isSaving.value) return false
    for (const row of rows.value) {
      if (isRowDirty(row) && !checkPayload(payloadFor(row))) return false
    }
    return true
  }

  async function saveAll() {
    // Shared with the manager's cross-panel preflight; no writes precede validation.
    if (!validateAll()) return false
    const pending = rows.value.filter(isRowDirty).map(row => ({ row, payload: payloadFor(row) }))
    batchSaving.value = true
    try {
      // Delete first so a new draft can reuse the name of a removed row.
      // Remove only confirmed successes from the queue; retries keep the rest.
      for (const row of [...pendingDeletions.value]) {
        if (disposed) return false
        try {
          await remove(row.id)
        } catch {
          return false
        }
        pendingDeletions.value.splice(pendingDeletions.value.indexOf(row), 1)
      }
      for (const { row, payload } of pending) {
        if (disposed) return false
        if (!await persistRow(row, payload, true)) return false
      }
      return true
    } finally {
      batchSaving.value = false
    }
  }

  async function deleteRow(row) {
    if (disposed || loading.value || loadError.value || isSaving.value || !rows.value.includes(row)) return false
    rows.value.splice(rows.value.indexOf(row), 1)
    if (!row._isNew) pendingDeletions.value.push(row)
    appendBlankRowIfNeeded()
    return true
  }

  return {
    rows, loading, loadError, isSaving, pendingCount, deletionCount, isDirty, rowCount,
    loadRows, addRow, saveRow, deleteRow, validateAll, saveAll, isRowDirty, isBlankRow, ensureTrailingEmptyRow,
  }
}
