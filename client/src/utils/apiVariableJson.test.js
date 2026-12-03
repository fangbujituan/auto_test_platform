import { describe, expect, it } from 'vitest'
import { parseVariableJson, stringifyVariableJson, variableReferenceRanges } from './apiVariables'

describe('JSON values with unquoted variable references', () => {
  it.each([
    ['{{token}}', '{{token}}'],
    ['  {{ token }}\n', '{{ token }}'],
    ['{{订单号}}', '{{订单号}}'],
    ['{{ service.name }}', '{{ service.name }}'],
    ['{{api-host}}', '{{api-host}}'],
    ['{{\tvalue\t}}', '{{\tvalue\t}}'],
    ['null', null],
    ['false', false],
    ['0', 0],
    ['"{{token}}"', '{{token}}'],
    ['"Bearer {{ token }}"', 'Bearer {{ token }}'],
    ['[{{id}}, null, false, 0, "{{quoted}}"]', ['{{id}}', null, false, 0, '{{quoted}}']],
    ['{"id":{{ id }},"nested":[{"name":{{service.name}}}]}', { id: '{{ id }}', nested: [{ name: '{{service.name}}' }] }],
  ])('parses only JSON value references: %s', (source, expected) => {
    expect(parseVariableJson(source)).toEqual(expected)
  })

  it('supports all ordinary JSON values without changing strings', () => {
    const source = String.raw`{"quote":"say \"{{not_bare}}\"", "backslash":"C:\\{{folder}}", "unicode":"\u007b\u007btoken\u007d\u007d", "escaped":"line\n{{token}}\tend", "braces":"{ } {{ }} {{a + b}}", "number":-1.25e2, "empty":[]}`
    expect(parseVariableJson(source)).toEqual(JSON.parse(source))
  })

  it('resumes parsing outside a string after escaped quotes and backslashes', () => {
    const source = String.raw`{"text":"a \"quoted\" {{inside}} \\", "value":{{outside}}, "next":"still \\\"{{inside}}"}`
    expect(parseVariableJson(source)).toEqual({
      text: 'a "quoted" {{inside}} \\',
      value: '{{outside}}',
      next: 'still \\"{{inside}}',
    })
  })

  it('keeps quoted keys intact even when their text is a variable reference', () => {
    expect(parseVariableJson('{"{{key}}":{{value}},"prefix {{other}}":1}')).toEqual({
      '{{key}}': '{{value}}',
      'prefix {{other}}': 1,
    })
  })

  it.each([
    '{"a":{{a}} "b":1}',
    '{"a":1 "b":{{b}}}',
    '[{{a}} {{b}}]',
    '{{a}}{{b}}',
    '{{a}} true',
    '[{{a}},]',
    '{"a":{{a}},}',
    '{{a}}suffix',
    'prefix{{a}}',
    '{ {{key}}: 1 }',
    '{ {{key}}: {{value}} }',
    '{key: {{value}}}',
    '{"a":{{count + 1}}}',
    '{"a":{{items[0]}}}',
    '{"a":{{user name}}}',
    '{"a":{{}}}',
    '{"a":{{ }} }',
    '{"a":{{unclosed}',
    '{"a":{{unclosed',
    '{"a":{{closed}}',
    '{"a":{{id}} "missing colon"}',
    '{"a": "unterminated {{id}}}',
    '{"a":{{id}} /* comment */}',
    '{"a":{{id}} // comment\n}',
    '{"a":undefined}',
    '{"a":NaN}',
    '{"a":0x10}',
  ])('continues rejecting invalid JSON or unsupported expressions: %s', source => {
    expect(() => parseVariableJson(source)).toThrow()
  })

  it('treats prototype-related keys as ordinary JSON data without evaluating code', () => {
    const source = '{"__proto__":{"polluted":{{flag}}},"constructor":{{class}},"prototype":null}'
    const parsed = parseVariableJson(source)
    expect(Object.hasOwn(parsed, '__proto__')).toBe(true)
    expect(parsed.__proto__).toEqual({ polluted: '{{flag}}' })
    expect(parsed.constructor).toBe('{{class}}')
    expect(Object.getPrototypeOf(parsed)).toBe(Object.prototype)
    expect(Object.hasOwn(Object.prototype, 'polluted')).toBe(false)
    expect(() => parseVariableJson('{"a":(globalThis.__variableJsonExecuted = true)}')).toThrow()
    expect(Object.hasOwn(globalThis, '__variableJsonExecuted')).toBe(false)
  })
})

