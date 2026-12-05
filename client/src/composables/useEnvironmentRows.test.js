import { effectScope } from 'vue'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ElMessage } from 'element-plus'
import { useEnvironmentRows } from './useEnvironmentRows'

vi.mock('element-plus', () => ({
  ElMessage: { success: vi.fn(), warning: vi.fn() },
}))

function deferred() {
  let resolve, reject
  const promise = new Promise((resolvePromise, rejectPromise) => { resolve = resolvePromise; reject = rejectPromise })
  return { promise, resolve, reject }
}

function setup(overrides = {}) {
  const api = {
    load: vi.fn().mockResolvedValue({ data: [{ id: 1, name: 'region', value: 'cn' }, { id: 2, name: 'stage', value: 'dev' }] }),
    create: vi.fn().mockResolvedValue({ data: { id: 3 } }),
    update: vi.fn().mockResolvedValue({ data: {} }),
    remove: vi.fn().mockResolvedValue({ data: {} }),
    fields: ['name', 'value'],
    defaults: { name: '', value: '' },
    validate: payload => payload.name ? '' : '变量名不能为空',
    ...overrides,
  }
  return { api, editor: useEnvironmentRows(api) }
}

beforeEach(() => {
  vi.clearAllMocks()
})

describe('environment row drafts', () => {
  it('tracks modifications and reversions, and creates trimmed names without leaking UI metadata', async () => {
    const { api, editor } = setup()
    await editor.loadRows()
    expect(editor.isDirty.value).toBe(false)
    editor.rows.value[0].value = 'us'
    expect(editor.pendingCount.value).toBe(1)
    editor.rows.value[0].value = 'cn'
    expect(editor.isDirty.value).toBe(false)
    const added = editor.addRow()
    const draftKey = added._key
    added.name = '  base_url  '
    added.value = 'https://example.test'
    expect(await editor.saveRow(added)).toBe(true)
    expect(api.create).toHaveBeenCalledWith({ name: 'base_url', value: 'https://example.test' })
    expect(added.id).toBe(3)
    expect(added._isNew).toBe(false)
    expect(added._key).toBe(draftKey)
    expect(editor.isDirty.value).toBe(false)
  })

  it('preserves failed drafts and never reports success for a rejected write', async () => {
    const { api, editor } = setup({ update: vi.fn().mockRejectedValue(new Error('request failed')) })
    await editor.loadRows()
    editor.rows.value[0].value = 'us'
    expect(await editor.saveAll()).toBe(false)
    expect(editor.rows.value[0].value).toBe('us')
    expect(editor.isDirty.value).toBe(true)
    expect(editor.isSaving.value).toBe(false)
    expect(api.update).toHaveBeenCalledTimes(1)
    expect(ElMessage.success).not.toHaveBeenCalled()
  })

  it('reactively clears the pending count when an existing row is saved', async () => {
    const { editor } = setup()
    await editor.loadRows()
    editor.rows.value[0].value = 'us'
    expect(editor.pendingCount.value).toBe(1)
    expect(editor.isDirty.value).toBe(true)
    expect(await editor.saveRow(editor.rows.value[0])).toBe(true)
    expect(editor.pendingCount.value).toBe(0)
    expect(editor.isDirty.value).toBe(false)
  })

  it('validates all pending rows before saving any of them', async () => {
    const { api, editor } = setup()
    await editor.loadRows()
    editor.rows.value[0].value = 'us'
    editor.addRow()
    expect(await editor.saveAll()).toBe(false)
    expect(api.update).not.toHaveBeenCalled()
    expect(api.create).not.toHaveBeenCalled()
    expect(editor.pendingCount.value).toBe(2)
    expect(ElMessage.warning).toHaveBeenCalledWith('变量名不能为空')
  })

  it('blocks duplicate saves and keeps edits made during a request dirty', async () => {
    const request = deferred()
    const { api, editor } = setup({ update: vi.fn(() => request.promise) })
    await editor.loadRows()
    const row = editor.rows.value[0]
    row.value = 'us'
    const saving = editor.saveRow(row)
    expect(editor.isSaving.value).toBe(true)
    expect(await editor.saveRow(row)).toBe(false)
    expect(await editor.saveAll()).toBe(false)
    expect(await editor.deleteRow(row)).toBe(false)
    row.value = 'jp'
    request.resolve({ data: {} })
    expect(await saving).toBe(true)
    expect(api.update).toHaveBeenCalledTimes(1)
    expect(api.update).toHaveBeenCalledWith(1, { name: 'region', value: 'us' })
    expect(row.value).toBe('jp')
    expect(editor.isRowDirty(row)).toBe(true)
    row.value = 'us'
    expect(editor.isRowDirty(row)).toBe(false)
  })

  it('saves a batch once and only marks completed rows clean when a later write fails', async () => {
    const first = deferred()
    const { api, editor } = setup({ update: vi.fn().mockImplementationOnce(() => first.promise).mockRejectedValueOnce(new Error('failed')) })
    await editor.loadRows()
    editor.rows.value.forEach(row => { row.value = 'changed' })
    const saving = editor.saveAll()
    expect(await editor.saveAll()).toBe(false)
    first.resolve({ data: {} })
    expect(await saving).toBe(false)
    expect(api.update).toHaveBeenCalledTimes(2)
    expect(editor.isRowDirty(editor.rows.value[0])).toBe(false)
    expect(editor.isRowDirty(editor.rows.value[1])).toBe(true)
  })

  it('stages the actual filtered row without a request and submits its deletion only on save', async () => {
    const { api, editor } = setup()
    await editor.loadRows()
    const filtered = editor.rows.value.filter(row => row.name === 'stage')
    expect(await editor.deleteRow(filtered[0])).toBe(true)
    expect(await editor.deleteRow(filtered[0])).toBe(false)
    expect(editor.rows.value.map(row => row.id)).toEqual([1])
    expect(editor.rowCount.value).toBe(1)
    expect(editor.pendingCount.value).toBe(1)
    expect(editor.deletionCount.value).toBe(1)
    expect(editor.isDirty.value).toBe(true)
    expect(api.remove).not.toHaveBeenCalled()
    expect(ElMessage.success).not.toHaveBeenCalled()
    expect(await editor.saveAll()).toBe(true)
    expect(api.remove).toHaveBeenCalledExactlyOnceWith(2)
    expect(editor.pendingCount.value).toBe(0)
    expect(editor.deletionCount.value).toBe(0)
    expect(editor.isDirty.value).toBe(false)
    expect(ElMessage.success).not.toHaveBeenCalled()
  })

  it('discards new drafts without queuing a deletion or changing the database', async () => {
    const { api, editor } = setup()
    await editor.loadRows()
    const added = editor.addRow()
    added.name = 'temporary'
    expect(await editor.deleteRow(added)).toBe(true)
    expect(editor.deletionCount.value).toBe(0)
    expect(editor.pendingCount.value).toBe(0)
    expect(await editor.saveAll()).toBe(true)
    expect(api.remove).not.toHaveBeenCalled()
    expect(api.create).not.toHaveBeenCalled()
    expect(editor.rows.value).toHaveLength(2)
    expect(editor.isSaving.value).toBe(false)
  })

  it('exposes failed loads, supports retry, and refuses to reload over an edited draft', async () => {
    const { api, editor } = setup()
    api.load.mockRejectedValueOnce(new Error('load failed'))
    expect(await editor.loadRows()).toBe(false)
    expect(editor.loadError.value).toBeTruthy()
    expect(editor.addRow()).toBeNull()
    expect(await editor.saveAll()).toBe(false)
    expect(await editor.loadRows()).toBe(true)
    expect(editor.loadError.value).toBe('')
    editor.rows.value[0].value = 'draft'
    expect(await editor.loadRows()).toBe(false)
    expect(editor.rows.value[0].value).toBe('draft')
    expect(api.load).toHaveBeenCalledTimes(2)
  })

  it('ignores stale loads and responses after disposal', async () => {
    const older = deferred(), newer = deferred()
    const scope = effectScope()
    const { editor } = scope.run(() => setup({ load: vi.fn().mockReturnValueOnce(older.promise).mockReturnValueOnce(newer.promise) }))
    const oldLoad = editor.loadRows()
    const newLoad = editor.loadRows()
    newer.resolve({ data: [{ id: 2, name: 'latest', value: '' }] })
    await newLoad
    older.resolve({ data: [{ id: 1, name: 'stale', value: '' }] })
    expect(await oldLoad).toBe(false)
    expect(editor.rows.value[0].name).toBe('latest')
    scope.stop()
    expect(await editor.loadRows()).toBe(false)
    expect(editor.addRow()).toBeNull()
  })
})

