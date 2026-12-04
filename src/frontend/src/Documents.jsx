import React, { useCallback, useEffect, useRef, useState } from 'react'

export const fileUrl = (path, opts = {}) =>
  `/api/documents/file?path=${encodeURIComponent(path)}${opts.download ? '&download=true' : ''}${opts.page ? `#page=${opts.page}` : ''}`

export default function Documents() {
  const [docs, setDocs] = useState([])
  const [open, setOpen] = useState(false)
  const [status, setStatus] = useState(null)
  const [uploading, setUploading] = useState(false)
  const fileInput = useRef(null)

  const load = useCallback(async () => {
    try {
      const r = await fetch('/api/documents')
      if (!r.ok) throw new Error(String(r.status))
      setDocs((await r.json()).documents)
    } catch {
      setStatus({ error: true, text: 'Could not load the document list.' })
    }
  }, [])

  useEffect(() => {
    load()
  }, [load])

  async function upload(e) {
    const file = e.target.files?.[0]
    e.target.value = ''
    if (!file) return
    setUploading(true)
    setStatus({ text: `Uploading ${file.name}…` })
    try {
      const body = new FormData()
      body.append('file', file)
      const r = await fetch('/api/documents', { method: 'POST', body, signal: AbortSignal.timeout(180000) })
      const d = await r.json().catch(() => ({}))
      if (!r.ok) throw new Error(d.detail || `Upload failed (${r.status})`)
      setStatus({ text: `${d.file_name} uploaded (${d.pages} pages). Indexing started — it can take about a minute before the agent can answer from it.` })
      await load()
    } catch (err) {
      setStatus({ error: true, text: String(err.message || 'Upload failed.') })
    } finally {
      setUploading(false)
    }
  }

  return (
    <section className="docs" aria-label="Documents">
      <div className="docs-head">
        <button type="button" className="link" onClick={() => setOpen((o) => !o)} aria-expanded={open}>
          {open ? '▾' : '▸'} Documents ({docs.length})
        </button>
        <button type="button" disabled={uploading} onClick={() => fileInput.current?.click()}>
          {uploading ? 'Indexing…' : 'Upload PDF'}
        </button>
        <input ref={fileInput} type="file" accept="application/pdf,.pdf" hidden onChange={upload} />
      </div>
      {status && <p className={`docs-status${status.error ? ' error' : ''}`} role="status">{status.text}</p>}
      {open && (
        <ul className="doclist">
          {docs.map((d) => (
            <li key={d.source === 'sharepoint' ? d.file_url : d.file_path}>
              {d.source === 'sharepoint' ? (
                <>
                  <a href={d.file_url} target="_blank" rel="noopener noreferrer"><strong>{d.file_name}</strong></a>
                  <code>{d.file_path}</code>
                  <span className="src">SharePoint</span>
                </>
              ) : (
                <>
                  <a href={fileUrl(d.file_path)} target="_blank" rel="noopener noreferrer"><strong>{d.file_name}</strong></a>
                  <code>{d.file_path}</code>
                  <a className="dl" href={fileUrl(d.file_path, { download: true })}>Download</a>
                </>
              )}
            </li>
          ))}
          {docs.length === 0 && <li>No documents.</li>}
        </ul>
      )}
    </section>
  )
}
