import type { components } from './api-types'

type Schemas = components['schemas']

export type Source = Schemas['Source']
export type ChatRequest = Schemas['ChatRequest']
export type ChatResponse = Schemas['ChatResponse']
export type UploadResponse = Schemas['UploadResponse']
export type JobResponse = Schemas['JobResponse']

export class RateLimitError extends Error {
  waitSeconds: number

  constructor(message: string, waitSeconds: number) {
    super(message)
    this.waitSeconds = waitSeconds
  }
}

async function request<T>(path: string, options: RequestInit): Promise<T> {
  let response: Response
  try {
    response = await fetch(`/api${path}`, options)
  } catch {
    throw new Error('Could not reach the server. Check that it is running.')
  }

  const body = await response.json().catch(() => null)
  if (!response.ok) {
  const detail = body?.detail
  const message =
  typeof detail === 'string'
        ? detail
        : `The request failed (status ${response.status}).`
    if (response.status === 429) {
      const waitSeconds = Number(response.headers.get('Retry-After')) || 60
      throw new RateLimitError(message, waitSeconds)
    }
    throw new Error(message)
  }
  return body as T
}

export function sendQuestion(question: string) {
  const body: ChatRequest = { question }
  return request<ChatResponse>('/chat', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
}

export function uploadDocument(file: File, idempotencyKey: string) {
  const form = new FormData()
  form.append('file', file)
  return request<UploadResponse>('/documents', {
    method: 'POST',
    headers: { 'Idempotency-Key': idempotencyKey },
    body: form,
  })
}
export function getJob(jobId: string) {
  return request<JobResponse>(`/jobs/${jobId}`, { method: 'GET' })
}

export function errorMessage(error: unknown) {
  return error instanceof Error ? error.message : 'Something went wrong.'
}