describe('synchronous panel preflight', () => {
  it('accepts valid pending deletions and edits without writing or changing draft state', async () => {
    const { api, editor } = setup({ trailingBlank: true })
    await editor.loadRows()
    await editor.deleteRow(editor.rows.value[0])
    editor.rows.value[0].value = 'prod'
    const draft = editor.rows.value.at(-1)
    draft.name = 'region'
    draft.value = 'us'
    editor.ensureTrailingEmptyRow(draft)
    const keys = editor.rows.value.map(row => row._key)
    expect(editor.validateAll()).toBe(true)
    expect(editor.pendingCount.value).toBe(3)
    expect(editor.deletionCount.value).toBe(1)
    expect(editor.rows.value.map(row => row._key)).toEqual(keys)
    expect(api.remove).not.toHaveBeenCalled()
    expect(api.create).not.toHaveBeenCalled()
    expect(api.update).not.toHaveBeenCalled()
    expect(ElMessage.success).not.toHaveBeenCalled()
  })

  it('rejects an invalid draft with the existing warning while retaining every pending change', async () => {
    const { api, editor } = setup()
    await editor.loadRows()
    await editor.deleteRow(editor.rows.value[0])
    const draft = editor.addRow()
    draft.value = 'value without a name'
    expect(editor.validateAll()).toBe(false)
    expect(ElMessage.warning).toHaveBeenCalledExactlyOnceWith('变量名不能为空')
    expect(editor.pendingCount.value).toBe(2)
    expect(editor.deletionCount.value).toBe(1)
    draft.name = 'region'
    expect(editor.validateAll()).toBe(true)
    expect(editor.pendingCount.value).toBe(2)
    expect(api.remove).not.toHaveBeenCalled()
    expect(api.create).not.toHaveBeenCalled()
    expect(api.update).not.toHaveBeenCalled()
  })

  it('rejects loading, load-error, saving, and disposed editors synchronously', async () => {
    const loadRequest = deferred()
    const updateRequest = deferred()
    const scope = effectScope()
    const { editor } = scope.run(() => setup({
      load: vi.fn().mockReturnValueOnce(loadRequest.promise).mockResolvedValue({ data: [{ id: 1, name: 'region', value: 'cn' }] }),
      update: vi.fn(() => updateRequest.promise),
    }))
    const loading = editor.loadRows()
    expect(editor.validateAll()).toBe(false)
    loadRequest.reject(new Error('load failed'))
    await loading
    expect(editor.validateAll()).toBe(false)
    await editor.loadRows()
    expect(editor.validateAll()).toBe(true)
    editor.rows.value[0].value = 'us'
    const saving = editor.saveAll()
    expect(editor.validateAll()).toBe(false)
    updateRequest.resolve({})
    await saving
    expect(editor.validateAll()).toBe(true)
    scope.stop()
    expect(editor.validateAll()).toBe(false)
  })
})

