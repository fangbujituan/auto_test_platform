// @vitest-environment jsdom
import {afterEach,describe,expect,it,vi} from 'vitest'
import {createEditor,DomEditor} from '@wangeditor/editor'
import {destroyRequirementEditor} from './requirementEditorLifecycle'

const editors=[],hosts=[]
afterEach(()=>{
  for(const editor of editors.splice(0))destroyRequirementEditor(editor)
  for(const host of hosts.splice(0))host.remove()
  vi.useRealTimers()
  vi.restoreAllMocks()
})
async function realEditor(){
  const host=document.createElement('div');document.body.append(host);hosts.push(host)
  const editor=createEditor({selector:host,html:'<p>需求描述</p>',config:{readOnly:true,hoverbarKeys:{}}});editors.push(editor)
  await Promise.resolve();await Promise.resolve()
  return editor
}
describe('real wangEditor disposal',()=>{
 it('cancels the queued selection callback before its editor mapping is destroyed',async()=>{
  vi.useFakeTimers();const editor=await realEditor();const cancel=vi.spyOn(DomEditor.getTextarea(editor).onDOMSelectionChange,'cancel')
  document.dispatchEvent(new Event('selectionchange'));document.dispatchEvent(new Event('selectionchange'))
  destroyRequirementEditor(editor)
  expect(cancel).toHaveBeenCalledTimes(1);expect(editor.isDestroyed).toBe(true)
  expect(()=>vi.advanceTimersByTime(300)).not.toThrow()
  expect(()=>document.dispatchEvent(new Event('selectionchange'))).not.toThrow()
 })
 it('cleans only the disposed instance and keeps another editor working',async()=>{
  vi.useFakeTimers();const first=await realEditor(),second=await realEditor();const otherCancel=vi.spyOn(DomEditor.getTextarea(second).onDOMSelectionChange,'cancel')
  document.dispatchEvent(new Event('selectionchange'));document.dispatchEvent(new Event('selectionchange'));destroyRequirementEditor(first)
  expect(otherCancel).not.toHaveBeenCalled();expect(second.isDestroyed).not.toBe(true);expect(()=>vi.advanceTimersByTime(300)).not.toThrow();expect(second.getHtml()).toContain('需求描述')
  destroyRequirementEditor(second);expect(otherCancel).toHaveBeenCalledTimes(1)
 })
})
