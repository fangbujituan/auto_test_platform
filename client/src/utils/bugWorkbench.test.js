import { describe, expect, it, afterEach, vi } from 'vitest'
import { reactive } from 'vue'
import { defaultBugQuery, parseBugQuery, toBugQuery, bugApiParams, bugStateFromView, bugViewConfig,
  positiveId, newBugForm, saveBugDraft, getBugDrafts, deleteBugDraft } from './bugWorkbench'

afterEach(() => vi.unstubAllGlobals())
describe('bug workbench state boundaries', () => {
  it('keeps shared view person and relation filters with numeric IDs', () => {
    const state={...defaultBugQuery(),scope:'participated',assignee_id:7,requirement_id:42,layout:'board',page:3,
      group_by:'status',group_key:'open',columns:['status','priority'],advanced_filter:{logic:'or',conditions:[{field:'title',operator:'contains',value:'付款'}]}}
    const config=bugViewConfig(reactive(state))
    expect(config).not.toHaveProperty('page')
    expect(config).not.toHaveProperty('group_key')
    expect(bugStateFromView(config)).toEqual({...state,page:1,group_key:''})
    expect(parseBugQuery(toBugQuery(state))).toEqual(state)
    expect(bugApiParams(state)).toMatchObject({assignee_id:7,requirement_id:42,scope:'participated',group_key:'open'})
    expect(bugApiParams(state)).not.toHaveProperty('layout')
    expect(bugApiParams(state)).not.toHaveProperty('columns')
  })
  it('does not silently execute malformed advanced filters as an unfiltered query', () => {
    for (const input of ['{bad', 'null', '[]', 'false', '{"unexpected":1}']) expect(parseBugQuery({advanced_filter:input}).filter_error).toBeTruthy()
    expect(parseBugQuery({advanced_filter:'{"field":"title","operator":"contains","value":"a"}'}).advanced_filter.conditions).toHaveLength(1)
  })
  it('constrains route identifiers, layouts and pagination', () => {
    for (const value of ['-1','1.2','1x','Infinity','9007199254740993',0,null]) expect(positiveId(value)).toBeNull()
    const parsed=parseBugQuery({page:'-3',per_page:'10000',layout:'iframe',columns:'title,status,evil,status',assignee_id:'oops'})
    expect(parsed).toMatchObject({page:1,per_page:20,layout:'table',columns:['status'],assignee_id:''})
    expect(newBugForm()).not.toHaveProperty('folder_id')
    expect(bugApiParams({...defaultBugQuery(),scope:'recent'})).not.toHaveProperty('sort_by')
    for (const field of ['assignee_id','requirement_id','reporter_id','verifier_id']) {
      expect(parseBugQuery({[field]:'nope'}).filter_error).toBeTruthy()
      expect(parseBugQuery({[field]:['1','2']}).filter_error).toBeTruthy()
    }
  })
})
describe('isolated, explicit local bug drafts', () => {
  function storage(){const entries=new Map();vi.stubGlobal('localStorage',{getItem:key=>entries.get(key)??null,setItem:(key,value)=>entries.set(key,value)});return entries}
  it('keeps create idempotency keys across draft saves without creating resources', () => {
    storage()
    const first=saveBugDraft(1,2,{request_id:'create-attempt-1',form:{title:'待提交'}})
    saveBugDraft(1,2,{...first,form:{title:'补充内容'}})
    expect(getBugDrafts(1,2)).toHaveLength(1)
    expect(getBugDrafts(1,2)[0]).toMatchObject({request_id:'create-attempt-1',form:{title:'补充内容'}})
    expect(getBugDrafts(1,3)).toEqual([])
    expect(getBugDrafts(2,2)).toEqual([])
    deleteBugDraft(1,2,first.id)
    expect(getBugDrafts(1,2)).toEqual([])
  })
  it('does not overwrite unreadable or corrupt draft storage', () => {
    const entries=storage();entries.set('bug-workbench:drafts:1:2','not-json')
    expect(()=>saveBugDraft(1,2,{form:{title:'new'}})).toThrow()
    expect(entries.get('bug-workbench:drafts:1:2')).toBe('not-json')
    expect(()=>getBugDrafts(null,2)).toThrow()
  })
})
