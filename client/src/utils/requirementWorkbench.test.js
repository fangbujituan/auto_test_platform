import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  defaultRequirementPreferences,
  defaultRequirementState,
  getRecentRequirements,
  getRequirementPreferences,
  parseRequirementQuery,
  recordRecentRequirement,
  removeRecentRequirement,
  saveRequirementPreferences,
  toRequirementParams,
  toRequirementQuery,
  safeRequirementListReturn, saveRequirementListSession, getRequirementListSession, requirementViewConfig, requirementViewSignature, getRequirementDrafts, saveRequirementDraft, deleteRequirementDraft,
} from './requirementWorkbench'

describe('requirement query state', () => {
  it('normalizes invalid values without allowing unsupported filters or pagination', () => {
    expect(parseRequirementQuery({
      scope: 'team', keyword: '  payment  ',
      statuses: ['draft,testing', 'draft,unknown'], priorities: 'high,urgent,high',
      sprint_ids: '2,02,0,-1,2.5,abc,9007199254740992,3',
      assignee_ids: [4, '4,5', null], tag_ids: '6,6',
      sort_by: 'description', sort_order: 'sideways', page: '-1', per_page: '500',
    })).toEqual({
      ...defaultRequirementState(), keyword: 'payment', statuses: ['draft', 'testing'],
      priorities: ['high'], sprint_ids: [2, 3], assignee_ids: [4, 5], tag_ids: [6],
    })
    for (const query of [undefined, null, 'draft', 5]) {
      expect(parseRequirementQuery(query)).toEqual(defaultRequirementState())
    }
  })

  it('restores Vue Router arrays and legacy single-value filters', () => {
    expect(parseRequirementQuery({
      scope: ['created', 'all'], keyword: [' abc ', 'ignored'],
      status: 'pending', priority: 'critical', sprint_id: '7', assignee_id: '8', tag_id: '9',
      page: ['3'], per_page: ['100'], sort_by: ['priority'], sort_order: ['asc'],
    })).toEqual({
      ...defaultRequirementState(), scope: 'created', keyword: 'abc', statuses: ['pending'],
      priorities: ['critical'], sprint_ids: [7], assignee_ids: [8], tag_ids: [9],
      page: 3, per_page: 100, sort_by: 'priority', sort_order: 'asc',
    })
  })

  it('lets explicit empty filters win over concrete IDs without treating empty selections as empty filters', () => {
    const state = parseRequirementQuery({ sprint_ids: '1,2', sprint_empty: '1', assignee_ids: '3', assignee_empty: true })
    expect(state.sprint_ids).toEqual([])
    expect(state.assignee_ids).toEqual([])
    expect(state.sprint_empty).toBe(true)
    expect(state.assignee_empty).toBe(true)
    expect(parseRequirementQuery({ sprint_ids: '', assignee_ids: [] }).sprint_empty).toBe(false)
    expect(parseRequirementQuery({ sprint_empty: 'false', assignee_empty: '0' }).assignee_empty).toBe(false)
  })

  it('round-trips shareable state and preserves host query fields while dropping stale filters and private IDs', () => {
    const state = {
      ...defaultRequirementState(), scope: 'participating', keyword: 'invoice', statuses: ['testing', 'done'],
      priorities: ['critical'], sprint_ids: [1, 3], assignee_empty: true, tag_ids: [8, 9],
      sort_by: 'created_at', sort_order: 'asc', page: 4, per_page: 50,
    }
    const base = { projectName: 'ATP', detail: '16', status: 'closed', sprint_id: '99', creator_id: '2', recent_ids: '7,8' }
    const query = toRequirementQuery(state, base)
    expect(query).toEqual({
      projectName: 'ATP', detail: '16', scope: 'participating', keyword: 'invoice', statuses: 'testing,done',
      priorities: 'critical', sprint_ids: '1,3', assignee_empty: '1', tag_ids: '8,9',
      sort_by: 'created_at', sort_order: 'asc', page: '4', per_page: '50',
    })
    expect(parseRequirementQuery(query)).toEqual(state)
    expect(base.recent_ids).toBe('7,8')
    expect(toRequirementQuery(defaultRequirementState(), query)).toEqual({ projectName: 'ATP', detail: '16' })
  })

  it('serializes API filters as CSV with explicit project and empty flags', () => {
    expect(toRequirementParams({
      ...defaultRequirementState(), keyword: '  alpha ', statuses: ['approved', 'done'], priorities: ['high'],
      sprint_empty: true, sprint_ids: [99], assignee_ids: [3, 2], tag_ids: [5], page: 2, per_page: 100,
    }, '42')).toEqual({
      project_id: 42, scope: 'all', keyword: 'alpha', statuses: 'approved,done', priorities: 'high',
      sprint_empty: 1, assignee_ids: '3,2', tag_ids: '5', sort_by: 'updated_at', sort_order: 'desc', page: 2, per_page: 100,
    })
    expect(toRequirementParams(defaultRequirementState(), null).project_id).toBe('')
  })

  it('keeps recent ordering private, ordered and capped, and distinguishes empty history from all requirements', () => {
    const recent = { ...defaultRequirementState(), scope: 'recent', sort_by: 'priority', sort_order: 'asc' }
    expect(toRequirementQuery(recent, { recent_ids: '9,7' })).toEqual({ scope: 'recent' })
    expect(toRequirementParams(recent, 1, [9, 7, 9, 0, '5'])).toEqual({
      project_id: 1, scope: 'recent', recent_ids: '9,7,5', sort_by: 'updated_at', sort_order: 'desc', page: 1, per_page: 20,
    })
    expect(toRequirementParams(recent, 1).recent_ids).toBe('')
    expect(toRequirementParams(defaultRequirementState(), 1, [9])).not.toHaveProperty('recent_ids')
    expect(toRequirementParams(recent, 1, Array.from({ length: 70 }, (_, index) => 70 - index)).recent_ids.split(',')).toHaveLength(50)
  })

  it.each(['0', '-2', '1.5', '1e3', '9007199254740992', null, {}, true])('defaults invalid page %j to the first page', page => {
    expect(parseRequirementQuery({ page }).page).toBe(1)
  })

  it('returns fresh defaults and does not mutate caller arrays', () => {
    const state = defaultRequirementState()
    state.statuses.push('done')
    expect(defaultRequirementState().statuses).toEqual([])
    const parsed = parseRequirementQuery(state)
    parsed.statuses.push('draft')
    expect(state.statuses).toEqual(['done'])
  })
})

