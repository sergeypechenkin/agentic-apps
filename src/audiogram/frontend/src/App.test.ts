import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import App from './App'

describe('digitization workspace', () => {
  it('presents a real import workflow without implying illustrative points are recognized data', () => {
    const html = renderToStaticMarkup(createElement(App))
    expect(html).toContain('Skip to workspace')
    expect(html).toContain('id="workspace"')
    expect(html).toContain('aria-label="Digitization workflow"')
    expect(html).toContain('aria-current="step"')
    expect(html).toContain('aria-label="Upload audiogram image"')
    expect(html).toContain('Choose an audiogram scan')
    expect(html).toContain('Illustration only. Your measurements come from your scan.')
    expect(html).toContain('How digitization works')
    expect(html).not.toContain('source-marker')
    expect(html).not.toContain('recognized / placed markers')
  })
})
