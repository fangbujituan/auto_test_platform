// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { cleanRequirementHtml, hasRequirementContent } from './requirementRichText'

function render(value) {
  const element = document.createElement('div')
  element.innerHTML = cleanRequirementHtml(value)
  return element
}

describe('requirement rich text', () => {
  it('preserves supported formatting, table structure and editor image metadata', () => {
    const content = render('<h2>验收标准</h2><p style="text-align: center; color: #3370ff; background-color: rgb(240, 244, 255); font-size: 16px; line-height: 1.75"><strong>关键路径</strong><em>说明</em><u>重点</u></p><ul><li>条件一</li></ul><table><tbody><tr><th colspan="2">字段</th></tr><tr><td>名称</td><td>值</td></tr></tbody></table><img src="/uploads/diagram.png" alt="流程图" data-w-e-type="image" data-w-e-is-void="" data-w-e-is-inline="" style="width: 50%">')
    expect(content.querySelector('h2')?.textContent).toBe('验收标准')
    expect(content.querySelector('strong')?.textContent).toBe('关键路径')
    expect(content.querySelector('ul li')?.textContent).toBe('条件一')
    expect(content.querySelector('th')?.getAttribute('colspan')).toBe('2')
    expect(content.querySelector('p').style.textAlign).toBe('center')
    expect(content.querySelector('p').style.color).toBe('rgb(51, 112, 255)')
    expect(content.querySelector('p').style.backgroundColor).toBe('rgb(240, 244, 255)')
    expect(content.querySelector('p').style.fontSize).toBe('16px')
    expect(content.querySelector('p').style.lineHeight).toBe('1.75')
    expect(content.querySelector('img')?.getAttribute('data-w-e-type')).toBe('image')
    expect(content.querySelector('img')?.style.width).toBe('50%')
  })

  it('removes executable markup, event handlers, embedded surfaces and DOM clobbering attributes', () => {
    const content = render('<script>alert(1)</script><svg onload="alert(1)"><a href="javascript:alert(1)">bad</a></svg><iframe src="https://example.com"></iframe><object data="https://example.com"></object><form id="location"><input name="cookie"></form><p id="document" name="body" data-secret="value" onclick="alert(1)">保留文本</p><img src="https://example.com/image.png" onerror="alert(1)" srcset="https://example.com/tracker.png 2x">')
    expect(content.querySelector('script,svg,iframe,object,form,input')).toBeNull()
    expect(content.querySelector('[onclick],[onerror],[id],[name],[data-secret],[srcset]')).toBeNull()
    expect(content.querySelector('p')?.textContent).toBe('保留文本')
    expect(content.querySelector('img')?.getAttribute('src')).toBe('https://example.com/image.png')
  })

  it('keeps safe text styles while removing positioning, CSS URLs and custom properties', () => {
    const content = render('<p style="position: fixed; inset: 0; z-index: 99999; background-image: url(https://example.com/pixel); color: red; font-weight: bold; text-decoration: underline; --secret: 42; width: 80%; height: 200px">说明</p><span style="color: var(--secret); font-size: calc(1px + 100vw)">正文</span>')
    const style = content.querySelector('p').style
    expect(style.color).toBe('red')
    expect(style.fontWeight).toBe('bold')
    expect(style.textDecoration).toBe('underline')
    expect(style.width).toBe('80%')
    expect(style.height).toBe('200px')
    expect(style.position).toBe('')
    expect(style.backgroundImage).toBe('')
    expect(style.getPropertyValue('--secret')).toBe('')
    expect(content.querySelector('span')?.hasAttribute('style')).toBe(false)
  })

  it('limits links to allowed destinations and protects the opener for surviving links', () => {
    const content = render('<a href="javascript:alert(1)">script</a><a href="java&#x09;script:alert(1)">encoded</a><a href="data:text/html,evil">data</a><a href="file:///tmp/a">file</a><a href="//example.com/a">protocol relative</a><a href="https://example.com/a">web</a><a href="/projects/1">relative</a><a href="#heading">anchor</a><a href="mailto:user@example.com">mail</a><a href="tel:123456">phone</a>')
    const links = [...content.querySelectorAll('a')]
    expect(links.slice(0, 5).every(link => !link.hasAttribute('href'))).toBe(true)
    expect(links.slice(5).map(link => link.getAttribute('href'))).toEqual(['https://example.com/a', '/projects/1', '#heading', 'mailto:user@example.com', 'tel:123456'])
    expect(links.every(link => link.target === '_blank' && link.rel === 'noopener noreferrer')).toBe(true)
  })

  it('allows raster images and removes scripts, SVG data images and unsupported sources', () => {
    const content = render('<img src="javascript:alert(1)"><img src="data:image/svg+xml;base64,PHN2Zz4="><img src="data:text/html;base64,eA=="><img src="blob:local"><img src="//example.com/a.png"><img src="https://example.com/a.png"><img src="/uploads/a.png"><img src="data:image/png;base64,aGVsbG8=">')
    expect([...content.querySelectorAll('img')].map(img => img.getAttribute('src'))).toEqual(['https://example.com/a.png', '/uploads/a.png', 'data:image/png;base64,aGVsbG8='])
  })

  it('identifies empty editor documents without hiding image-only descriptions', () => {
    for (const empty of ['', null, '<p><br></p>', '<p>&nbsp; </p>', '<script>alert(1)</script>']) expect(hasRequirementContent(empty)).toBe(false)
    expect(hasRequirementContent('<p>验收</p>')).toBe(true)
    expect(hasRequirementContent('<img src="/uploads/a.png">')).toBe(true)
    expect(hasRequirementContent('<table><tr><td></td></tr></table>')).toBe(true)
  })

  it('is stable over repeated sanitation of editor content', () => {
    const once = cleanRequirementHtml('<p style="color: #3370ff; text-align: center"><a href="https://example.com" target="_self">正文</a></p><img src="/a.png" data-w-e-type="image" style="width: 50%">')
    expect(cleanRequirementHtml(once)).toBe(once)
  })
})
