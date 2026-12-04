import { describe, expect, it } from 'vitest'
import { levelAt, positionAt, sourceAt, standardAnchors } from './geometry'
import { needsReview, type Analysis, type Chart } from './types'
import { toCSV } from './exports'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { Audiogram } from './Audiogram'

const chart: Chart = {
  id: 'c1', label: 'Chart 1', top_db: -10, bottom_db: 120,
  corners: [{ x: 100, y: 100 }, { x: 700, y: 100 }, { x: 700, y: 880 }, { x: 100, y: 880 }],
  anchors: standardAnchors(), frequency_interpolation: 'logarithmic', level_anchors: [], calibration_confirmed: true,
}
function data(): Analysis {
  return {
    width: 800, height: 950, image_data_url: '', grid_candidates: [],
    charts: [chart], warnings: [],
    series: [{ id: 's1', chart_id: 'c1', label: 'Right air', ear: 'right', conduction: 'air', masking: 'unmasked' }],
    points: [{ id: 'p1', series_id: 's1', source: { x: 100, y: 460 }, frequency_hz: 130, raw_frequency_hz: 125,
      intensity_db: 50, raw_intensity_db: 50, rectified: { x: 0, y: .46 },
      response: 'measured', reviewed: true, issues: [], note: '' }],
  }
}
describe('calibrated source positioning', () => {
  it('maps table values back to source pixels', () => {
    expect(positionAt(chart, 1000, 45).x).toBeCloseTo(400)
    expect(positionAt(chart, 1000, 45).y).toBeCloseTo(430)
    expect(positionAt(chart, 125, -10)).toEqual({ x: 100, y: 100 })
  })
  it('maps perspective chart boundaries exactly', () => {
    const perspective = { ...chart, corners: [{ x: 70, y: 130 }, { x: 720, y: 75 }, { x: 790, y: 850 }, { x: 110, y: 920 }] }
    for (const [x, y, index] of [[0, 0, 0], [1, 0, 1], [1, 1, 2], [0, 1, 3]]) {
      const source = sourceAt(perspective, x, y)
      expect(source.x).toBeCloseTo(perspective.corners[index].x)
      expect(source.y).toBeCloseTo(perspective.corners[index].y)
    }
  })
  it('supports unequal source positions and rejects extrapolation', () => {
    const modified = { ...chart, anchors: [{ hz: 250, position: 0 }, { hz: 500, position: .4 }, { hz: 8000, position: 1 }] }
    expect(positionAt(modified, 500, 50).x).toBeCloseTo(340)
    expect(() => positionAt(modified, 125, 50)).toThrow('outside')
    expect(() => positionAt(chart, 1000, 130)).toThrow('outside')
  })
  it('does not assume logarithmic spacing on a linear frequency source', () => {
    const linear: Chart = { ...chart, frequency_interpolation: 'linear',
      anchors: [{ hz: 125, position: 0 }, { hz: 8000, position: 1 }] }
    expect(positionAt(linear, 250, 45).x).toBeCloseTo(100 + 125 / 7875 * 600)
    expect(positionAt(linear, 750, 45).x).toBeCloseTo(100 + 625 / 7875 * 600)
    const logarithmic: Chart = { ...linear, frequency_interpolation: 'logarithmic' }
    expect(positionAt(logarithmic, 750, 45).x).toBeCloseTo(100 + Math.log(6) / Math.log(64) * 600)
  })
  it('honors every explicit irregular tick and nonlinear intensity anchor in edits', () => {
    const irregular: Chart = { ...chart, frequency_interpolation: 'linear',
      anchors: [{ hz: 125, position: .05 }, { hz: 500, position: .2 }, { hz: 750, position: .35 },
        { hz: 1000, position: .6 }, { hz: 4000, position: .8 }, { hz: 8000, position: .97 }],
      level_anchors: [{ db: 20, position: .1 }, { db: 60, position: .7 }] }
    expect(positionAt(irregular, 750, 40)).toEqual({ x: 310, y: 412 })
    expect(levelAt(irregular, .4)).toBeCloseTo(40)
    expect(() => levelAt(irregular, 1.1)).toThrow('outside')
  })
  it('does not move an explicitly calibrated intermediate tick to its logarithmic estimate', () => {
    const custom = { ...chart, anchors: [{ hz: 500, position: .2 }, { hz: 750, position: .4 },
      { hz: 1000, position: .6 }] }
    expect(positionAt(custom, 750, 30).x).toBeCloseTo(340)
  })
})
describe('exports and review state', () => {
  it('neutralizes formulas, escapes labels, and preserves numeric negative levels', () => {
    const current = data()
    current.series[0].label = '=HYPERLINK("bad")'
    current.points[0].intensity_db = -5
    const csv = toCSV(current)
    expect(csv).toContain("'=HYPERLINK")
    expect(csv).toContain(',-5,')
    expect(csv).toContain('point_reviewed')
    expect(csv).toContain('calibration_confirmed')
    current.points[0].note = '  =SUM(1,2)'
    expect(toCSV(current)).toContain("'  =SUM(1,2)")
  })
  it('does not serialize null measurements as zero', () => {
    const current = data()
    current.points[0].intensity_db = null
    current.points[0].raw_intensity_db = null
    current.points[0].response = 'unreadable'
    expect(toCSV(current)).toContain('130,125,"","","unreadable"')
    expect(needsReview(current.points[0], current.series[0], chart)).toBe(true)
  })
  it('requires resolved series and calibration even for a checked point', () => {
    const current = data()
    expect(needsReview(current.points[0], current.series[0], chart)).toBe(false)
    expect(needsReview(current.points[0], { ...current.series[0], ear: 'unknown' }, chart)).toBe(true)
    expect(needsReview(current.points[0], current.series[0], { ...chart, calibration_confirmed: false })).toBe(true)
  })
  it('renders the current values and all review information in deterministic SVG', () => {
    const current = data()
    const svg = renderToStaticMarkup(createElement(Audiogram, { data: current, separate: false, selected: null, onSelect() {} }))
    expect(svg).toContain('viewBox=')
    expect(svg).toContain('130 Hz, 50 dB')
    expect(svg).toContain('Not a clinical diagnosis')
    expect(svg).toContain('dB HL')
    current.points[0].intensity_db = 65
    const updated = renderToStaticMarkup(createElement(Audiogram, { data: current, separate: true, selected: null, onSelect() {} }))
    expect(updated).toContain('130 Hz, 65 dB')
    expect(updated).toContain('Right ear')
    expect(updated).toContain('Left ear')
  })
  it('never renders an unreadable point as a threshold or zero', () => {
    const current = data()
    current.points[0].intensity_db = null
    current.points[0].response = 'unreadable'
    const svg = renderToStaticMarkup(createElement(Audiogram, { data: current, separate: false, selected: null, onSelect() {} }))
    expect(svg).not.toContain('role="button"')
  })
  it('retains separate same-ear examination identities in the regenerated chart', () => {
    const current = data()
    current.series.push({ ...current.series[0], id: 's2', label: 'After examination' })
    current.points.push({ ...current.points[0], id: 'p2', series_id: 's2', intensity_db: 20 })
    const svg = renderToStaticMarkup(createElement(Audiogram, { data: current, separate: false, selected: null, onSelect() {} }))
    expect(svg).toContain('S1: Right air')
    expect(svg).toContain('S2: After examination')
    expect(svg).toContain('After examination, 130 Hz, 20 dB')
  })
  it('retains the source frequency for inverse edits while exporting rounded Hz', () => {
    const current = data()
    const point = current.points[0]
    expect(positionAt(chart, point.raw_frequency_hz!, 65)).toEqual({ x: 100, y: 550 })
    expect(toCSV(current)).toContain('frequency_hz","raw_frequency_hz')
    expect(toCSV(current)).toContain('130,125,50,50')
    point.issues = ['Frequency rounded to nearest 10 Hz; source frequency retained.']
    expect(needsReview(point, current.series[0], chart)).toBe(false)
  })
  it('keeps clinical red/right and blue/left symbols without pink selection overlays', () => {
    const current = data()
    current.series.push({ ...current.series[0], id: 's2', ear: 'left', label: 'Left air' })
    current.points.push({ ...current.points[0], id: 'p2', series_id: 's2', frequency_hz: 250, raw_frequency_hz: 250 })
    const svg = renderToStaticMarkup(createElement(Audiogram, {
      data: current, separate: false, selected: 'p1', onSelect() {},
    }))
    expect(svg).toContain('stroke="var(--cp-danger)"')
    expect(svg).toContain('stroke="var(--cp-link)"')
    expect(svg).not.toContain('var(--cp-accent')
    expect(svg).toContain('pointer-events="all"')
    expect(svg).toContain('Right air, 130 Hz, 50 dB')
    expect(svg).toContain('Left air, 250 Hz, 50 dB')
  })
})
