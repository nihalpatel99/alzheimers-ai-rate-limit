import { useState } from 'react'
import type { ChangeEvent } from 'react'
import { errorMessage, getJob, uploadDocument } from '../api'

const POLL_INTERVAL_MS = 1000

type Upload = {
  key: string // sent as the Idempotency-Key, and reused by "Try again"
  file: File
  status: 'working' | 'done' | 'error'
  message: string
}

function sleep(ms: number) {
  return new Promise((resolve) => setTimeout(resolve, ms))
}

export function DocumentUpload() {
  const [uploads, setUploads] = useState<Upload[]>([])

  function update(key: string, status: Upload['status'], message: string) {
    setUploads((current) =>
      current.map((u) => (u.key === key ? { ...u, status, message } : u)),
    )
  }

  async function send(key: string, file: File) {
    update(key, 'working', 'Sending…')
    try {
      const { job_id } = await uploadDocument(file, key)
      await followJob(key, job_id)
    } catch (error) {
      update(key, 'error', errorMessage(error))
    }
  }

  async function followJob(key: string, jobId: string) {
    while (true) {
      const job = await getJob(jobId)
      if (job.status === 'finished') {
        update(key, 'done', `Added, ${job.chunks} passages`)
        return
      }
      if (job.status === 'failed') {
        throw new Error(job.error ?? 'This document could not be processed.')
      }
      update(key, 'working', job.status === 'queued' ? 'Waiting…' : 'Reading…')
      await sleep(POLL_INTERVAL_MS)
    }
  }

  function handleChange(event: ChangeEvent<HTMLInputElement>) {
    const input = event.target
    const files = Array.from(input.files ?? [])
    input.value = '' // lets the same file be chosen again
    for (const file of files) {
      const key = crypto.randomUUID()
      setUploads((current) => [
        { key, file, status: 'working', message: 'Sending…' },
        ...current,
      ])
      void send(key, file)
    }
  }

  return (
    <section className="documents">
      <h2>Documents</h2>
      <label className="upload">
        <input
          type="file"
          accept="application/pdf,.pdf"
          multiple
          onChange={handleChange}
        />
        Add PDFs
      </label>
      <p className="hint">Up to 20 MB each.</p>

      <ul aria-live="polite">
        {uploads.map((u) => (
          <li key={u.key} className={u.status}>
            <span className="document-name">{u.file.name}</span>
            <span>{u.message}</span>
            {u.status === 'error' && (
              <button type="button" onClick={() => void send(u.key, u.file)}>
                Try again
              </button>
            )}
          </li>
        ))}
      </ul>
    </section>
  )
}