describe('local requirement history and preferences', () => {
  let entries
  let storage

  beforeEach(() => {
    entries = new Map()
    storage = {
      getItem: vi.fn(key => entries.get(key) ?? null),
      setItem: vi.fn((key, value) => entries.set(key, value)),
    }
    vi.stubGlobal('localStorage', storage)
  })

  afterEach(() => vi.unstubAllGlobals())

  it('records only valid IDs, moves revisits to the front, and isolates users and projects', () => {
    recordRecentRequirement(1, 10, 3)
    recordRecentRequirement(1, 10, 4)
    expect(recordRecentRequirement(1, 10, '3')).toEqual([3, 4])
    expect(recordRecentRequirement(1, 10, -1)).toEqual([3, 4])
    expect(recordRecentRequirement(1, 10, { id: 8, title: 'private title' })).toEqual([3, 4])
    recordRecentRequirement(2, 10, 5)
    recordRecentRequirement(1, 11, 6)
    expect(getRecentRequirements(1, 10)).toEqual([3, 4])
    expect(getRecentRequirements(2, 10)).toEqual([5])
    expect(getRecentRequirements(1, 11)).toEqual([6])
    expect([...entries.values()].map(value => JSON.parse(value))).toEqual([[3, 4], [5], [6]])
    expect(removeRecentRequirement(1, 10, 3)).toEqual([4])
    expect(getRecentRequirements(1, 10)).toEqual([4])
  })

  it('retains only the newest 50 records and removes stale or malformed IDs on reading', () => {
    for (let id = 1; id <= 55; id++) recordRecentRequirement(1, 10, id)
    const recent = getRecentRequirements(1, 10)
    expect(recent).toHaveLength(50)
    expect(recent[0]).toBe(55)
    expect(recent.at(-1)).toBe(6)
    const key = storage.setItem.mock.calls.at(-1)[0]
    entries.set(key, JSON.stringify([8, '8', 0, null, 7, { title: 'old content' }, 6]))
    expect(getRecentRequirements(1, 10)).toEqual([8, 7, 6])
  })

  it('does not read or write a shared fallback identity', () => {
    for (const [userId, projectId] of [[null, 1], [1, null], ['', 1], [1, undefined], [0, 1]]) {
      expect(recordRecentRequirement(userId, projectId, 5)).toEqual([])
      expect(getRecentRequirements(userId, projectId)).toEqual([])
      expect(removeRecentRequirement(userId, projectId, 5)).toEqual([])
      expect(getRequirementPreferences(userId, projectId)).toEqual(defaultRequirementPreferences())
      saveRequirementPreferences(userId, projectId, { columns: [], density: 'compact' })
    }
    expect(storage.getItem).not.toHaveBeenCalled()
    expect(storage.setItem).not.toHaveBeenCalled()
  })

  it('normalizes column order and density and preserves intentionally hidden optional columns', () => {
    const preferences = saveRequirementPreferences(1, 10, {
      columns: ['tags', 'description', 'tags', 'title', 'creator_name', 'unknown', 'status'], density: 'compact',
    })
    expect(preferences).toEqual({ columns: ['tags', 'description', 'creator_name', 'status'], density: 'compact' })
    expect(getRequirementPreferences(1, 10)).toEqual(preferences)
    expect(getRequirementPreferences(2, 10)).toEqual(defaultRequirementPreferences())
    expect(getRequirementPreferences(1, 11)).toEqual(defaultRequirementPreferences())
    expect(saveRequirementPreferences(1, 10, { columns: [], density: 'huge' })).toEqual({ columns: [], density: 'standard' })
    expect(getRequirementPreferences(1, 10).columns).toEqual([])
  })

  it('handles corrupted local data and blocked or missing storage without throwing', () => {
    storage.getItem.mockReturnValue('{broken')
    expect(getRecentRequirements(1, 1)).toEqual([])
    expect(getRequirementPreferences(1, 1)).toEqual(defaultRequirementPreferences())
    storage.getItem.mockReturnValue(JSON.stringify({ columns: 'all', density: 'no' }))
    expect(getRecentRequirements(1, 1)).toEqual([])
    expect(getRequirementPreferences(1, 1)).toEqual(defaultRequirementPreferences())
    storage.getItem.mockImplementation(() => { throw new Error('blocked') })
    storage.setItem.mockImplementation(() => { throw new Error('quota') })
    expect(recordRecentRequirement(1, 1, 8)).toEqual([8])
    expect(removeRecentRequirement(1, 1, 8)).toEqual([])
    expect(saveRequirementPreferences(1, 1, { columns: [], density: 'compact' })).toEqual({ columns: [], density: 'compact' })
    vi.stubGlobal('localStorage', undefined)
    expect(getRecentRequirements(1, 1)).toEqual([])
    expect(getRequirementPreferences(1, 1)).toEqual(defaultRequirementPreferences())
    expect(() => recordRecentRequirement(1, 1, 8)).not.toThrow()
  })

  it('returns defensive copies for local preferences and history', () => {
    const defaults = defaultRequirementPreferences()
    defaults.columns.length = 0
    expect(defaultRequirementPreferences().columns).toHaveLength(6)
    const source = { columns: ['tags'], density: 'compact' }
    const saved = saveRequirementPreferences(1, 1, source)
    source.columns.push('status')
    saved.columns.push('sprint')
    expect(getRequirementPreferences(1, 1).columns).toEqual(['tags'])
    recordRecentRequirement(1, 1, 9).push(5)
    const recent = getRecentRequirements(1, 1)
    recent.push(4)
    expect(getRecentRequirements(1, 1)).toEqual([9])
  })
})

