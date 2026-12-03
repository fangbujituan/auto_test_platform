import { countColumn } from '@codemirror/state'
import { Decoration, EditorView, ViewPlugin } from '@codemirror/view'
import { HighlightStyle, indentUnit, syntaxHighlighting } from '@codemirror/language'
import { json } from '@codemirror/lang-json'
import { tags } from '@lezer/highlight'

// Request and response JSON share the same palette and spacing.
export const codeEditorTheme = EditorView.theme({
  '&': { height: '100%', width: '100%', color: 'var(--el-text-color-primary)', backgroundColor: 'var(--el-bg-color)' },
  '&.cm-focused': { outline: 'none' },
  '.cm-scroller': {
    overflow: 'auto',
    fontFamily: "'SFMono-Regular', Menlo, Consolas, 'Liberation Mono', monospace",
    fontSize: '13px',
    letterSpacing: '0',
    fontVariantLigatures: 'none',
    lineHeight: '22px'
  },
  '.cm-content': { padding: '14px 52px 14px 16px', caretColor: 'var(--app-accent-text, var(--el-color-primary))', letterSpacing: '0' },
  '.cm-line': { padding: '0' },
  '.code-json-key': { color: 'light-dark(#a31515, #f48771)' },
  '.code-json-string, .code-json-literal': { color: 'light-dark(#0451a5, #9cdcfe)' },
  '.code-json-number': { color: 'light-dark(#098658, #b5cea8)' },
  '.code-json-punctuation': { color: 'var(--el-text-color-primary)' },
  '.cm-indent-guide': { backgroundRepeat: 'no-repeat', backgroundPosition: 'left top' },
  '.cm-selectionBackground, &.cm-focused .cm-selectionBackground': { backgroundColor: 'color-mix(in srgb, var(--el-color-primary) 20%, transparent)' },
  '.cm-cursor, .cm-dropCursor': { borderLeftColor: 'var(--app-accent-text, var(--el-color-primary))' },
  '.cm-placeholder': { color: 'var(--el-text-color-placeholder)' },
  '.cm-matchingBracket': { backgroundColor: 'var(--el-color-primary-light-9)', outline: '1px solid var(--el-color-primary-light-7)' }
})

const jsonHighlightStyle = HighlightStyle.define([
  { tag: tags.propertyName, class: 'code-json-key' },
  { tag: tags.string, class: 'code-json-string' },
  { tag: tags.number, class: 'code-json-number' },
  { tag: [tags.bool, tags.null], class: 'code-json-literal' },
  { tag: tags.punctuation, class: 'code-json-punctuation' }
])

function buildIndentGuides(view) {
  const lines = []
  const seen = new Set()
  for (const { from, to } of view.visibleRanges) {
    for (let pos = from; pos <= to;) {
      const line = view.state.doc.lineAt(pos)
      if (!seen.has(line.from)) {
        seen.add(line.from)
        const whitespace = /^[\t ]+/.exec(line.text)?.[0] || ''
        const columns = countColumn(whitespace, view.state.tabSize)
        if (columns) {
          lines.push(Decoration.line({
            class: 'cm-indent-guide',
            attributes: {
              style: `background-image: repeating-linear-gradient(to right, var(--el-border-color) 0, var(--el-border-color) 1px, transparent 1px, transparent 2ch); background-size: ${columns}ch 100%;`
            }
          }).range(line.from))
        }
      }
      pos = line.to + 1
    }
  }
  return Decoration.set(lines, true)
}

const indentGuides = ViewPlugin.fromClass(class {
  constructor(view) { this.decorations = buildIndentGuides(view) }
  update(update) {
    if (update.docChanged || update.viewportChanged) this.decorations = buildIndentGuides(update.view)
  }
}, { decorations: plugin => plugin.decorations })

export function jsonEditorExtensions({ highlight = true } = {}) {
  return [json(), indentUnit.of('  '), highlight ? syntaxHighlighting(jsonHighlightStyle) : [], indentGuides]
}
