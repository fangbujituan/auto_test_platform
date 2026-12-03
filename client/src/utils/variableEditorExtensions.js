import { Decoration, EditorView, ViewPlugin } from '@codemirror/view'
import { variableReferenceRanges } from './apiVariables'

const referenceMark = Decoration.mark({ class: 'code-variable-reference' })

// JSON's stock parser treats a bare {{value}} as a malformed object and can
// miscolor every key after it. Lex the editor's JSON + reference syntax without
// changing the document or its editable positions.
function jsonTokens(text, references) {
  const tokens = []
  const bare = new Map(references.map(range => [range.from, range]))
  for (let from = 0; from < text.length;) {
    if (text[from] === '"') {
      let to = from + 1
      while (to < text.length) {
        if (text[to] === '\\') to += 2
        else if (text[to++] === '"') break
      }
      to = Math.min(to, text.length)
      const key = text.slice(to).trimStart().startsWith(':')
      tokens.push({ from, to, kind: key ? 'key' : 'string' })
      from = to
    } else if (bare.has(from)) {
      from = bare.get(from).to
    } else {
      const rest = text.slice(from)
      const number = rest.match(/^-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?/)?.[0]
      const literal = rest.match(/^(?:true|false|null)\b/)?.[0]
      const value = number || literal
      if (value) {
        tokens.push({ from, to: from + value.length, kind: number ? 'number' : 'literal' })
        from += value.length
      } else {
        if ('{}[],:'.includes(text[from])) tokens.push({ from, to: from + 1, kind: 'punctuation' })
        from += 1
      }
    }
  }
  return tokens
}

function decorations(view, json) {
  const text = view.state.doc.toString()
  const references = variableReferenceRanges(text)
  const tokens = json ? jsonTokens(text, references) : []
  const keys = tokens.filter(token => token.kind === 'key')
  let keyIndex = 0
  const valueReferences = references.filter(range => {
    while (keyIndex < keys.length && keys[keyIndex].to <= range.from) keyIndex += 1
    const key = keys[keyIndex]
    return !key || range.from < key.from || range.to > key.to
  })
  return Decoration.set([
    ...tokens.map(({ from, to, kind }) => Decoration.mark({ class: `code-json-${kind}` }).range(from, to)),
    ...valueReferences.map(({ from, to }) => referenceMark.range(from, to)),
  ], true)
}

const makeReferences = json => ViewPlugin.fromClass(class {
  constructor(view) { this.decorations = decorations(view, json) }
  update(update) {
    if (update.docChanged) this.decorations = decorations(update.view, json)
  }
}, { decorations: plugin => plugin.decorations })
const jsonReferences = makeReferences(true)
const rawReferences = makeReferences(false)

export function variableEditorExtensions({ json = false } = {}) {
  return [json ? jsonReferences : rawReferences, EditorView.theme({
    '.cm-content .code-variable-reference, .cm-content .code-variable-reference *': {
      color: 'var(--api-variable-color, light-dark(#2563eb, #79b8ff))',
      fontWeight: 'inherit',
      fontStyle: 'normal',
      letterSpacing: '0',
      padding: '0',
      margin: '0',
    },
  })]
}
