import { useEffect, useRef, useState, type FormEvent } from 'react'
import { Audiogram, seriesColor } from './Audiogram'
import { OperationStatus, type Operation } from './OperationStatus'
import { FREQUENCIES, levelAt, positionAt, standardAnchors } from './geometry'
import { download, exportChart, exportJSON, toCSV } from './exports'
import { needsReview, proposals, type Analysis, type Chart, type Measurement,
  type Point, type Position, type Prepared, type Proposals, type Series } from './types'

const empty: Measurement = { charts: [], series: [], points: [], warnings: [] }
const errorText = (error: unknown) => error instanceof Error ? error.message : 'The operation failed. Please retry.'
const uid = () => crypto.randomUUID()
const cornerNames = ['Top left', 'Top right', 'Bottom right', 'Bottom left']

async function api<T>(path: string, body: FormData | object, signal?: AbortSignal): Promise<T> {
  const response = await fetch(`/api/${path}`, {
    method: 'POST', body: body instanceof FormData ? body : JSON.stringify(body),
    headers: body instanceof FormData ? undefined : { 'Content-Type': 'application/json' },
    signal: signal ? AbortSignal.any([signal, AbortSignal.timeout(path === 'analyze' ? 225000 : 180000)])
      : AbortSignal.timeout(180000),
  })
  if (!response.headers.get('content-type')?.includes('application/json')) {
    throw new Error(`The service returned an unexpected response (HTTP ${response.status}). Retry shortly; your current edits are preserved.`)
  }
  const result = await response.json()
  if (!response.ok) {
    const detail = result.detail
    throw new Error(typeof detail === 'string' ? detail : 'Invalid calibration or input. Check coordinates, axis values, and series references.')
  }
  return result as T
}

function CalibrationEditor({ chart, onSave, onPick, onRemove }: {
  chart: Chart; onSave: (chart: Chart) => void; onPick: (index: number) => void; onRemove: () => void
}) {
  const [error, setError] = useState('')
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    try {
      const anchors = String(form.get('anchors')).split(/[\n,]+/).filter(line => line.trim()).map(line => {
        const pieces = line.trim().split(':')
        if (pieces.length !== 2) throw new Error('Use one frequency:position-percent anchor per line.')
        const hz = Number(pieces[0]), position = Number(pieces[1]) / 100
        if (!Number.isInteger(hz) || !Number.isFinite(position)) throw new Error('Anchor values must be numeric.')
        return { hz, position }
      })
      const levels = String(form.get('levels')).split(/[\n,]+/).filter(line => line.trim()).map(line => {
        const pieces = line.trim().split(':')
        const db = Number(pieces[0]), position = Number(pieces[1]) / 100
        if (pieces.length !== 2 || !Number.isFinite(db) || !Number.isFinite(position)) {
          throw new Error('Use numeric dB:position-percent intensity anchors.')
        }
        return { db, position }
      })
      const interpolation = form.get('interpolation')
      if (interpolation !== 'linear' && interpolation !== 'logarithmic') throw new Error('Choose the source frequency interpolation.')
      setError('')
      onSave({
        ...chart, label: String(form.get('label')),
        top_db: Number(form.get('top')), bottom_db: Number(form.get('bottom')),
        corners: cornerNames.map((_, i) => ({ x: Number(form.get(`x${i}`)), y: Number(form.get(`y${i}`)) })),
        anchors, frequency_interpolation: interpolation, level_anchors: levels,
        calibration_confirmed: form.has('confirmed'),
      })
    } catch (reason) { setError(errorText(reason)) }
  }
  return <form onSubmit={submit} className="calibration">
    <div className="section-heading">
      <strong>{chart.label || 'Source chart'}</strong>
      <span className={`badge ${chart.calibration_confirmed ? 'success' : 'warning'}`}>
        {chart.calibration_confirmed ? 'Calibration confirmed' : 'Check calibration'}
      </span>
    </div>
    <label>Chart label<input name="label" defaultValue={chart.label} maxLength={160} required /></label>
    <div className="two-col">
      <label>Top grid boundary (dB)<input name="top" type="number" min={-30} max={130} defaultValue={chart.top_db} required /></label>
      <label>Bottom grid boundary (dB)<input name="bottom" type="number" min={-20} max={140} defaultValue={chart.bottom_db} required /></label>
    </div>
    <p className="hint">Pick grid corners on the scan, not page corners. Clockwise: top left, top right, bottom right, bottom left.</p>
    {chart.corners.map((corner, index) => <div className="corner-row" key={index}>
      <button type="button" onClick={() => onPick(index)} aria-label={`Pick ${cornerNames[index]} corner of ${chart.label}`}>{cornerNames[index]}</button>
      <label><span className="sr-only">{cornerNames[index]} X</span><input name={`x${index}`} type="number" min={0} step="any" defaultValue={corner.x} required /></label>
      <label><span className="sr-only">{cornerNames[index]} Y</span><input name={`y${index}`} type="number" min={0} step="any" defaultValue={corner.y} required /></label>
    </div>)}
    <label>Frequency anchors (Hz : horizontal position %)
      <textarea name="anchors" rows={5} defaultValue={chart.anchors.map(a => `${a.hz}:${+(a.position * 100).toFixed(3)}`).join('\n')} required />
    </label>
    <p className="hint">0% and 100% are the left/right grid edges. Use actual printed tick positions; intermediate ticks may be unevenly spaced.</p>
    <label>Between source frequency ticks<select name="interpolation" defaultValue={chart.frequency_interpolation}>
      <option value="linear">Linear Hz between anchors</option>
      <option value="logarithmic">Logarithmic Hz between anchors</option>
    </select></label>
    <p className="hint">This controls the scanned source only. Add every labeled intermediate tick for an irregular scale; the clean chart always uses a logarithmic display.</p>
    <label>Intensity anchors (dB : vertical position %), optional
      <textarea name="levels" rows={5} defaultValue={(chart.level_anchors ?? []).map(a => `${a.db}:${+(a.position * 100).toFixed(3)}`).join('\n')} />
    </label>
    <p className="hint">0% is the top grid edge and 100% the bottom. Blank uses linear top/bottom dB; add intermediate anchors for nonlinear or uneven source spacing.</p>
    <label className="check"><input name="confirmed" type="checkbox" defaultChecked={chart.calibration_confirmed} />I checked the grid range, corners, and frequency anchors.</label>
    {error && <p role="alert" className="error">{error}</p>}
    <div className="actions"><button className="primary" type="submit">Apply calibration</button><button type="button" onClick={onRemove}>Remove chart</button></div>
  </form>
}

