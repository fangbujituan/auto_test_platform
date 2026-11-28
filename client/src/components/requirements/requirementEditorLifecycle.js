import { DomEditor } from '@wangeditor/editor'

export function destroyRequirementEditor(editor) {
  if (!editor || editor.isDestroyed) return

  // wangEditor 5.1.x removes this listener on destroy but leaves its throttled
  // trailing call queued. Cancel it before destroy deletes the textarea mapping.
  const textarea = DomEditor.getTextarea(editor)
  const selectionChange = textarea?.onDOMSelectionChange
  if (selectionChange) {
    DomEditor.getWindow(editor).document.removeEventListener('selectionchange', selectionChange)
    selectionChange.cancel?.()
  }
  editor.destroy()
}
