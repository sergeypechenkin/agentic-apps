import React, { useEffect, useState } from 'react'

const fmt = (s) => `${s.toFixed(1)} s`

// Live view of the stages of one question: what is done (with time), what is running (live timer), what is next.
export default function Progress({ progress }) {
  const [now, setNow] = useState(() => performance.now())
  useEffect(() => {
    const id = setInterval(() => setNow(performance.now()), 100)
    return () => clearInterval(id)
  }, [])

  const elapsed = (now - progress.t0) / 1000
  return (
    <div className="progress" role="status" aria-live="polite">
      <div className="progress-head">
        <strong>Working on your question</strong>
        <span className="total">{fmt(elapsed)}</span>
      </div>
      {progress.note && <p className="note">{progress.note}</p>}
      <ol>
        {progress.stages.map((s) => {
          const state = progress.state[s.id] || 'pending'
          const seconds = state === 'done' ? progress.seconds[s.id] : state === 'active' ? Math.max(0, elapsed - progress.startedAt[s.id]) : null
          return (
            <li key={s.id} className={state}>
              <span className="icon" aria-hidden="true">{state === 'done' ? '✓' : state === 'active' ? '●' : state === 'skipped' ? '–' : '○'}</span>
              <span className="label">{s.label}{state === 'active' && progress.hint[s.id] ? <small className="hint"> — {progress.hint[s.id]}</small> : null}</span>
              <span className="time">{state === 'skipped' ? 'not needed' : seconds == null ? '' : fmt(seconds)}</span>
            </li>
          )
        })}
      </ol>
    </div>
  )
}

export function Timings({ timings }) {
  if (!timings?.stages?.length) return null
  return (
    <details className="timings">
      <summary>Answered in {fmt(timings.total)}</summary>
      <ul>
        {timings.stages.map((s) => (
          <li key={s.id}><span>{s.label}</span><span>{fmt(s.seconds)}</span></li>
        ))}
      </ul>
    </details>
  )
}

export function newProgress() {
  return { t0: performance.now(), stages: [], state: {}, seconds: {}, startedAt: {}, hint: {}, note: '' }
}

// Apply one server event to the progress state (returns a new object).
export function applyEvent(p, ev) {
  if (ev.type === 'stages') return { ...p, stages: ev.stages }
  if (ev.type === 'retry') return { ...p, state: {}, seconds: {}, startedAt: {}, note: 'The first attempt did not return usable citations — trying once more.' }
  if (ev.type === 'stage') {
    return {
      ...p,
      state: { ...p.state, [ev.id]: ev.state },
      startedAt: ev.state === 'active' ? { ...p.startedAt, [ev.id]: ev.at } : p.startedAt,
      hint: ev.hint ? { ...p.hint, [ev.id]: ev.hint } : p.hint,
      seconds: ev.state === 'done' ? { ...p.seconds, [ev.id]: ev.seconds } : p.seconds,
    }
  }
  return p
}
