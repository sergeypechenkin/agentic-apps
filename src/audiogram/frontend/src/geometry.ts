import type { Chart, Position } from './types'

export const FREQUENCIES = [125, 250, 500, 750, 1000, 1500, 2000, 3000, 4000, 6000, 8000, 10000, 12000, 16000]
export const MAIN_FREQUENCIES = [125, 250, 500, 1000, 2000, 4000, 8000]

export function sourceAt(chart: Chart, x: number, y: number): Position {
  const [p0, p1, p2, p3] = chart.corners
  const dx1 = p1.x - p2.x, dx2 = p3.x - p2.x
  const dy1 = p1.y - p2.y, dy2 = p3.y - p2.y
  const dx3 = p0.x - p1.x + p2.x - p3.x
  const dy3 = p0.y - p1.y + p2.y - p3.y
  const determinant = dx1 * dy2 - dx2 * dy1
  if (Math.abs(determinant) < 1e-8) throw new Error('Degenerate chart calibration.')
  const g = (dx3 * dy2 - dx2 * dy3) / determinant
  const h = (dx1 * dy3 - dx3 * dy1) / determinant
  const denominator = g * x + h * y + 1
  return {
    x: ((p1.x - p0.x + g * p1.x) * x + (p3.x - p0.x + h * p3.x) * y + p0.x) / denominator,
    y: ((p1.y - p0.y + g * p1.y) * x + (p3.y - p0.y + h * p3.y) * y + p0.y) / denominator,
  }
}

export function positionAt(chart: Chart, hz: number, db: number): Position {
  if (db < chart.top_db || db > chart.bottom_db) throw new Error('Intensity is outside the source chart range.')
  const anchors = [...chart.anchors].sort((a, b) => a.position - b.position)
  const transform = (value: number) => chart.frequency_interpolation === 'linear' ? value : Math.log(value)
  const x = interpolate(transform(hz), anchors.map(a => [transform(a.hz), a.position]))
  if (x === null) throw new Error('Frequency is outside the calibrated source range.')
  const y = interpolate(db, levelPairs(chart).map(([position, value]) => [value, position]))
  if (y === null) throw new Error('Intensity is outside the source chart range.')
  return sourceAt(chart, x, y)
}

function interpolate(value: number, anchors: [number, number][]): number | null {
  for (const [coordinate, result] of anchors) {
    if (Math.abs(value - coordinate) < 1e-9) return result
  }
  for (let index = 0; index < anchors.length - 1; index++) {
    const [x0, y0] = anchors[index], [x1, y1] = anchors[index + 1]
    if (x0 < value && value < x1) return y0 + (y1 - y0) * (value - x0) / (x1 - x0)
  }
  return null
}

function levelPairs(chart: Chart): [number, number][] {
  return [[0, chart.top_db], ...(chart.level_anchors ?? []).filter(a => a.position > 0 && a.position < 1)
    .sort((a, b) => a.position - b.position).map(a => [a.position, a.db] as [number, number]), [1, chart.bottom_db]]
}

export function levelAt(chart: Chart, position: number): number {
  const db = interpolate(position, levelPairs(chart))
  if (db === null) throw new Error('Position is outside the source chart range.')
  return db
}

export function standardAnchors() {
  return MAIN_FREQUENCIES.map((hz, index) => ({ hz, position: index / 6 }))
}
