import { useEffect, useState } from 'react'

export type Operation = {
  id: number
  kind: 'prepare' | 'recognize' | 'measure'
  state: 'running' | 'complete' | 'failed' | 'cancelled'
  startedAt: number
  finishedAt?: number
}

const stages = {
  prepare: {
    running: 'Uploading and preparing the scan',
    complete: 'Scan ready',
    failed: 'Scan preparation failed',
    cancelled: 'Scan preparation cancelled',
    next: 'Recognize the scan, or calibrate and place markers manually.',
    detail: 'Validating the image, removing metadata and detecting candidate grids.',
  },
  recognize: {
    running: 'Recognizing and calibrating the audiogram',
    complete: 'Recognition complete — review required',
    failed: 'Recognition failed',
    cancelled: 'Recognition cancelled',
    next: 'Check the source markers, calibration and table, then export the clean chart.',
    detail: 'Reading axes, legends and markers, grounding source positions and calculating measurements. Detailed scans can take several minutes.',
  },
  measure: {
    running: 'Updating measurements and calibration',
    complete: 'Measurements updated',
    failed: 'Measurement update failed',
    cancelled: 'Measurement update cancelled',
    next: 'Review the updated table and chart, then export when ready.',
    detail: 'Recalculating values from the source positions and current calibration.',
  },
}

export function duration(milliseconds: number): string {
  const seconds = Math.max(0, Math.floor(milliseconds / 1000))
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}`
}

export function OperationStatus({ operation, onCancel }: {
  operation: Operation; onCancel: () => void
}) {
  const [now, setNow] = useState(Date.now)
  const running = operation.state === 'running'
  useEffect(() => {
    if (!running) return
    setNow(Date.now())
    const timer = window.setInterval(() => setNow(Date.now()), 1000)
    return () => window.clearInterval(timer)
  }, [operation.id, running])
  const stage = stages[operation.kind]
  const elapsed = (operation.finishedAt ?? now) - operation.startedAt
  const unsuccessful = operation.state === 'failed' || operation.state === 'cancelled'
  const next = unsuccessful
    ? 'Retry or use manual digitization. Existing data and edits are unchanged.'
    : running
      ? operation.kind === 'prepare'
        ? 'Open the source preview, then recognize or digitize manually.'
        : operation.kind === 'recognize'
          ? 'Display the recognized table and regenerated chart for your review.'
          : 'Refresh the source-linked table and clean chart.'
      : stage.next
  return <section className={`operation-status card operation-${operation.state}`}
    aria-label="Processing status">
    <div className="operation-body" role="status" aria-atomic="true">
      <p className="eyebrow">{running ? 'IN PROGRESS' : operation.state.toUpperCase()}</p>
      <h3>{running && <span className="pulse" aria-hidden="true" />}{stage[operation.state]}</h3>
      {running && <p className="hint">{stage.detail}</p>}
      <p className="operation-next"><strong>Next:</strong> {next}</p>
    </div>
    <div className="operation-timing">
      <span>{running ? 'Elapsed' : 'Duration'}</span>
      <time role="timer" aria-label="Operation elapsed time" aria-live="off">{duration(elapsed)}</time>
      <small>Started <time dateTime={new Date(operation.startedAt).toISOString()}>
        {new Date(operation.startedAt).toLocaleTimeString('en-GB')}
      </time></small>
      {running && operation.kind === 'recognize' && <>
        <small>Time limit 3:45 · not an estimated finish time</small>
        <button onClick={onCancel}>Cancel recognition</button>
      </>}
    </div>
  </section>
}
