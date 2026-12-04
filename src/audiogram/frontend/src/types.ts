export type Position = { x: number; y: number }
export type Anchor = { position: number; hz: number }
export type LevelAnchor = { position: number; db: number }
export type Chart = {
  id: string
  label: string
  corners: Position[]
  top_db: number
  bottom_db: number
  anchors: Anchor[]
  frequency_interpolation: 'linear' | 'logarithmic'
  level_anchors: LevelAnchor[]
  calibration_confirmed: boolean
}
export type Series = {
  id: string
  chart_id: string
  label: string
  ear: 'right' | 'left' | 'unknown'
  conduction: 'air' | 'bone' | 'unknown'
  masking: 'masked' | 'unmasked' | 'unknown'
}
export type SourcePoint = {
  id: string
  series_id: string
  source: Position
  response: 'measured' | 'no_response' | 'unreadable'
  reviewed: boolean
  note: string
}
export type Point = SourcePoint & {
  frequency_hz: number | null
  raw_frequency_hz: number | null
  intensity_db: number | null
  raw_intensity_db: number | null
  rectified: Position | null
  issues: string[]
}
export type Proposals = { charts: Chart[]; series: Series[]; points: SourcePoint[]; warnings: string[] }
export type Measurement = Omit<Proposals, 'points'> & { points: Point[] }
export type Prepared = {
  width: number
  height: number
  image_data_url: string
  grid_candidates: { corners: Position[]; horizontal_lines: number; vertical_lines: number;
    horizontal_ticks: number[]; vertical_ticks: number[] }[]
}
export type Analysis = Prepared & Measurement

export function proposals(data: Measurement): Proposals {
  return {
    charts: structuredClone(data.charts), series: structuredClone(data.series), warnings: [...data.warnings],
    points: data.points.map(({ id, series_id, source, response, reviewed, note }) =>
      ({ id, series_id, source: { ...source }, response, reviewed, note })),
  }
}

export function needsReview(point: Point, series: Series | undefined, chart: Chart | undefined) {
  return !point.reviewed || !chart?.calibration_confirmed || !series
    || series.ear === 'unknown' || series.conduction === 'unknown' || series.masking === 'unknown'
    || point.response === 'unreadable' || point.frequency_hz === null || point.intensity_db === null
    || point.issues.some(issue => !issue.startsWith('Intensity rounded') && !issue.startsWith('Frequency rounded')
      && !issue.startsWith('Marker within 0.5%'))
}