describe('requirement return contexts and saved-view configs', () => {
  afterEach(() => vi.unstubAllGlobals())
  it('accepts only the same-project local list and removes detail and private history', () => {
    expect(safeRequirementListReturn('/projects/4/requirements?statuses=testing&page=2&detail=8&recent_ids=8,9',4)).toBe('/projects/4/requirements?page=2&statuses=testing')
    for (const path of ['https://example.com','//example.com','/projects/5/requirements','/projects/4/requirements/8','/\\example.com','/login']) expect(safeRequirementListReturn(path,4)).toBeNull()
  })
  it('restores only the same user, project and query session without storing row content', () => {
    const entries = new Map(); vi.stubGlobal('sessionStorage',{getItem:key=>entries.get(key)??null,setItem:(key,value)=>entries.set(key,value)})
    saveRequirementListSession(1,4,'/projects/4/requirements?page=2',{top:300,left:20,id:8,focusId:9,offset:-4,title:'private text'})
    expect(getRequirementListSession(1,4,'/projects/4/requirements?page=2')).toEqual({top:300,left:20,id:8,focusId:9,offset:-4})
    expect(getRequirementListSession(2,4,'/projects/4/requirements?page=2')).toBeNull()
    expect(getRequirementListSession(1,4,'/projects/4/requirements?page=1')).toBeNull()
    expect([...entries.values()].join()).not.toContain('private text')
  })
  it('saves grouping and filters but excludes page, current group and concrete recent history', () => {
    const config = requirementViewConfig({...defaultRequirementState(),scope:'recent',page:5,per_page:100,group_by:'sprint',group_key:'none',recent_ids:[1,2]},defaultRequirementPreferences())
    expect(config).toMatchObject({scope:'recent',group_by:'sprint',density:'standard'})
    for (const key of ['page','per_page','group_key','recent_ids']) expect(config).not.toHaveProperty(key)
    expect(parseRequirementQuery(toRequirementQuery({...defaultRequirementState(),owner_ids:[4],group_by:'sprint',group_key:'none'}))).toMatchObject({owner_ids:[4],group_by:'sprint',group_key:'none'})
  })
  it('treats filter order as equivalent and column order as a real view change', () => {
    const first = {...defaultRequirementState(),statuses:['done','testing'],columns:['status','tags']}
    expect(requirementViewSignature(first)).toBe(requirementViewSignature({...first,statuses:['testing','done'],page:8}))
    expect(requirementViewSignature(first)).not.toBe(requirementViewSignature({...first,columns:['tags','status']}))
  })
})