describe('displaying JSON variable references without quotes', () => {
  it.each(['{{token}}', '{{ token }}', '{{订单号}}', '{{service.name}}', '{{api-host}}']) (
    'displays a complete root reference directly and preserves its value: %s', value => {
      expect(stringifyVariableJson(value).trim()).toBe(value)
      expect(parseVariableJson(stringifyVariableJson(value))).toBe(value)
    },
  )

  it('displays complete references as bare values inside nested objects and arrays', () => {
    const value = { count: '{{ count }}', nested: [null, '{{items}}', { id: '{{订单号}}' }], enabled: false }
    const text = stringifyVariableJson(value)
    expect(text).toMatch(/"count"\s*:\s*\{\{ count \}\}/)
    expect(text).toMatch(/"id"\s*:\s*\{\{订单号\}\}/)
    expect(text).not.toContain('"{{items}}"')
    expect(parseVariableJson(text)).toEqual(value)
  })

  it.each([
    'Bearer {{token}}',
    'prefix/{{token}}/suffix',
    ' {{token}} ',
    '\t{{token}}',
    '{{token}}\n',
    '{{left}}{{right}}',
    '{{}}',
    '{{count + 1}}',
    '{{items[0]}}',
    '{{not_closed}',
    '"{{quoted}}"',
    '\\{{path}}',
  ])('keeps non-complete references as quoted strings: %s', value => {
    const text = stringifyVariableJson(value)
    expect(JSON.parse(text)).toBe(value)
    expect(parseVariableJson(text)).toBe(value)
  })

  it('does not unquote object keys or manufacture special prototype behavior', () => {
    const value = JSON.parse('{"{{key}}":"{{value}}","__proto__":{"id":"{{id}}"}}')
    const text = stringifyVariableJson(value)
    expect(text).toMatch(/"\{\{key\}\}"\s*:/)
    const parsed = parseVariableJson(text)
    expect(parsed).toEqual(value)
    expect(Object.hasOwn(parsed, '__proto__')).toBe(true)
    expect(Object.getPrototypeOf(parsed)).toBe(Object.prototype)
  })

  it.each([null, true, false, 0, 1.5, '', [], {}, ['a', null, 1], { a: '\"\\\n', b: '中文' }].map(value => [value]))(
    'round-trips ordinary JSON data: %j', value => {
      const text = stringifyVariableJson(value)
      expect(JSON.parse(text)).toEqual(value)
      expect(parseVariableJson(text)).toEqual(value)
    },
  )
})

describe('variable reference highlight ranges', () => {
  it('reports UTF-16 offsets for bare, quoted, and embedded exact references', () => {
    const text = '🙂 {{ token }} / "{{service.name}}" / Bearer {{api-host}} / {{订单号}}'
    const tokens = ['{{ token }}', '{{service.name}}', '{{api-host}}', '{{订单号}}']
    const names = ['token', 'service.name', 'api-host', '订单号']
    expect(variableReferenceRanges(text)).toEqual(tokens.map((token, index) => ({
      from: text.indexOf(token), to: text.indexOf(token) + token.length, name: names[index],
    })))
  })

  it('returns repeated occurrences and does not retain state across calls', () => {
    const source = '{{a}} + {{a}}'
    const expected = [{ from: 0, to: 5, name: 'a' }, { from: 8, to: 13, name: 'a' }]
    expect(variableReferenceRanges(source)).toEqual(expected)
    expect(variableReferenceRanges('plain')).toEqual([])
    expect(variableReferenceRanges(source)).toEqual(expected)
  })

  it.each(['', 'plain', '{{}}', '{{ }}', '{{user name}}', '{{count + 1}}', '{{items[0]}}', '{{open', '${token}']) (
    'does not highlight unsupported or incomplete syntax: %s', source => {
      expect(variableReferenceRanges(source)).toEqual([])
    },
  )
})