describe('staged deletion batches', () => {
  it('counts a deleted edited row once and removes it before recreating the same name', async () => {
    const writes = []
    const { api, editor } = setup({
      remove: vi.fn(async id => { writes.push(['remove', id]) }),
      create: vi.fn(async payload => { writes.push(['create', payload.name]); return { data: { id: 3 } } }),
      update: vi.fn(async id => { writes.push(['update', id]) }),
    })
    await editor.loadRows()
    editor.rows.value[0].value = 'edited-before-delete'
    expect(await editor.deleteRow(editor.rows.value[0])).toBe(true)
    expect(editor.pendingCount.value).toBe(1)
    editor.rows.value[0].value = 'prod'
    const replacement = editor.addRow()
    replacement.name = 'region'
    replacement.value = 'us'
    expect(editor.pendingCount.value).toBe(3)
    expect(writes).toEqual([])
    expect(await editor.saveAll()).toBe(true)
    expect(writes).toEqual([['remove', 1], ['create', 'region'], ['update', 2]])
    expect(api.update).toHaveBeenCalledExactlyOnceWith(2, { name: 'stage', value: 'prod' })
    expect(editor.pendingCount.value).toBe(0)
    expect(editor.deletionCount.value).toBe(0)
    expect(editor.rowCount.value).toBe(2)
  })

  it('validates unfinished drafts before any deletion, creation, or update is sent', async () => {
    const { api, editor } = setup()
    await editor.loadRows()
    await editor.deleteRow(editor.rows.value[0])
    editor.rows.value[0].value = 'prod'
    editor.addRow().value = 'missing name'
    expect(await editor.saveAll()).toBe(false)
    expect(api.remove).not.toHaveBeenCalled()
    expect(api.create).not.toHaveBeenCalled()
    expect(api.update).not.toHaveBeenCalled()
    expect(editor.pendingCount.value).toBe(3)
    expect(editor.deletionCount.value).toBe(1)
    expect(await editor.loadRows()).toBe(false)
    expect(api.load).toHaveBeenCalledTimes(1)
  })

  it('retains failed and unsent deletions for retry without repeating successful deletions', async () => {
    const { api, editor } = setup({
      load: vi.fn().mockResolvedValue({ data: [
        { id: 1, name: 'one', value: '' }, { id: 2, name: 'two', value: '' }, { id: 3, name: 'three', value: '' },
      ] }),
      remove: vi.fn().mockResolvedValueOnce({}).mockRejectedValueOnce(new Error('delete failed')).mockResolvedValue({}),
    })
    await editor.loadRows()
    for (const row of [...editor.rows.value]) await editor.deleteRow(row)
    expect(api.remove).not.toHaveBeenCalled()
    expect(editor.deletionCount.value).toBe(3)
    expect(await editor.saveAll()).toBe(false)
    expect(api.remove.mock.calls).toEqual([[1], [2]])
    expect(editor.deletionCount.value).toBe(2)
    expect(editor.pendingCount.value).toBe(2)
    expect(editor.rowCount.value).toBe(0)
    expect(editor.isSaving.value).toBe(false)
    expect(await editor.saveAll()).toBe(true)
    expect(api.remove.mock.calls).toEqual([[1], [2], [2], [3]])
    expect(editor.deletionCount.value).toBe(0)
    expect(editor.isDirty.value).toBe(false)
    expect(ElMessage.success).not.toHaveBeenCalled()
  })

  it('does not repeat completed deletions when a later update fails and is retried', async () => {
    const { api, editor } = setup({ update: vi.fn().mockRejectedValueOnce(new Error('update failed')).mockResolvedValue({}) })
    await editor.loadRows()
    await editor.deleteRow(editor.rows.value[0])
    editor.rows.value[0].value = 'prod'
    expect(await editor.saveAll()).toBe(false)
    expect(editor.deletionCount.value).toBe(0)
    expect(editor.pendingCount.value).toBe(1)
    expect(editor.rows.value[0].value).toBe('prod')
    expect(await editor.saveAll()).toBe(true)
    expect(api.remove).toHaveBeenCalledExactlyOnceWith(1)
    expect(api.update).toHaveBeenCalledTimes(2)
    expect(editor.isDirty.value).toBe(false)
  })

  it('blocks duplicate saves and further row changes while submitting a deletion', async () => {
    const request = deferred()
    const { api, editor } = setup({ remove: vi.fn(() => request.promise) })
    await editor.loadRows()
    await editor.deleteRow(editor.rows.value[0])
    const saving = editor.saveAll()
    expect(editor.isSaving.value).toBe(true)
    expect(await editor.saveAll()).toBe(false)
    expect(await editor.deleteRow(editor.rows.value[0])).toBe(false)
    expect(editor.addRow()).toBeNull()
    request.resolve({})
    expect(await saving).toBe(true)
    expect(api.remove).toHaveBeenCalledTimes(1)
    expect(editor.isSaving.value).toBe(false)
  })

  it('does not persist staged deletions or edits when the editor is disposed without saving', async () => {
    const scope = effectScope()
    const { api, editor } = scope.run(() => setup())
    await editor.loadRows()
    await editor.deleteRow(editor.rows.value[0])
    editor.rows.value[0].value = 'unsaved edit'
    editor.addRow().name = 'unsaved new row'
    scope.stop()
    expect(await editor.saveAll()).toBe(false)
    expect(api.remove).not.toHaveBeenCalled()
    expect(api.create).not.toHaveBeenCalled()
    expect(api.update).not.toHaveBeenCalled()
    expect(ElMessage.success).not.toHaveBeenCalled()
  })

  it('does not start further batch requests after disposal during an in-flight deletion', async () => {
    const request = deferred()
    const scope = effectScope()
    const { api, editor } = scope.run(() => setup({ remove: vi.fn(() => request.promise) }))
    await editor.loadRows()
    for (const row of [...editor.rows.value]) await editor.deleteRow(row)
    editor.addRow().name = 'unsaved new row'
    const saving = editor.saveAll()
    scope.stop()
    request.resolve({})
    expect(await saving).toBe(false)
    expect(api.remove).toHaveBeenCalledExactlyOnceWith(1)
    expect(api.create).not.toHaveBeenCalled()
  })
})