describe('advanced requirement views and local drafts', () => {
  beforeEach(() => { const entries = new Map(); vi.stubGlobal('localStorage', {getItem:key=>entries.get(key)??null,setItem:(key,value)=>entries.set(key,value)}) })
  afterEach(() => vi.unstubAllGlobals())
  it('round-trips nested filters, personal marks and layout through URL and a saved view', () => {
    const expression=JSON.stringify({op:'or',conditions:[{field:'priority',operator:'eq',value:'critical'},{op:'and',conditions:[{field:'status',operator:'eq',value:'testing'},{field:'owner_id',operator:'empty'}]}]})
    const state={...defaultRequirementState(),personal:'favorited',advanced_filter:expression,layout:'board'}
    expect(parseRequirementQuery(toRequirementQuery(state))).toEqual(state)
    expect(requirementViewConfig(state,defaultRequirementPreferences())).toMatchObject({personal:'favorited',advanced_filter:expression,layout:'board'})
    expect(toRequirementParams(state,1)).toMatchObject({personal:'favorited',advanced_filter:expression})
    expect(toRequirementParams(state,1)).not.toHaveProperty('layout')
    expect(toRequirementParams(parseRequirementQuery({advanced_filter:'{broken'}),1).advanced_filter).toBe('{broken')
  })
  it('preserves editable values and retry identity, isolates users and projects and returns independent copies', () => {
    const saved=saveRequirementDraft(1,2,{request_id:'request-1',form:{title:'Draft',description:'<p>Content</p>',custom_values:{risk:'high'},owner_id:5,planned_end_date:'2026-12-20',unknown:'discard'}})
    const restored=getRequirementDrafts(1,2)[0]
    expect(restored.form).toEqual({title:'Draft',description:'<p>Content</p>',custom_values:{risk:'high'},owner_id:5,planned_end_date:'2026-12-20'})
    expect(restored.request_id).toBe('request-1'); restored.form.custom_values.risk='low'
    expect(getRequirementDrafts(1,2)[0].form.custom_values.risk).toBe('high')
    expect(getRequirementDrafts(2,2)).toEqual([]);expect(getRequirementDrafts(1,3)).toEqual([])
    deleteRequirementDraft(1,2,saved.id);expect(getRequirementDrafts(1,2)).toEqual([])
  })
  it('keeps the newest twenty drafts and removes expired content from storage', () => {
    const now=Date.now()
    for(let id=1;id<=25;id++)saveRequirementDraft(1,2,{id:String(id),form:{title:String(id)}},now+id)
    expect(getRequirementDrafts(1,2,now+25).map(item=>item.id)).toEqual(Array.from({length:20},(_,index)=>String(25-index)))
    expect(getRequirementDrafts(1,2,now+25+30*24*60*60*1000)).toEqual([])
    expect(getRequirementDrafts(1,2,now+25)).toEqual([])
  })
  it('surfaces unavailable draft storage and never writes under a missing identity', () => {
    vi.stubGlobal('localStorage',{getItem:()=>{throw new Error('storage blocked')},setItem:vi.fn()})
    expect(()=>getRequirementDrafts(1,2)).toThrow('storage blocked')
    expect(()=>saveRequirementDraft(null,2,{form:{}})).toThrow('用户或项目')
    expect(globalThis.localStorage.setItem).not.toHaveBeenCalled()
  })
})
