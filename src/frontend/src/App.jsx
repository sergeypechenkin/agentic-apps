import React, { useRef, useState, useEffect } from 'react'
import Documents, { fileUrl } from './Documents.jsx'
import Progress, { Timings, applyEvent, newProgress } from './Progress.jsx'

const SAMPLES = [
  'How many days of annual leave do I get?',
  'What is the daily meal allowance when travelling?',
  'How quickly must I report a phishing email?',
]

// Read the server-sent events of /api/chat/stream and call onEvent for each JSON message.
async function readEvents(response, onEvent) {
  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  for (;;) {
    const { value, done } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })
    let i
    while ((i = buffer.indexOf('\n\n')) >= 0) {
      const block = buffer.slice(0, i)
      buffer = buffer.slice(i + 2)
      const line = block.split('\n').find((l) => l.startsWith('data: '))
      if (line) onEvent(JSON.parse(line.slice(6)))
    }
  }
}

// Render **bold** from the model's text without injecting HTML.
function Rich({ text }) {
  return String(text ?? '').split(/(\*\*[^*]+\*\*)/g).map((part, i) =>
    part.startsWith('**') && part.endsWith('**') && part.length > 4 ? <strong key={i}>{part.slice(2, -2)}</strong> : part,
  )
}

export default function App() {
  const [messages, setMessages] = useState([])
  const [input, setInput] = useState('')
  const [busy, setBusy] = useState(false)
  const [progress, setProgress] = useState(null)
  const cid = useRef(null)
  const end = useRef(null)

  useEffect(() => {
    end.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages, busy, progress])

  async function send(text) {
    const q = (text ?? input).trim()
    if (!q || busy) return
    setInput('')
    setMessages((m) => [...m, { role: 'user', text: q }])
    setBusy(true)
    setProgress(newProgress())
    let result = null
    try {
      const r = await fetch('/api/chat/stream', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ message: q, conversation_id: cid.current }),
        signal: AbortSignal.timeout(240000),
      })
      if (!r.ok || !r.body) throw new Error(String(r.status))
      await readEvents(r, (ev) => {
        if (ev.type === 'final') result = ev.result
        else setProgress((p) => applyEvent(p, ev))
      })
      if (!result) throw new Error('no result')
      cid.current = result.conversation_id
      setMessages((m) => [...m, { role: 'assistant', ...result }])
    } catch {
      setMessages((m) => [...m, { role: 'assistant', text: 'Something went wrong. Please try again.', error: true, citations: [] }])
    } finally {
      setBusy(false)
      setProgress(null)
    }
  }

  return (
    <main>
      <header>
        <h1>Policy Q&amp;A</h1>
        <p>Answers grounded in approved policy documents, with file, path and page citations.</p>
      </header>
      <Documents />
      <section className="chat" aria-live="polite">
        {messages.length === 0 && (
          <div className="samples">
            {SAMPLES.map((s) => (
              <button key={s} onClick={() => send(s)}>{s}</button>
            ))}
          </div>
        )}
        {messages.map((m, i) => (
          <div key={i} className={`msg ${m.role}${m.refused ? ' refused' : ''}${m.error ? ' error' : ''}`}>
            <p><Rich text={m.answer ?? m.text} /></p>
            {m.citations?.length > 0 && (
              <ul className="cites">
                {m.citations.map((c, j) => (
                  <li key={j} title={c.quote}>
                    {c.source === 'sharepoint' ? (
                      <>
                        <a href={`${c.file_url}#page=${c.page}`} target="_blank" rel="noopener noreferrer"><strong>{c.file_name}</strong></a> · <code>{c.file_path}</code> · page {c.page} · SharePoint
                      </>
                    ) : (
                      <>
                        <a href={fileUrl(c.file_path, { page: c.page })} target="_blank" rel="noopener noreferrer"><strong>{c.file_name}</strong></a> · <code>{c.file_path}</code> · page {c.page}
                        {' · '}<a href={fileUrl(c.file_path, { download: true })}>Download</a>
                      </>
                    )}
                  </li>
                ))}
              </ul>
            )}
            <Timings timings={m.timings} />
          </div>
        ))}
        {busy && progress && <Progress progress={progress} />}
        <div ref={end} />
      </section>
      <form onSubmit={(e) => { e.preventDefault(); send() }}>
        <input value={input} maxLength={2000} onChange={(e) => setInput(e.target.value)} placeholder="Ask a policy question…" aria-label="Question" />
        <button type="submit" disabled={busy || !input.trim()}>Ask</button>
      </form>
    </main>
  )
}
