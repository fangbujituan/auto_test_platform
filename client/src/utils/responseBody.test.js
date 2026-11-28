import { describe, expect, it } from 'vitest'
import { formatResponseBody } from './responseBody'

describe('response body text fidelity', () => {
  it('retains large integers and original numeric spellings', () => {
    const source = '{"id":900719925474099312345678901234567890,"negative":-900719925474099312345,"decimal":1.2300,"exponent":1E+009,"zero":-0,"overflow":1e400}'
    expect(formatResponseBody(source)).toBe(`{
  "id": 900719925474099312345678901234567890,
  "negative": -900719925474099312345,
  "decimal": 1.2300,
  "exponent": 1E+009,
  "zero": -0,
  "overflow": 1e400
}`)
  })

  it('keeps integer-key order and duplicate keys from the original response', () => {
    expect(formatResponseBody('{"10":"ten","2":"two","01":"one","2":"duplicate","1":"last"}')).toBe(`{
  "10": "ten",
  "2": "two",
  "01": "one",
  "2": "duplicate",
  "1": "last"
}`)
  })

  it('copies punctuation, whitespace and escapes inside JSON strings verbatim', () => {
    const source = String.raw`{"text":"[]{}: , \"quoted\" \\slash\\ \n \t \r \b \f \/ \u0061 \uD83D\uDE00"," key : [ ] ":" keep  spaces 中文 "}`
    expect(formatResponseBody(source)).toBe(String.raw`{
  "text": "[]{}: , \"quoted\" \\slash\\ \n \t \r \b \f \/ \u0061 \uD83D\uDE00",
  " key : [ ] ": " keep  spaces 中文 "
}`)
  })

  it('indents nested containers, keeps empty containers compact and is stable on reformat', () => {
    const source = '\r\n { "data" : [ { "empty" : [ \t ], "object" : { } }, [false,null,0] ] } \n'
    const expected = `{
  "data": [
    {
      "empty": [],
      "object": {}
    },
    [
      false,
      null,
      0
    ]
  ]
}`
    expect(formatResponseBody(source)).toBe(expected)
    expect(formatResponseBody(expected)).toBe(expected)
  })

  it.each([
    ' { "broken": }\r\n',
    '{ "trailing": 1, }',
    '{unquoted: 1}',
    '[1,,2]',
    '"valid string" trailing text',
    String.raw`"bad\x20escape"`,
    '001',
    '  plain text : { not JSON }  \r\n',
    '<html>\n  <body>{ "status": "ready" }</body>\n</html>',
    '\uFEFF{"a": 1}',
    ' \t\r\n',
    '',
  ])('leaves non-JSON input unchanged: %j', source => {
    expect(formatResponseBody(source)).toBe(source)
  })

  it.each([
    [' \r\n{ \t }\n', '{}'],
    [' [ ] ', '[]'],
    [' \tfalse\n', 'false'],
    [' true ', 'true'],
    [' null\r\n', 'null'],
    [' 0 ', '0'],
    [' -0 ', '-0'],
    [' "" ', '""'],
    [String.raw`  "text\t { } \u0061"  `, String.raw`"text\t { } \u0061"`],
  ])('formats valid JSON scalars and empty containers: %j', (source, expected) => {
    expect(formatResponseBody(source)).toBe(expected)
  })

  it.each([
    [undefined, ''],
    [null, 'null'],
    [false, 'false'],
    [true, 'true'],
    [0, '0'],
    [-12.5, '-12.5'],
  ])('does not hide falsy values or invent a body for missing content: %j', (body, expected) => {
    expect(formatResponseBody(body)).toBe(expected)
  })

  it('serializes an already parsed object or array as JSON', () => {
    expect(formatResponseBody({ name: '中文', nested: { ok: false, empty: null }, list: [0, ''] })).toBe(`{
  "name": "中文",
  "nested": {
    "ok": false,
    "empty": null
  },
  "list": [
    0,
    ""
  ]
}`)
    expect(formatResponseBody([0, false, null])).toBe('[\n  0,\n  false,\n  null\n]')
  })
})
