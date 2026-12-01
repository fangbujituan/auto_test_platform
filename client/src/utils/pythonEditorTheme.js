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
  '&': { color: '#17212f', backgroundColor: '#fcfcfd', width: '100%', minHeight: '260px' },
  '&.cm-focused': { outline: 'none' },
  '.cm-scroller': {
    fontFamily: "'SFMono-Regular', Menlo, Consolas, 'Liberation Mono', monospace",
    fontSize: '12px', lineHeight: '20px', overflow: 'auto',
  },
  '.cm-content': { minHeight: '260px', padding: '16px 20px 20px 12px', caretColor: '#2563eb' },
  '.cm-line': { padding: '0 4px' },
  '.cm-gutters': { backgroundColor: '#f6f8fb', borderRight: '1px solid #e8edf3', color: '#70829b' },
  '.cm-lineNumbers .cm-gutterElement': { minWidth: '44px', padding: '0 12px 0 8px', fontSize: '11px' },
  '.cm-activeLine': { backgroundColor: '#edf3fb' },
  '.cm-activeLineGutter': { color: '#2459a6', backgroundColor: '#e8effa', fontWeight: '600' },
  '.cm-selectionBackground, &.cm-focused .cm-selectionBackground': { backgroundColor: '#d5e5fc' },
  '.cm-cursor': { borderLeft: '2px solid #2563eb' },
  '.cm-matchingBracket': { backgroundColor: '#dceaff', outline: '1px solid #a8c7f0' },
  '.cm-placeholder': { color: '#8c98aa' },
  '.code-python-keyword': { color: '#1549d8' },
  '.code-python-string': { color: '#b42318' },
  '.code-python-comment': { color: '#238027' },
  '.code-python-number': { color: '#7c3aad' },
  '.code-python-name': { color: '#17212f' },
})

export const pythonEditorExtensions = () => [
  python(), indentUnit.of('    '), syntaxHighlighting(pythonColors),
  bracketMatching(), highlightActiveLine(), highlightActiveLineGutter(), pythonEditorTheme,
]
