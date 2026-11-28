import DOMPurify from 'dompurify'

const safeStyles = {
  color: /^(#[\da-f]{3,8}|rgba?\([\d\s.,%]+\)|hsla?\([\d\s.,%]+\)|[a-z]+)$/i,
  'background-color': /^(#[\da-f]{3,8}|rgba?\([\d\s.,%]+\)|hsla?\([\d\s.,%]+\)|[a-z]+)$/i,
  'font-size': /^\d+(\.\d+)?(px|em|rem|%)$/,
  'font-weight': /^(normal|bold|[1-9]00)$/,
  'font-style': /^(normal|italic|oblique)$/,
  'text-align': /^(left|right|center|justify)$/,
  'text-decoration': /^(none|underline|line-through)( (underline|line-through))?$/,
  'line-height': /^\d+(\.\d+)?(px|em|rem|%)?$/,
  'text-indent': /^\d+(\.\d+)?(px|em|rem)$/,
  width: /^\d+(\.\d+)?(px|%)$/,
  height: /^\d+(\.\d+)?(px|%)$/,
}

// Keep the editor's document structure while limiting content to inert rich text.
export function cleanRequirementHtml(value) {
  const fragment = DOMPurify.sanitize(String(value || ''), {
    RETURN_DOM_FRAGMENT: true,
    ALLOWED_TAGS: ['p', 'div', 'span', 'br', 'hr', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'strong', 'b', 'em', 'i', 'u', 's', 'del', 'blockquote', 'pre', 'code', 'ul', 'ol', 'li', 'table', 'thead', 'tbody', 'tr', 'td', 'th', 'a', 'img'],
    ALLOWED_ATTR: ['href', 'src', 'alt', 'title', 'colspan', 'rowspan', 'width', 'height', 'style', 'data-w-e-type', 'data-w-e-is-void', 'data-w-e-is-inline', 'data-language'],
    ALLOW_DATA_ATTR: false,
  })
  fragment.querySelectorAll('[style]').forEach(element => {
    const cleanStyle = document.createElement('span').style
    for (const [property, pattern] of Object.entries(safeStyles)) {
      const cssValue = element.style.getPropertyValue(property).trim()
      if (pattern.test(cssValue)) cleanStyle.setProperty(property, cssValue)
    }
    if (cleanStyle.cssText) element.setAttribute('style', cleanStyle.cssText)
    else element.removeAttribute('style')
  })
  fragment.querySelectorAll('a').forEach(link => {
    const href = link.getAttribute('href') || ''
    if (!/^(https?:\/\/|mailto:|tel:|\/[^/]|#)/i.test(href)) link.removeAttribute('href')
    link.setAttribute('target', '_blank')
    link.setAttribute('rel', 'noopener noreferrer')
  })
  fragment.querySelectorAll('img').forEach(img => {
    const src = img.getAttribute('src') || ''
    if (!/^(https?:\/\/|\/[^/]|data:image\/(png|jpe?g|gif|webp);base64,)/i.test(src)) img.remove()
  })
  const container = document.createElement('div')
  container.append(fragment)
  return container.innerHTML
}

export function hasRequirementContent(value) {
  const container = document.createElement('div')
  container.innerHTML = cleanRequirementHtml(value)
  return Boolean(container.textContent.trim() || container.querySelector('img,hr,table'))
}
