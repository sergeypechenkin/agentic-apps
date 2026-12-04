import { forwardRef } from 'react'
import { MAIN_FREQUENCIES } from './geometry'
import { needsReview, type Analysis, type Point, type Series } from './types'

const LEFT = 75, TOP = 76, GRID_HEIGHT = 390
const yAt = (db: number) => TOP + (db + 10) / 130 * GRID_HEIGHT
export const seriesColor = (series: Series) => series.ear === 'right'
  ? 'var(--cp-danger)' : series.ear === 'left' ? 'var(--cp-link)' : 'var(--cp-text-soft)'

function Marker({ series, x, y }: { series: Series; x: number; y: number }) {
  const common = { stroke: seriesColor(series), fill: 'none', strokeWidth: 2.2 }
  if (series.conduction === 'unknown' || series.ear === 'unknown' || series.masking === 'unknown') {
    return <path {...common} d={`M${x},${y - 7}l7,7l-7,7l-7,-7Z`} />
  }
  if (series.conduction === 'bone') {
    if (series.masking === 'masked') return <path {...common} d={series.ear === 'right'
      ? `M${x + 5},${y - 7}h-9v14h9` : `M${x - 5},${y - 7}h9v14h-9`} />
    return <path {...common} d={series.ear === 'right'
      ? `M${x + 5},${y - 7}l-10,7l10,7` : `M${x - 5},${y - 7}l10,7l-10,7`} />
  }
  if (series.masking === 'masked') return series.ear === 'right'
    ? <path {...common} d={`M${x},${y - 7}l8,14h-16Z`} />
    : <rect {...common} x={x - 6} y={y - 6} width={12} height={12} />
  return series.ear === 'right'
    ? <circle {...common} cx={x} cy={y} r={6} />
    : <path {...common} d={`M${x - 6},${y - 6}l12,12m-12,0l12,-12`} />
}

type Props = {
  data: Analysis; separate: boolean; selected: string | null
  onSelect: (id: string) => void
}

