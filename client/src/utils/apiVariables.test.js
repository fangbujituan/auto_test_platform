import { describe, expect, it } from 'vitest'
import { hasVariableReference, normalizeVariableReference } from './apiVariables'

describe('shared request variable references', () => {
  it.each([
    ['{{token}}', '{{token}}'],
    [' {{ user_id }} ', '{{user_id}}'],
    ['{{订单号}}', '{{订单号}}'],
    ['{{ api-host }}', '{{api-host}}'],
    ['{{ service.name }}', '{{service.name}}'],
  ])('normalizes exact names for typed controls: %s', (source, expected) => {
    expect(normalizeVariableReference(source)).toBe(expected)
    expect(hasVariableReference(source)).toBe(true)
  })

  it.each(['{{}}', '{{ }}', '{{user id}}', '{{items[0]}}', '{{count + 1}}', null, 123])(
    'does not treat expressions or incomplete names as variables: %s', source => {
      expect(normalizeVariableReference(source)).toBeUndefined()
      expect(hasVariableReference(source)).toBe(false)
    },
  )

  it('distinguishes text interpolation from a complete typed reference', () => {
    expect(hasVariableReference('Bearer {{ token }}')).toBe(true)
    expect(normalizeVariableReference('Bearer {{ token }}')).toBeUndefined()
    expect(hasVariableReference('{"items":["{{id}}"]}')).toBe(true)
  })
})
