/**
 * Split generated shell commands into text spans without rewriting any bytes.
 * Single quotes are literal; double quotes and unquoted text honor backslash
 * escapes so shell-escaped apostrophes do not start a spurious string token.
 * Consumers must render token.text as text, never as HTML.
 */
export function tokenizeRequestCurl(command) {
  if (!command) return []
  const tokens = []
  let index = 0
  let plainStart = 0

  while (index < command.length) {
    const character = command[index]
    if (character === '\\') {
      index += index + 1 < command.length ? 2 : 1
      continue
    }
    if (character !== "'" && character !== '"') {
      index++
      continue
    }

    if (index > plainStart) tokens.push({ type: 'plain', text: command.slice(plainStart, index) })
    const quoteStart = index++
    while (index < command.length) {
      if (character === '"' && command[index] === '\\' && index + 1 < command.length) {
        index += 2
      } else if (command[index++] === character) {
        break
      }
    }
    tokens.push({ type: 'string', text: command.slice(quoteStart, index) })
    plainStart = index
  }

  if (plainStart < command.length) tokens.push({ type: 'plain', text: command.slice(plainStart) })
  return tokens
}
