import { useState } from 'react'
import type { KeyboardEvent, SubmitEvent } from 'react'

type Props = {
  busy: boolean
  waitSeconds: number
  onSend: (question: string) => void
}

export function ChatBox({ busy, waitSeconds, onSend }: Props) {
  const [draft, setDraft] = useState('')
  const question = draft.trim()
  const canSend = question !== '' && !busy && waitSeconds === 0

  function send() {
    if (!canSend) return
    onSend(question)
    setDraft('')
  }

  function handleSubmit(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault()
    send()
  }

  function handleKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault()
      send()
    }
  }

  return (
    <form className="chat-box" onSubmit={handleSubmit}>
      <label htmlFor="question">Your question</label>
      <div className="chat-box-row">
        <textarea
          id="question"
          rows={2}
          maxLength={1000}
          value={draft}
          onChange={(event) => setDraft(event.target.value)}
          onKeyDown={handleKeyDown}
        />
        <button type="submit" className="primary" disabled={!canSend}>
          Ask
        </button>
      </div>
      {waitSeconds > 0 && (
        <p className="wait">
          You can ask again in {waitSeconds}{' '}
          {waitSeconds === 1 ? 'second' : 'seconds'}.
        </p>
      )}
    </form>
  )
}