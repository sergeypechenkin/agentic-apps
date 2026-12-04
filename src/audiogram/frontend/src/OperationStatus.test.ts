import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import { duration, OperationStatus, type Operation } from './OperationStatus'

function render(changes: Partial<Operation> = {}) {
  return renderToStaticMarkup(createElement(OperationStatus, {
    operation: { id: 1, kind: 'recognize', state: 'running', startedAt: Date.now() - 65000, ...changes },
    onCancel() {},
  }))
}

describe('operation status', () => {
  it.each([[0, '0:00'], [59000, '0:59'], [60000, '1:00'], [225000, '3:45'], [-1000, '0:00']])(
    'formats elapsed milliseconds %i as %s', (milliseconds, expected) => {
      expect(duration(milliseconds)).toBe(expected)
    },
  )
  it('shows the current operation, next step and live timer without inventing an ETA', () => {
    const html = render()
    expect(html).toContain('Recognizing and calibrating')
    expect(html).toContain('Display the recognized table')
    expect(html).toContain('Started')
    expect(html).toContain('1:05')
    expect(html).toContain('role="timer"')
    expect(html).toContain('aria-live="off"')
    expect(html).toContain('not an estimated finish time')
    expect(html).toContain('Cancel recognition')
  })
  it.each(['prepare', 'measure'] as const)('describes the actual %s operation without a recognition timer', kind => {
    const html = render({ kind })
    expect(html).toContain('IN PROGRESS')
    expect(html).toContain('Next:')
    expect(html).not.toContain('Cancel recognition')
    expect(html).not.toContain('3:45')
  })
  it('retains final duration and gives the review action after success', () => {
    const html = render({ state: 'complete', startedAt: 1000, finishedAt: 126000 })
    expect(html).toContain('Recognition complete')
    expect(html).toContain('2:05')
    expect(html).toContain('Duration')
    expect(html).toContain('Check the source markers')
    expect(html).not.toContain('Cancel recognition')
  })
  it.each(['failed', 'cancelled'] as const)('preserves an explicit %s state instead of success', state => {
    const html = render({ state, startedAt: 1000, finishedAt: 6000 })
    expect(html).toContain(`Recognition ${state}`)
    expect(html).toContain('Existing data and edits are unchanged')
    expect(html).toContain('0:05')
    expect(html).not.toContain('Recognition complete')
  })
})
