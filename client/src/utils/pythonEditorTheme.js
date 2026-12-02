import { EditorView, highlightActiveLine, highlightActiveLineGutter } from '@codemirror/view'
import { HighlightStyle, bracketMatching, indentUnit, syntaxHighlighting } from '@codemirror/language'
import { python } from '@codemirror/lang-python'
import { tags } from '@lezer/highlight'

const pythonColors = HighlightStyle.define([
  { tag: [tags.keyword, tags.operatorKeyword], class: 'code-python-keyword' },
  { tag: [tags.string, tags.special(tags.string)], class: 'code-python-string' },
  { tag: tags.comment, class: 'code-python-comment' },
  { tag: tags.number, class: 'code-python-number' },
  { tag: [tags.bool, tags.null], class: 'code-python-keyword' },
  { tag: [tags.variableName, tags.propertyName, tags.function(tags.variableName)], class: 'code-python-name' },
])

export const pythonEditorTheme = EditorView.theme({
  '&': { color: 'var(--el-text-color-primary)', backgroundColor: 'var(--el-bg-color)', width: '100%', minHeight: '260px' },
  '&.cm-focused': { outline: 'none' },
  '.cm-scroller': {
    fontFamily: "'SFMono-Regular', Menlo, Consolas, 'Liberation Mono', monospace",
    fontSize: '12px', lineHeight: '20px', overflow: 'auto',
  },
  '.cm-content': { minHeight: '260px', padding: '16px 20px 20px 12px', caretColor: 'var(--app-accent-text, var(--el-color-primary))' },
  '.cm-line': { padding: '0 4px' },
  '.cm-gutters': { backgroundColor: 'var(--el-fill-color-lighter)', borderRight: '1px solid var(--el-border-color-lighter)', color: 'var(--el-text-color-secondary)' },
  '.cm-lineNumbers .cm-gutterElement': { minWidth: '44px', padding: '0 12px 0 8px', fontSize: '11px' },
  '.cm-activeLine': { backgroundColor: 'var(--el-fill-color-light)' },
  '.cm-activeLineGutter': { color: 'var(--app-accent-text, var(--el-color-primary))', backgroundColor: 'var(--el-color-primary-light-9)', fontWeight: '600' },
  '.cm-selectionBackground, &.cm-focused .cm-selectionBackground': { backgroundColor: 'color-mix(in srgb, var(--el-color-primary) 20%, transparent)' },
  '.cm-cursor, .cm-dropCursor': { borderLeft: '2px solid var(--app-accent-text, var(--el-color-primary))' },
  '.cm-matchingBracket': { backgroundColor: 'var(--el-color-primary-light-9)', outline: '1px solid var(--el-color-primary-light-7)' },
  '.cm-placeholder': { color: 'var(--el-text-color-placeholder)' },
  '.code-python-keyword': { color: 'light-dark(#1549d8, #82aaff)' },
  '.code-python-string': { color: 'light-dark(#b42318, #f48771)' },
  '.code-python-comment': { color: 'light-dark(#238027, #8dc58a)' },
  '.code-python-number': { color: 'light-dark(#7c3aad, #c792ea)' },
  '.code-python-name': { color: 'var(--el-text-color-primary)' },
})

export const pythonEditorExtensions = () => [
  python(), indentUnit.of('    '), syntaxHighlighting(pythonColors),
  bracketMatching(), highlightActiveLine(), highlightActiveLineGutter(), pythonEditorTheme,
]