export const Audiogram = forwardRef<SVGSVGElement, Props>(function Audiogram({ data, separate, selected, onSelect }, ref) {
  const maxHz = Math.max(8000, ...data.points.map(p => p.frequency_hz ?? 0))
  const gridWidth = 510
  const panelWidth = 650
  const panels: { title: string; series: Series[] }[] = separate
    ? [
      { title: 'Right ear', series: data.series.filter(s => s.ear === 'right') },
      { title: 'Left ear', series: data.series.filter(s => s.ear === 'left') },
      ...(data.series.some(s => s.ear === 'unknown')
        ? [{ title: 'Unresolved ear', series: data.series.filter(s => s.ear === 'unknown') }] : []),
    ] : [{ title: 'Both ears', series: data.series }]
  const xAt = (hz: number) => LEFT + Math.log2(hz / 125) / Math.log2(maxHz / 125) * gridWidth
  const extraTicks = [...new Set(data.points.map(p => p.frequency_hz).filter((f): f is number =>
    f !== null && !MAIN_FREQUENCIES.includes(f)))].sort((a, b) => a - b)
  const reviewCount = data.points.filter(p => {
    const s = data.series.find(s => s.id === p.series_id)
    return needsReview(p, s, data.charts.find(c => c.id === s?.chart_id))
  }).length
  const footerY = 552
  const height = footerY + Math.max(1, data.series.length) * 26 + 55
  function plotPoint(point: Point, series: Series) {
    if (point.frequency_hz === null || point.intensity_db === null ||
        point.intensity_db < -10 || point.intensity_db > 120) return null
    const x = xAt(point.frequency_hz), y = yAt(point.intensity_db)
    const review = needsReview(point, series, data.charts.find(c => c.id === series.chart_id))
    return <g key={point.id} role="button" tabIndex={0}
      aria-label={`${series.label}, ${point.frequency_hz} Hz, ${point.response === 'no_response' ? 'no response at ' : ''}${point.intensity_db} dB`}
      onClick={() => onSelect(point.id)}
      onKeyDown={e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); onSelect(point.id) } }}
      className="chart-point">
      <title>{`${series.label}: ${point.frequency_hz} Hz, ${point.intensity_db} dB HL${review ? ' - needs review' : ''}`}</title>
      <circle cx={x} cy={y} r={13} fill="none" stroke="none" pointerEvents="all" aria-hidden="true" />
      {point.id === selected && <circle cx={x} cy={y} r={13} fill="none" stroke="var(--cp-link)" />}
      {review && <circle cx={x} cy={y} r={10} fill="none" stroke="var(--cp-warning)" strokeDasharray="2 3" />}
      <Marker series={series} x={x} y={y} />
      {data.series.filter(s => s.ear === series.ear && s.conduction === series.conduction && s.masking === series.masking).length > 1 &&
        <text x={x + 9} y={y - 9} fontSize={8}>{`S${data.series.indexOf(series) + 1}`}</text>}
      {point.response === 'no_response' && <path d={`M${x + 3},${y + 4}l10,12m-6,-1l6,1l-1,-6`}
        fill="none" stroke={seriesColor(series)} strokeWidth={2} />}
    </g>
  }
  return <svg ref={ref} viewBox={`0 0 ${panelWidth * panels.length} ${height}`}
    role="img" aria-label="Regenerated audiogram from the current measurement table" className="audiogram"
    style={{ minWidth: `${panels.length * 600}px` }}>
    <rect width="100%" height="100%" fill="var(--cp-surface)" />
    <text x={LEFT} y={25} className="svg-heading">Audiogram</text>
    <text x={LEFT} y={46} className="svg-muted">Digitized measurements · {reviewCount ? `${reviewCount} point(s) need review` : 'Review status recorded'} · Not a clinical diagnosis</text>
    {panels.map((panel, index) => <g key={panel.title} transform={`translate(${index * panelWidth},0)`}>
      <text x={LEFT + gridWidth / 2} y={66} textAnchor="middle" className="svg-panel">{panel.title}</text>
      {Array.from({ length: 14 }, (_, i) => i * 10 - 10).map(db => <g key={db}>
        <line x1={LEFT} x2={LEFT + gridWidth} y1={yAt(db)} y2={yAt(db)}
          stroke={db === 0 ? 'var(--cp-border-strong)' : 'var(--cp-border)'} />
        <text x={LEFT - 13} y={yAt(db) + 4} textAnchor="end">{db}</text>
      </g>)}
      {[...MAIN_FREQUENCIES, ...extraTicks].filter(hz => hz <= maxHz).map(hz => <g key={hz}>
        <line x1={xAt(hz)} x2={xAt(hz)} y1={TOP} y2={TOP + GRID_HEIGHT}
          stroke="var(--cp-border)" strokeDasharray={extraTicks.includes(hz) ? '3 4' : undefined} />
        <text x={xAt(hz)} y={TOP + GRID_HEIGHT + (extraTicks.includes(hz) ? 37 : 20)}
          textAnchor="middle" className={extraTicks.includes(hz) ? 'svg-muted' : ''}>{hz}</text>
      </g>)}
      <text x={LEFT + gridWidth / 2} y={TOP + GRID_HEIGHT + 57} textAnchor="middle">Frequency (Hz) · logarithmic scale</text>
      <text transform={`translate(20,${TOP + GRID_HEIGHT / 2}) rotate(-90)`} textAnchor="middle">Hearing level (dB HL)</text>
      {panel.series.map(series => {
        const points = data.points.filter(p => p.series_id === series.id).sort((a, b) =>
          (a.frequency_hz ?? Infinity) - (b.frequency_hz ?? Infinity))
        const duplicates = new Set(points.filter((p, i) =>
          points.some((q, j) => i !== j && p.frequency_hz === q.frequency_hz)).map(p => p.frequency_hz))
        const valid = (p: Point) => p.response === 'measured' && p.frequency_hz !== null &&
          p.intensity_db !== null && p.intensity_db >= -10 && p.intensity_db <= 120 && !duplicates.has(p.frequency_hz)
        return <g key={series.id}>
          {points.slice(1).map((point, i) => {
            const previous = points[i]
            if (!valid(point) || !valid(previous)) return null
            return <line key={`${previous.id}-${point.id}`}
              x1={xAt(previous.frequency_hz!)} y1={yAt(previous.intensity_db!)}
              x2={xAt(point.frequency_hz!)} y2={yAt(point.intensity_db!)}
              stroke={seriesColor(series)} strokeWidth={1.5}
              strokeDasharray={series.conduction === 'bone' ? '5 5' : undefined} opacity={0.7} pointerEvents="none" />
          })}
          {points.map(point => plotPoint(point, series))}
        </g>
      })}
    </g>)}
    <text x={LEFT} y={footerY - 10} className="svg-muted">Dashed halos: review required. Arrows: no response at the plotted level. Lines are visual guides, not extra measurements.</text>
    {data.series.map((series, index) => <g key={series.id} transform={`translate(${LEFT},${footerY + 16 + index * 26})`}>
      <Marker series={series} x={7} y={0} />
      <text x={25} y={4}>{`S${index + 1}: ${series.label || series.id} · ${series.ear} ear · ${series.conduction} · ${series.masking}`}</text>
    </g>)}
    {data.series.length === 0 && <text x={LEFT} y={footerY + 16}>No measurement series yet. Calibrate the source and add markers.</text>}
  </svg>
})
