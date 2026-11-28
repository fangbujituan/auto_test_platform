import { describe, expect, it } from 'vitest'
import { buildRequestCurl } from './requestCurl'
import { tokenizeRequestCurl } from './requestCurlHighlight'

describe('request cURL text highlighting', () => {
  it('marks quoted arguments while preserving command, options and line continuations', () => {
    const command = "curl --globoff \\\n  --request 'POST' \\\n  --url 'https://example.test/a?q=1&tag=2' \\\n  --data-raw 'line one\nline two'"
    const tokens = tokenizeRequestCurl(command)
    expect(tokens.map(token => token.text).join('')).toBe(command)
    expect(tokens.filter(token => token.type === 'string').map(token => token.text)).toEqual([
      "'POST'", "'https://example.test/a?q=1&tag=2'", "'line one\nline two'",
    ])
    expect(tokens[0]).toEqual({ type: 'plain', text: 'curl --globoff \\\n  --request ' })
  })

  it('keeps escaped quotes and backslashes in the correct shell string', () => {
    const command = String.raw`curl --header "X-Quote: \"hello\" and \\ tail" --header escaped\'quote`
    const tokens = tokenizeRequestCurl(command)
    expect(tokens.map(token => token.text).join('')).toBe(command)
    expect(tokens.filter(token => token.type === 'string').map(token => token.text)).toEqual([
      String.raw`"X-Quote: \"hello\" and \\ tail"`,
    ])
    expect(tokens.at(-1)).toEqual({ type: 'plain', text: String.raw` --header escaped\'quote` })
  })

  it('preserves generated apostrophe escapes, HTML characters and real credential values', () => {
    const command = buildRequestCurl({ method: 'POST', url: 'https://example.test/',
      headers: { Authorization: 'Bearer literal-test-token' }, body_type: 'raw', body_provided: true,
      body_bytes: '<img src=x onerror="boom"> O\'Reilly\nline 2' })
    const tokens = tokenizeRequestCurl(command)
    expect(tokens.map(token => token.text).join('')).toBe(command)
    expect(tokens.filter(token => token.type === 'string').map(token => token.text)).toContain('"\'"')
    expect(tokens.filter(token => token.type === 'string').map(token => token.text).join('')).toContain('Bearer literal-test-token')
    expect(tokens.filter(token => token.type === 'plain').map(token => token.text).join('')).not.toContain('Reilly')
  })

  it('leaves empty input empty and never drops an unfinished quoted value', () => {
    expect(tokenizeRequestCurl('')).toEqual([])
    const command = "curl --data-raw 'unfinished\nvalue"
    expect(tokenizeRequestCurl(command)).toEqual([
      { type: 'plain', text: 'curl --data-raw ' }, { type: 'string', text: "'unfinished\nvalue" },
    ])
  })
})
