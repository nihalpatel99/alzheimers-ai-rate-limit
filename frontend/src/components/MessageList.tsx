import { useEffect, useRef, useState } from 'react'
import type { Source } from '../api'

export type Exchange = {
  id: number
  question: string
  result:
    | { status: 'pending' }
    | { status: 'done'; answer: string; sources: Source[] }
    | { status: 'error'; message: string }
}

type Props = {
  exchanges: Exchange[]
  busy: boolean
  onRetry: (exchange: Exchange) => void
}

export function MessageList({ exchanges, busy, onRetry }: Props) {
  const endRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    endRef.current?.scrollIntoView({ block: 'end' })
  }, [exchanges])

  return (
    <div className="messages" role="log" aria-label="Conversation">
      {exchanges.length === 0 && (
        <p className="empty">
          Ask a question about Alzheimer's disease. Answers come from your
          documents, with the page each fact was found on.
        </p>
      )}

      {exchanges.map((exchange) => (
        <article key={exchange.id} className="exchange">
          <p className="question">{exchange.question}</p>

          {exchange.result.status === 'pending' && (
            <p className="pending">Reading your documents…</p>
          )}

          {exchange.result.status === 'done' && (
            <Answer
              answer={exchange.result.answer}
              sources={exchange.result.sources}
            />
          )}

          {exchange.result.status === 'error' && (
            <div className="error">
              <p>{exchange.result.message}</p>
              <button
                type="button"
                disabled={busy}
                onClick={() => onRetry(exchange)}
              >
                Try again
              </button>
            </div>
          )}
        </article>
      ))}
      <div ref={endRef} />
    </div>
  )
}

function Answer({ answer, sources }: { answer: string; sources: Source[] }) {
  const [openNumber, setOpenNumber] = useState<number | null>(null)

  function toggle(number: number) {
    setOpenNumber((current) => (current === number ? null : number))
  }

  // "Memory loss [1]." becomes ["Memory loss ", "[1]", "."]
  const parts = answer.split(/(\[\d+\])/)
  const cited = sources.filter((s) => parts.includes(`[${s.number}]`))
  const shown = cited.length > 0 ? cited : sources

  return (
    <>
      <p className="answer">
        {parts.map((part, index) => {
          const source = cited.find((s) => part === `[${s.number}]`)
          if (!source) return part
          return (
            <button
              key={index}
              type="button"
              className="citation"
              aria-label={`Source ${source.number}`}
              aria-expanded={openNumber === source.number}
              onClick={() => toggle(source.number)}
            >
              {source.number}
            </button>
          )
        })}
      </p>

      {shown.length > 0 && (
        <section className="sources">
          <h2>{cited.length > 0 ? 'Sources' : 'Passages searched'}</h2>
          <ul>
            {shown.map((source) => (
              <li key={source.number}>
                <button
                  type="button"
                  aria-expanded={openNumber === source.number}
                  onClick={() => toggle(source.number)}
                >
                  <span className="source-number">{source.number}</span>
                  <span className="source-name">{source.filename}</span>
                  <span className="source-page">page {source.page}</span>
                </button>
                {openNumber === source.number && (
                  <blockquote>{source.text}</blockquote>
                )}
              </li>
            ))}
          </ul>
        </section>
      )}
    </>
  )
}