describe('trailing blank row entry', () => {
  it('appends one blank input row after loading and excludes it from counts and writes', async () => {
    const { api, editor } = setup({ trailingBlank: true })
    await editor.loadRows()
    expect(editor.rows.value).toHaveLength(3)
    const placeholder = editor.rows.value.at(-1)
    expect(editor.isBlankRow(placeholder)).toBe(true)
    expect(editor.isRowDirty(placeholder)).toBe(false)
    expect(editor.rowCount.value).toBe(2)
    expect(editor.pendingCount.value).toBe(0)
    editor.ensureTrailingEmptyRow()
    editor.ensureTrailingEmptyRow()
    expect(editor.rows.value).toHaveLength(3)
    expect(editor.rows.value.at(-1)).toBe(placeholder)
    expect(await editor.saveAll()).toBe(true)
    expect(api.create).not.toHaveBeenCalled()
    expect(api.update).not.toHaveBeenCalled()
  })

  it('keeps the draft object and key stable as typing opens the next blank row', async () => {
    const { api, editor } = setup({ trailingBlank: true, load: vi.fn().mockResolvedValue({ data: [] }) })
    await editor.loadRows()
    const draft = editor.rows.value[0]
    const key = draft._key
    draft.name = 'region'
    editor.ensureTrailingEmptyRow(draft)
    const nextBlank = editor.rows.value.at(-1)
    expect(editor.rows.value).toHaveLength(2)
    draft.name = ' region_code '
    draft.value = 'cn'
    editor.ensureTrailingEmptyRow(draft)
    expect(editor.rows.value[0]).toBe(draft)
    expect(draft._key).toBe(key)
    expect(editor.rows.value.at(-1)).toBe(nextBlank)
    expect(new Set(editor.rows.value.map(row => row._key)).size).toBe(2)
    expect(editor.rowCount.value).toBe(1)
    expect(editor.pendingCount.value).toBe(1)
    expect(await editor.saveAll()).toBe(true)
    expect(api.create).toHaveBeenCalledExactlyOnceWith({ name: 'region_code', value: 'cn' })
    expect(draft._key).toBe(key)
    expect(editor.rowCount.value).toBe(1)
    expect(editor.pendingCount.value).toBe(0)
    expect(editor.isBlankRow(editor.rows.value.at(-1))).toBe(true)
  })

  it('ignores whitespace-only drafts but validates a value entered without a name before any batch writes', async () => {
    const { api, editor } = setup({ trailingBlank: true })
    await editor.loadRows()
    const blank = editor.rows.value.at(-1)
    blank.name = '  '
    blank.value = '\n '
    editor.ensureTrailingEmptyRow(blank)
    expect(editor.rows.value).toHaveLength(3)
    expect(editor.pendingCount.value).toBe(0)
    expect(editor.rowCount.value).toBe(2)
    editor.rows.value[0].value = 'changed'
    blank.value = 'value without a name'
    editor.ensureTrailingEmptyRow(blank)
    expect(editor.pendingCount.value).toBe(2)
    expect(editor.rowCount.value).toBe(3)
    expect(await editor.saveAll()).toBe(false)
    expect(api.update).not.toHaveBeenCalled()
    expect(api.create).not.toHaveBeenCalled()
    expect(ElMessage.warning).toHaveBeenCalledWith('变量名不能为空')
  })

  it('uses prefix URL defaults as the blank baseline and saves only a populated URL', async () => {
    const { api, editor } = setup({
      trailingBlank: true,
      load: vi.fn().mockResolvedValue({ data: [] }),
      fields: ['module', 'service', 'url'],
      defaults: () => ({ module: '默认模块', service: '默认服务', url: '' }),
      validate: payload => payload.url ? '' : '前置 URL 不能为空',
    })
    await editor.loadRows()
    const row = editor.rows.value[0]
    expect(row.module).toBe('默认模块')
    expect(row.service).toBe('默认服务')
    expect(editor.isBlankRow(row)).toBe(true)
    expect(editor.isDirty.value).toBe(false)
    expect(editor.rowCount.value).toBe(0)
    expect(await editor.saveAll()).toBe(true)
    expect(api.create).not.toHaveBeenCalled()
    row.service = 'billing'
    editor.ensureTrailingEmptyRow(row)
    expect(editor.isBlankRow(row)).toBe(false)
    expect(editor.pendingCount.value).toBe(1)
    expect(await editor.saveAll()).toBe(false)
    expect(api.create).not.toHaveBeenCalled()
    row.url = ' https://example.test '
    editor.ensureTrailingEmptyRow(row)
    expect(await editor.saveAll()).toBe(true)
    expect(api.create).toHaveBeenCalledExactlyOnceWith({ module: '默认模块', service: 'billing', url: 'https://example.test' })
    expect(editor.rowCount.value).toBe(1)
    expect(editor.rows.value).toHaveLength(2)
  })

  it('never treats persisted empty or cleared rows as disposable placeholders', async () => {
    const { api, editor } = setup({ trailingBlank: true, load: vi.fn().mockResolvedValue({ data: [
      { id: 1, name: '', value: '' }, { id: 2, name: 'region', value: 'cn' },
    ] }) })
    await editor.loadRows()
    expect(editor.isBlankRow(editor.rows.value[0])).toBe(false)
    expect(editor.rowCount.value).toBe(2)
    const existing = editor.rows.value[1]
    existing.name = ''
    existing.value = ''
    editor.ensureTrailingEmptyRow(existing)
    expect(editor.isBlankRow(existing)).toBe(false)
    expect(editor.isRowDirty(existing)).toBe(true)
    expect(editor.pendingCount.value).toBe(1)
    expect(editor.rowCount.value).toBe(2)
    expect(await editor.saveAll()).toBe(false)
    expect(api.update).not.toHaveBeenCalled()
    expect(editor.rows.value).toHaveLength(3)
  })

  it('preserves a trailing input after deleting the last saved row or the last new draft', async () => {
    const { api, editor } = setup({ trailingBlank: true, load: vi.fn().mockResolvedValue({ data: [{ id: 1, name: 'region', value: 'cn' }] }) })
    await editor.loadRows()
    const tail = editor.rows.value.at(-1)
    expect(await editor.deleteRow(editor.rows.value[0])).toBe(true)
    expect(api.remove).not.toHaveBeenCalled()
    expect(editor.deletionCount.value).toBe(1)
    expect(editor.rows.value).toHaveLength(1)
    expect(editor.rows.value[0]).toBe(tail)
    expect(editor.rowCount.value).toBe(0)
    tail.name = 'draft'
    editor.ensureTrailingEmptyRow(tail)
    expect(await editor.deleteRow(tail)).toBe(true)
    expect(api.remove).not.toHaveBeenCalled()
    expect(editor.rows.value).toHaveLength(1)
    expect(editor.isBlankRow(editor.rows.value[0])).toBe(true)
    expect(editor.isDirty.value).toBe(true)
    expect(editor.pendingCount.value).toBe(1)
    expect(await editor.saveAll()).toBe(true)
    expect(api.remove).toHaveBeenCalledExactlyOnceWith(1)
    expect(editor.isDirty.value).toBe(false)
  })

  it('does not offer an editable placeholder while loading or after failure, then adds one on retry', async () => {
    const request = deferred()
    const { api, editor } = setup({ trailingBlank: true, load: vi.fn().mockReturnValueOnce(request.promise).mockResolvedValue({ data: [] }) })
    const loading = editor.loadRows()
    editor.ensureTrailingEmptyRow()
    expect(editor.rows.value).toHaveLength(0)
    request.reject(new Error('load failed'))
    expect(await loading).toBe(false)
    editor.ensureTrailingEmptyRow()
    expect(editor.rows.value).toHaveLength(0)
    expect(editor.loadError.value).toBeTruthy()
    expect(await editor.loadRows()).toBe(true)
    expect(api.load).toHaveBeenCalledTimes(2)
    expect(editor.rows.value).toHaveLength(1)
    expect(editor.isBlankRow(editor.rows.value[0])).toBe(true)
    expect(editor.rowCount.value).toBe(0)
  })

  it('does not accumulate blank rows or replace the focused draft when repeatedly typing and clearing it', async () => {
    const { api, editor } = setup({ trailingBlank: true, load: vi.fn().mockResolvedValue({ data: [] }) })
    await editor.loadRows()
    const focused = editor.rows.value[0]
    const key = focused._key
    for (const name of ['region', 'stage', 'base_url']) {
      focused.name = name
      editor.ensureTrailingEmptyRow(focused)
      expect(editor.rows.value).toHaveLength(2)
      expect(editor.rows.value[0]).toBe(focused)
      expect(editor.rowCount.value).toBe(1)
      focused.name = ''
      editor.ensureTrailingEmptyRow(focused)
      expect(editor.rows.value).toHaveLength(1)
      expect(editor.rows.value[0]).toBe(focused)
      expect(focused._key).toBe(key)
      expect(editor.rowCount.value).toBe(0)
      expect(editor.pendingCount.value).toBe(0)
    }
    editor.ensureTrailingEmptyRow()
    expect(editor.rows.value[0]).toBe(focused)
    expect(await editor.saveAll()).toBe(true)
    expect(api.create).not.toHaveBeenCalled()
  })

  it('retains a cleared middle draft while focused and removes it on blur without touching other rows', async () => {
    const { api, editor } = setup({ trailingBlank: true, load: vi.fn().mockResolvedValue({ data: [] }) })
    await editor.loadRows()
    const drafts = []
    for (const name of ['first', 'middle', 'last']) {
      const row = editor.rows.value.at(-1)
      row.name = name
      row.value = name === 'middle' ? '' : `${name}-value`
      editor.ensureTrailingEmptyRow(row)
      drafts.push(row)
    }
    const [first, middle, last] = drafts
    middle.name = ''
    editor.ensureTrailingEmptyRow(middle)
    expect(editor.rows.value).toHaveLength(4)
    expect(editor.rows.value[1]).toBe(middle)
    expect(editor.rows.value.filter(editor.isBlankRow)).toHaveLength(2)
    expect(editor.pendingCount.value).toBe(2)
    const tail = editor.rows.value.at(-1)
    editor.ensureTrailingEmptyRow()
    expect(editor.rows.value).toHaveLength(3)
    expect(editor.rows.value[0]).toBe(first)
    expect(editor.rows.value[1]).toBe(last)
    expect(editor.rows.value[2]).toBe(tail)
    expect(editor.rows.value.includes(middle)).toBe(false)
    expect(editor.rowCount.value).toBe(2)
    expect(await editor.saveAll()).toBe(true)
    expect(api.create).toHaveBeenCalledTimes(2)
    expect(api.create).toHaveBeenNthCalledWith(1, { name: 'first', value: 'first-value' })
    expect(api.create).toHaveBeenNthCalledWith(2, { name: 'last', value: 'last-value' })
  })
})