export default function App() {
  const [data, setData] = useState<Analysis | null>(null)
  const [original, setOriginal] = useState<Analysis | null>(null)
  const [file, setFile] = useState<File | null>(null)
  const [operation, setOperation] = useState<Operation | null>(null)
  const busy = operation?.state === 'running'
  const [error, setError] = useState('')
  const [selected, setSelected] = useState<string | null>(null)
  const [activeSeries, setActiveSeries] = useState('')
  const [separate, setSeparate] = useState(false)
  const [mode, setMode] = useState<'inspect' | 'add' | 'move'>('inspect')
  const [pickCorner, setPickCorner] = useState<{ chart: string; index: number } | null>(null)
  const [configured, setConfigured] = useState<boolean | null>(null)
  const [calibrationOpen, setCalibrationOpen] = useState(false)
  const [pendingRemoval, setPendingRemoval] = useState<{ kind: 'point' | 'chart'; id: string } | null>(null)
  const [clearPending, setClearPending] = useState(false)
  const [recognizePending, setRecognizePending] = useState(false)
  const svg = useRef<SVGSVGElement>(null)
  const activeRequest = useRef<AbortController | null>(null)
  const version = useRef(0)
  const sourceView = useRef<SVGSVGElement>(null)

  function beginOperation(kind: Operation['kind']) {
    const id = ++version.current
    setOperation({ id, kind, state: 'running', startedAt: Date.now() })
    setError('')
    return id
  }
  function finishOperation(id: number, state: Operation['state']) {
    setOperation(previous => previous?.id === id
      ? { ...previous, state, finishedAt: Date.now() } : previous)
  }

  useEffect(() => {
    const controller = new AbortController()
    fetch('/api/health', { signal: controller.signal }).then(response => {
      if (!response.ok) throw new Error('The audiogram API is unavailable.')
      return response.json()
    }).then(health => setConfigured(health.recognition_configured))
      .catch(reason => { if (!controller.signal.aborted) setError(errorText(reason)) })
    return () => { controller.abort(); activeRequest.current?.abort() }
  }, [])
  useEffect(() => {
    if (!data) return
    const leave = (event: BeforeUnloadEvent) => { event.preventDefault() }
    window.addEventListener('beforeunload', leave)
    return () => window.removeEventListener('beforeunload', leave)
  }, [data])
  useEffect(() => {
    if (selected) document.getElementById(`row-${selected}`)?.scrollIntoView({ block: 'nearest', behavior: 'smooth' })
  }, [selected])

  async function commit(next: Proposals) {
    if (!data) return
    const current = beginOperation('measure')
    try {
      const result = await api<Measurement>('measure', { ...next, width: data.width, height: data.height })
      if (version.current === current) { setData({ ...data, ...result }); finishOperation(current, 'complete') }
    } catch (reason) {
      if (version.current === current) { setError(errorText(reason)); finishOperation(current, 'failed') }
    }
  }
  async function loadFile(next: File) {
    activeRequest.current?.abort()
    const controller = new AbortController()
    activeRequest.current = controller
    const current = beginOperation('prepare')
    try {
      const form = new FormData(); form.append('file', next)
      const prepared = await api<Prepared>('prepare', form, controller.signal)
      if (controller.signal.aborted || version.current !== current) return
      setFile(next); setData({ ...prepared, ...empty }); setOriginal(null)
      setSelected(null); setActiveSeries(''); setPickCorner(null); setMode('inspect')
      setCalibrationOpen(false)
      finishOperation(current, 'complete')
    } catch (reason) {
      if (version.current === current) {
        setError(errorText(reason)); finishOperation(current, controller.signal.aborted ? 'cancelled' : 'failed')
      }
    }
  }
  async function recognize() {
    if (!file) return
    const controller = new AbortController()
    activeRequest.current?.abort(); activeRequest.current = controller
    const current = beginOperation('recognize')
    const timeout = setTimeout(() => controller.abort(new Error('Recognition timed out. Retry or digitize manually.')), 225000)
    try {
      const form = new FormData(); form.append('file', file)
      const result = await api<Analysis>('analyze', form, controller.signal)
      if (controller.signal.aborted || version.current !== current) return
      setData(result); setOriginal(structuredClone(result))
      setActiveSeries(result.series[0]?.id ?? ''); setSelected(result.points[0]?.id ?? null)
      setCalibrationOpen(result.charts.length === 0); setMode('inspect'); setPickCorner(null)
      finishOperation(current, 'complete')
    } catch (reason) {
      if (version.current === current) {
        const timedOut = controller.signal.aborted && controller.signal.reason?.name !== 'AbortError'
        setError(controller.signal.aborted
          ? timedOut ? 'Recognition timed out. The existing data is unchanged.'
            : 'Recognition cancelled. The existing data is unchanged.' : errorText(reason))
        finishOperation(current, controller.signal.aborted && !timedOut ? 'cancelled' : 'failed')
      }
    } finally { clearTimeout(timeout) }
  }
  function updatePoint(point: Point, changes: Partial<Point>) {
    if (!data) return
    const next = proposals(data)
    next.points = next.points.map(p => p.id === point.id ? {
      ...p, ...changes, reviewed: changes.reviewed ?? false,
    } : p)
    void commit(next)
  }
  function changeValue(point: Point, hz: number, db: number) {
    if (!data) return
    const series = data.series.find(s => s.id === point.series_id)
    const chart = data.charts.find(c => c.id === series?.chart_id)
    if (!chart) return
    try { updatePoint(point, { source: positionAt(chart, hz, db) }) }
    catch (reason) { setError(errorText(reason)) }
  }
  function addChart() {
    if (!data) return
    const index = data.charts.length
    const candidate = data.grid_candidates[index]
    const chart: Chart = {
      id: uid(), label: `Chart ${index + 1}`, top_db: -10, bottom_db: 120,
      corners: candidate?.corners ?? [
        { x: data.width * .15, y: data.height * .15 }, { x: data.width * .85, y: data.height * .15 },
        { x: data.width * .85, y: data.height * .85 }, { x: data.width * .15, y: data.height * .85 },
      ],
      anchors: standardAnchors(), frequency_interpolation: 'linear', level_anchors: [], calibration_confirmed: false,
    }
    const series: Series = { id: uid(), chart_id: chart.id, label: `Series ${data.series.length + 1}`,
      ear: 'unknown', conduction: 'unknown', masking: 'unknown' }
    const next = proposals(data)
    next.charts.push(chart); next.series.push(series)
    setActiveSeries(series.id); setCalibrationOpen(true)
    void commit(next)
  }
  function sourceClick(event: React.MouseEvent<SVGSVGElement>) {
    if (!data || busy || !sourceView.current) return
    const matrix = sourceView.current.getScreenCTM()
    if (!matrix) return
    const position = new DOMPoint(event.clientX, event.clientY).matrixTransform(matrix.inverse())
    const source = { x: Math.max(0, Math.min(data.width, position.x)), y: Math.max(0, Math.min(data.height, position.y)) }
    if (pickCorner) {
      const next = proposals(data)
      next.charts = next.charts.map(chart => chart.id === pickCorner.chart ? {
        ...chart, corners: chart.corners.map((p, i) => i === pickCorner.index ? source : p), calibration_confirmed: false,
      } : chart)
      setPickCorner(null); void commit(next); return
    }
    if (mode === 'move' && selected) {
      const point = data.points.find(p => p.id === selected)
      if (point) updatePoint(point, { source })
      setMode('inspect'); return
    }
    if (mode !== 'add') return
    if (!activeSeries) { setError('Add or select a measurement series before placing markers.'); return }
    const next = proposals(data), id = uid()
    next.points.push({ id, series_id: activeSeries, source, response: 'measured', reviewed: false, note: 'Manually placed marker.' })
    setSelected(id); void commit(next)
  }
  function removePending() {
    if (!data || !pendingRemoval) return
    const next = proposals(data)
    if (pendingRemoval.kind === 'point') next.points = next.points.filter(p => p.id !== pendingRemoval.id)
    else {
      const ids = new Set(next.series.filter(s => s.chart_id === pendingRemoval.id).map(s => s.id))
      next.charts = next.charts.filter(c => c.id !== pendingRemoval.id)
      next.series = next.series.filter(s => !ids.has(s.id))
      next.points = next.points.filter(p => !ids.has(p.series_id))
      if (ids.has(activeSeries)) setActiveSeries(next.series[0]?.id ?? '')
    }
    setPendingRemoval(null); setSelected(null); void commit(next)
  }
  function changeSeries(series: Series, changes: Partial<Series>) {
    if (!data) return
    const next = proposals(data)
    next.series = next.series.map(s => s.id === series.id ? { ...s, ...changes } : s)
    next.points = next.points.map(p => p.series_id === series.id ? { ...p, reviewed: false } : p)
    void commit(next)
  }
  const reviewCount = data?.points.filter(point => {
    const series = data.series.find(s => s.id === point.series_id)
    return needsReview(point, series, data.charts.find(c => c.id === series?.chart_id))
  }).length ?? 0
  const chosenPoint = data?.points.find(p => p.id === selected)
  const editedCount = data && original ? data.points.filter(p => {
    const initial = original.points.find(q => q.id === p.id)
    return !initial || JSON.stringify(p.source) !== JSON.stringify(initial.source) ||
      p.series_id !== initial.series_id || p.response !== initial.response
  }).length : 0
  const workflowStep = operation?.kind === 'recognize' && busy ? 2 : data?.points.length ? 3 : file ? 2 : 1
  return <div className="app">
    <a className="skip-link" href="#workspace">Skip to workspace</a>
    <header className="app-header">
      <div className="header-inner">
        <div className="brand">
          <svg className="brand-icon" viewBox="0 0 40 40" fill="none" aria-hidden="true">
            <path d="M8 18v4m6-10v16m6-21v26m6-21v16m6-10v4" stroke="currentColor" strokeWidth="3" strokeLinecap="round" />
          </svg>
          <div><h1>Audiogram <span>Studio</span></h1><p>SCAN DIGITIZATION</p></div>
        </div>
        <nav aria-label="Digitization workflow">
          <ol className="workflow-steps">
            {['Import', 'Digitize', 'Review & export'].map((step, index) => <li key={step}
              className={workflowStep > index + 1 ? 'done' : ''}
              aria-current={workflowStep === index + 1 ? 'step' : undefined}>
              <span className="workflow-number">{workflowStep > index + 1 ? '✓' : `0${index + 1}`}</span>
              <span>{step}</span>
            </li>)}
          </ol>
        </nav>
        <span className="session-label"><span aria-hidden="true" />Session only <small>Anonymized pilot</small></span>
      </div>
    </header>
    <main id="workspace" tabIndex={-1}>
      <div className="intro"><div><p className="eyebrow">DIGITIZATION WORKSPACE</p>
        <h2>{data?.charts.length ? 'Review your audiogram.' : 'Digitize an audiogram.'}</h2>
        <p>{data?.charts.length ? 'The original scan and every extracted point, side by side.'
          : 'Turn a scanned chart into editable measurements and a clear, precise audiogram.'}</p></div>
        <div className="workspace-caption"><span>ORIGINAL → MEASUREMENTS → AUDIOGRAM</span><small>Source-linked. Yours to verify.</small></div>
      </div>
      <section aria-label="Scan import" className={`upload card ${data ? 'has-scan' : 'upload-hero'}`}>
        <div className="upload-main">
          <label className="upload-label"><span className="upload-symbol" aria-hidden="true">
            <svg viewBox="0 0 32 32" fill="none"><path d="M16 21V6m-6 6 6-6 6 6M6 21v5h20v-5" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" /></svg>
          </span>
            <span className="upload-copy"><span className="eyebrow">{file ? 'SOURCE IMAGE' : '01 / START WITH YOUR SOURCE'}</span>
              <strong>{file ? 'Replace scan' : 'Choose an audiogram scan'}</strong>
              <small>{file ? file.name : 'Click to select an image from your device'}</small>
              {!data && <span className="file-formats"><span>PNG</span><span>JPEG</span><span>WebP</span><small>Up to 12 MiB</small></span>}
            </span>
            <input aria-label="Upload audiogram image" type="file" accept="image/png,image/jpeg,image/webp" disabled={!!busy}
              onChange={e => { const next = e.target.files?.[0]; if (next) void loadFile(next); e.target.value = '' }} />
          </label>
          <div className="upload-actions">
            <div className="actions">
              <button className="primary" disabled={!file || !!busy || configured === false}
                onClick={() => data?.charts.length ? setRecognizePending(true) : void recognize()}>Recognize scan <span aria-hidden="true">↗</span></button>
              {data && <button className="quiet" disabled={!!busy} onClick={() => setClearPending(true)}>Clear session</button>}
            </div>
            {!data && <p className="hint">Anonymized images only. Nothing is saved between sessions.</p>}
          </div>
        </div>
        {!data && <aside className="upload-guide" aria-label="Workflow illustration">
          <div className="guide-heading"><span className="eyebrow">BUILT FOR THE DETAILS</span><span className="guide-symbol" aria-hidden="true">↗</span></div>
          <h3>One scan.<br /> Every point in focus.</h3>
          <p>Separate ears, conduction types and examination series. Always linked to the original.</p>
          <svg className="guide-chart" viewBox="0 0 360 150" fill="none" aria-hidden="true">
            {[20, 50, 80, 110, 140].map(y => <path key={y} d={`M16 ${y}H344`} stroke="var(--cp-border)" />)}
            {[16, 70, 125, 180, 235, 290, 344].map(x => <path key={x} d={`M${x} 20V140`} stroke="var(--cp-border)" />)}
            <path d="m16 50 54 0 55 30 55 0 55 30 55-30 54-30" stroke="var(--cp-danger)" strokeWidth="1.5" />
            {[[16,50],[70,50],[125,80],[180,80],[235,110],[290,80],[344,50]].map(([x,y]) =>
              <circle key={x} cx={x} cy={y} r="4" fill="var(--cp-surface)" stroke="var(--cp-danger)" strokeWidth="1.5" />)}
            <path d="m16 80 54 0 55-30 55 0 55 30 55 30 54-30" stroke="var(--cp-link)" strokeWidth="1.5" />
            {[[16,80],[70,80],[125,50],[180,50],[235,80],[290,110],[344,80]].map(([x,y]) =>
              <path key={x} d={`m${x-3} ${y-3} 6 6m-6 0 6-6`} stroke="var(--cp-link)" strokeWidth="1.5" />)}
          </svg>
          <small>Illustration only. Your measurements come from your scan.</small>
        </aside>}
      </section>
      {configured === false && <div className="notice">Automatic recognition is not configured. You can still calibrate a chart and digitize its markers manually.</div>}
      {operation && <OperationStatus operation={operation} onCancel={() => activeRequest.current?.abort()} />}
      {error && <div className="notice error" role="alert">{error}<button onClick={() => setError('')}>Dismiss</button></div>}
      {recognizePending && <div className="notice warning" role="alert">Replace current calibration and edits with a new recognition result? Export first if needed.
        <button disabled={!!busy} onClick={() => { setRecognizePending(false); void recognize() }}>Yes, recognize again</button>
        <button onClick={() => setRecognizePending(false)}>Cancel</button></div>}
      {clearPending && <div className="notice warning" role="alert">Clear this scan and all edits from browser memory? Export first if needed.
        <button disabled={!!busy} onClick={() => { ++version.current; setData(null); setOriginal(null); setFile(null); setSelected(null); setOperation(null); setClearPending(false) }}>Yes, clear session</button>
        <button onClick={() => setClearPending(false)}>Cancel</button></div>}
      {pendingRemoval && <div className="notice warning" role="alert">
        {pendingRemoval.kind === 'chart' ? 'Remove this chart and all its series and measurements?' : 'Remove this marker from the current table?'} The original recognition snapshot stays in JSON exports.
        <button onClick={removePending}>Confirm removal</button><button onClick={() => setPendingRemoval(null)}>Cancel</button>
      </div>}
      {!data ? <section className="getting-started" aria-label="How digitization works">
        <article><span>01</span><div><h3>Bring the original.</h3><p>One chart or two. Color or monochrome. Upload your scanned source.</p></div></article>
        <article><span>02</span><div><h3>Check every point.</h3><p>Compare the recognized values with the scan and correct them directly.</p></div></article>
        <article><span>03</span><div><h3>Leave with clarity.</h3><p>Download a crisp SVG or PNG and the underlying CSV or JSON data.</p></div></article>
      </section> : <>
        <div className="stats">
          <div><strong>{data.charts.length}</strong><span>source charts</span></div>
          <div><strong>{data.series.length}</strong><span>measurement series</span></div>
          <div><strong>{data.points.length}</strong><span>recognized / placed markers</span></div>
          <div className={reviewCount ? 'review-stat' : ''}><strong>{reviewCount}</strong><span>points needing review</span></div>
        </div>
        <div className="notice review-notice"><strong>Review required.</strong> All automatic positions are proposals, not verified clinical measurements. Check calibration and each marker.
          {editedCount > 0 && ` ${editedCount} marker(s) changed since recognition; original values are retained in JSON.`}</div>
        {data.warnings.length > 0 && <details className="notice warning"><summary>Recognition notes ({data.warnings.length}) <span className="summary-hint">Expand to check calibration and interpretation notes</span></summary>
          <ul>{data.warnings.map((warning, index) => <li key={index}>{warning}</li>)}</ul></details>}
        <div className="workspace">
          <section className="card source-card">
            <div className="panel-heading"><div><span className="eyebrow">01 / SOURCE</span><h3>Original scan</h3></div>
              <span className="badge">{data.width} × {data.height} px</span></div>
            <div className="toolbar">
              <button aria-pressed={mode === 'inspect' && !pickCorner} onClick={() => { setMode('inspect'); setPickCorner(null) }}>Inspect</button>
              <button disabled={!data.series.length || !!busy} aria-pressed={mode === 'add'} onClick={() => { setMode('add'); setPickCorner(null) }}>Place markers</button>
              <button disabled={!selected || !!busy} aria-pressed={mode === 'move'} onClick={() => { setMode('move'); setPickCorner(null) }}>Move selected</button>
            </div>
            <p className="mode-hint" role="status">{pickCorner ? `Click the ${cornerNames[pickCorner.index].toLowerCase()} grid corner.`
              : mode === 'add' ? 'Click the center of each source marker to add it to the selected series.'
                : mode === 'move' ? 'Click the corrected center for the selected marker.' : 'Select a highlighted marker to inspect its measurements.'}</p>
            <div className="source-scroll" role="region" aria-label="Scrollable source scan" tabIndex={0}>
              <svg ref={sourceView} viewBox={`0 0 ${data.width} ${data.height}`} className={`source-image ${mode !== 'inspect' || pickCorner ? 'crosshair' : ''}`}
                role="img" aria-label="Uploaded scan with calibrated chart boundaries and source markers" onClick={sourceClick}>
                <image href={data.image_data_url} width={data.width} height={data.height} />
                {data.charts.map(chart => <g key={chart.id}>
                  <polygon points={chart.corners.map(p => `${p.x},${p.y}`).join(' ')}
                    fill="none" stroke={chart.calibration_confirmed ? 'var(--cp-success)' : 'var(--cp-warning)'}
                    strokeWidth={2} vectorEffect="non-scaling-stroke" strokeDasharray="6 4" />
                  {chart.corners.map((corner, index) => <g key={index}>
                    <circle cx={corner.x} cy={corner.y} r={data.width / 130} fill="var(--cp-warning)" />
                    <text x={corner.x + data.width / 90} y={corner.y + data.width / 90}
                      fontSize={data.width / 42} fill="var(--cp-accent-fg)" stroke="var(--cp-text)" strokeWidth={.5}>{index + 1}</text>
                  </g>)}
                </g>)}
                {data.points.map(point => <g key={point.id} className="source-marker" role="button" tabIndex={0}
                  aria-label={`Select source marker ${point.frequency_hz ?? 'unknown frequency'} Hz, ${point.intensity_db ?? 'unreadable'} dB`}
                  onClick={e => { if (mode === 'inspect' && !pickCorner) { e.stopPropagation(); setSelected(point.id) } }}
                  onKeyDown={e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); setSelected(point.id) } }}>
                  <circle cx={point.source.x} cy={point.source.y} r={data.width / (selected === point.id ? 45 : 70)}
                    fill="none" pointerEvents="all" stroke={selected === point.id ? 'var(--cp-link)' : 'var(--cp-warning)'}
                    strokeWidth={selected === point.id ? 3 : 1.5} vectorEffect="non-scaling-stroke" />
                </g>)}
              </svg>
            </div>
            <details open={calibrationOpen} onToggle={e => setCalibrationOpen(e.currentTarget.open)} className="calibration-details">
              <summary>Grid calibration <span>{data.charts.filter(c => c.calibration_confirmed).length}/{data.charts.length} confirmed</span></summary>
              <p className="hint">Defaults are only a starting template. Source grids can start at 250 Hz or end at 90 dB. Confirm the actual axes.</p>
              {data.charts.map(chart => <fieldset className="calibration-lock" key={JSON.stringify(chart)} disabled={!!busy}><CalibrationEditor chart={chart}
                onSave={updated => { const next = proposals(data); next.charts = next.charts.map(c => c.id === chart.id ? updated : c); next.points = next.points.map(p => data.series.find(s => s.id === p.series_id)?.chart_id === chart.id ? { ...p, reviewed: false } : p); void commit(next) }}
                onPick={index => { setPickCorner({ chart: chart.id, index }); sourceView.current?.scrollIntoView({ block: 'center', behavior: 'smooth' }) }}
                onRemove={() => setPendingRemoval({ kind: 'chart', id: chart.id })} /></fieldset>)}
              <button disabled={!!busy} onClick={addChart}>+ Add source chart {data.charts.length < data.grid_candidates.length ? '(grid candidate available)' : ''}</button>
            </details>
          </section>
          <section className="card chart-card">
            <div className="panel-heading"><div><span className="eyebrow">02 / RECONSTRUCTION</span><h3>Clean audiogram</h3></div>
              <label className="check"><input type="checkbox" checked={separate} onChange={e => setSeparate(e.target.checked)} />Separate ears</label></div>
            <div className="chart-scroll" role="region" aria-label="Scrollable audiogram" tabIndex={0}><Audiogram ref={svg} data={data} separate={separate} selected={selected} onSelect={setSelected} /></div>
            <div className="export-toolbar"><span>Export chart</span>
              {(['svg', 'png'] as const).map(format => <button key={format} disabled={!!busy} onClick={() => {
                if (svg.current) void exportChart(svg.current, format).catch(reason => setError(errorText(reason)))
              }}>{format.toUpperCase()}</button>)}
              <span className="hint">2× PNG · scalable SVG</span></div>
            <details className="series-section" open={!data.series.length || data.series.some(s =>
              s.ear === 'unknown' || s.conduction === 'unknown' || s.masking === 'unknown')}>
              <summary>Measurement series <span className="summary-hint">{data.series.length} series · Ear, conduction & legend</span></summary>
              <div className="section-heading"><p className="hint">Use the source legend. Before/after measurements are separate series, not automatically different ears.</p>
                <button disabled={!data.charts.length || !!busy} onClick={() => {
                  const next = proposals(data), id = uid()
                  next.series.push({ id, chart_id: data.charts[0].id, label: `Series ${data.series.length + 1}`,
                    ear: 'unknown', conduction: 'unknown', masking: 'unknown' })
                  setActiveSeries(id); void commit(next)
                }}>+ Add series</button></div>
              <div className="series-grid">{data.series.map(series => <fieldset className="series-row" key={series.id} disabled={!!busy}>
                <legend><span style={{ color: seriesColor(series) }}>●</span> {series.label || 'Unnamed series'}</legend>
                <label>Label<input key={series.label} aria-label={`Label for ${series.id}`} defaultValue={series.label} maxLength={160}
                  onBlur={e => {
                    const label = e.target.value
                    e.target.value = series.label
                    if (label !== series.label) changeSeries(series, { label })
                  }} /></label>
                <div className="two-col">
                  <label>Source chart<select value={series.chart_id} onChange={e => changeSeries(series, { chart_id: e.target.value })}>
                    {data.charts.map(chart => <option value={chart.id} key={chart.id}>{chart.label}</option>)}</select></label>
                  <label>Ear<select aria-label={`Ear for ${series.label}`} value={series.ear} onChange={e => changeSeries(series, { ear: e.target.value as Series['ear'] })}>
                    <option value="unknown">Unresolved</option><option value="right">Right</option><option value="left">Left</option></select></label>
                  <label>Conduction<select aria-label={`Conduction for ${series.label}`} value={series.conduction}
                    onChange={e => changeSeries(series, { conduction: e.target.value as Series['conduction'] })}>
                    <option value="unknown">Unresolved</option><option value="air">Air</option><option value="bone">Bone</option></select></label>
                  <label>Masking<select aria-label={`Masking for ${series.label}`} value={series.masking}
                    onChange={e => changeSeries(series, { masking: e.target.value as Series['masking'] })}>
                    <option value="unknown">Unresolved</option><option value="unmasked">Unmasked</option><option value="masked">Masked</option></select></label>
                </div>
              </fieldset>)}</div>
            </details>
          </section>
        </div>
        <section className="card table-card">
          <div className="panel-heading"><div><span className="eyebrow">03 / MEASUREMENTS</span><h3>Review the extracted values</h3></div>
            <div className="actions"><button disabled={!!busy} onClick={() => download(new Blob([toCSV(data)], { type: 'text/csv;charset=utf-8' }), 'audiogram.csv')}>Export CSV</button>
              <button disabled={!!busy} onClick={() => exportJSON(data, original)}>Export JSON</button></div></div>
          <div className="table-toolbar">
            <label>Place new markers in<select value={activeSeries} onChange={e => setActiveSeries(e.target.value)}>
              <option value="">Select a series</option>{data.series.map(s => <option key={s.id} value={s.id}>{s.label}</option>)}
            </select></label>
            <span className="hint">Frequency rounds to 10 Hz (125 → 130); intensity to 5 dB. Source ticks, marker positions and raw values are preserved.</span>
          </div>
          <div className="table-scroll" role="region" aria-label="Scrollable measurements" tabIndex={0}><table>
            <thead><tr><th>Source</th><th>Series</th><th>Frequency, Hz</th><th>Level, dB HL</th><th>Response</th><th>Review</th><th>Actions</th></tr></thead>
            <tbody>{data.points.map(point => {
              const series = data.series.find(s => s.id === point.series_id)
              const chart = data.charts.find(c => c.id === series?.chart_id)
              const review = needsReview(point, series, chart)
              return <tr id={`row-${point.id}`} key={point.id} className={selected === point.id ? 'selected' : ''}>
                <td><button onClick={() => { setSelected(point.id); sourceView.current?.scrollIntoView({ block: 'center', behavior: 'smooth' }) }}
                  aria-label={`Locate ${point.frequency_hz ?? 'unknown'} Hz source marker`}>⌖ {Math.round(point.source.x)}, {Math.round(point.source.y)}</button></td>
                <td><select aria-label={`Series for marker ${point.id}`} disabled={!!busy} value={point.series_id}
                  onChange={e => updatePoint(point, { series_id: e.target.value })}>
                  {data.series.map(s => <option value={s.id} key={s.id}>{s.label}</option>)}</select></td>
                <td><select aria-label={`Frequency for marker ${point.id}`} disabled={!!busy} value={point.raw_frequency_hz ?? ''}
                  onChange={e => {
                    const raw = point.raw_intensity_db ?? (chart && point.rectified
                      ? levelAt(chart, point.rectified.y) : null)
                    if (raw === null) setError('Move the marker inside its calibrated source chart before changing frequency.')
                    else changeValue(point, Number(e.target.value), raw)
                  }}>
                  <option value="" disabled>Unresolved</option>
                  {[...new Set([...FREQUENCIES, ...(chart?.anchors.map(a => a.hz) ?? [])])].sort((a, b) => a - b)
                    .map(hz => <option value={hz} key={hz}>{Math.floor(hz / 10 + .5) * 10}</option>)}</select>
                  {point.raw_frequency_hz !== point.frequency_hz && <small>source {point.raw_frequency_hz} Hz</small>}</td>
                <td><input key={`${point.id}-${point.raw_intensity_db}`} aria-label={`Intensity for marker ${point.id}`} type="number" step={5}
                  min={chart?.top_db} max={chart?.bottom_db} defaultValue={point.intensity_db ?? ''}
                  disabled={!!busy || point.raw_frequency_hz === null || point.response === 'unreadable'}
                  onBlur={e => {
                    const entered = e.target.value, valid = e.target.validity.valid
                    e.target.value = point.intensity_db === null ? '' : String(point.intensity_db)
                    if (!entered || !valid) {
                      setError('Enter a level in 5 dB steps within the calibrated source range. The previous value was retained.')
                    } else if (Number(entered) !== point.intensity_db && point.raw_frequency_hz !== null) {
                      changeValue(point, point.raw_frequency_hz, Number(entered))
                    }
                  }} />
                  <small>raw {point.raw_intensity_db?.toFixed(1) ?? '—'}</small></td>
                <td><select aria-label={`Response for marker ${point.id}`} disabled={!!busy} value={point.response}
                  onChange={e => updatePoint(point, { response: e.target.value as Point['response'] })}>
                  <option value="measured">Measured</option><option value="no_response">No response ≥</option><option value="unreadable">Unreadable</option></select></td>
                <td><label className="check"><input aria-label={`Reviewed marker ${point.id}`} type="checkbox" checked={point.reviewed}
                  disabled={!!busy || !chart?.calibration_confirmed || !series || series.ear === 'unknown' || series.conduction === 'unknown' || series.masking === 'unknown' ||
                    point.frequency_hz === null || point.intensity_db === null || point.response === 'unreadable'}
                  onChange={e => updatePoint(point, { reviewed: e.target.checked })} />{review ? 'Needs review' : 'Checked'}</label>
                  <details><summary>{point.issues.length ? `${point.issues.length} note(s)` : 'Details'}</summary>
                    {point.issues.map(issue => <p className="hint" key={issue}>{issue}</p>)}
                    <label>Marker note<input key={`${point.id}-${point.note}`} aria-label={`Note for marker ${point.id}`} defaultValue={point.note} maxLength={300}
                      onBlur={e => {
                        const note = e.target.value
                        e.target.value = point.note
                        if (note !== point.note) updatePoint(point, { note })
                      }} /></label>
                  </details></td>
                <td><button disabled={!!busy} onClick={() => setPendingRemoval({ kind: 'point', id: point.id })}>Remove</button></td>
              </tr>
            })}</tbody>
          </table></div>
          {!data.points.length && <p className="table-empty">No plotted markers yet. Recognize the scan, or add a source chart, set its series, and place markers on the image.</p>}
          {chosenPoint && <div className="selected-detail">Selected: {chosenPoint.frequency_hz ?? 'unresolved'} Hz · {chosenPoint.intensity_db ?? 'unreadable'} dB HL.
            Corrections change the regenerated chart; the original scan is never altered.</div>}
        </section>
      </>}
      <footer><span>AUDIOGRAM STUDIO <span aria-hidden="true">/</span> Anonymized technical pilot</span>
        <p>No diagnosis or clinical interpretation. Nothing is retained after this page is closed; export your work before leaving.</p></footer>
    </main>
  </div>
}
