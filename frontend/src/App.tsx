import { useEffect, useRef, useState } from 'react'
import { errorMessage, RateLimitError, sendQuestion } from './api'
import { ChatBox } from './components/ChatBox'
import { DocumentUpload } from './components/DocumentUpload'
import { MessageList } from './components/MessageList'
import type { Exchange } from './components/MessageList'
import './App.css'

function App() {
  const [exchanges, setExchanges] = useState<Exchange[]>([])
  const [waitSeconds, setWaitSeconds] = useState(0)
  const nextId = useRef(1)
  const busy = exchanges.some((e) => e.result.status === 'pending')

  useEffect(() => {
    if (waitSeconds === 0) return
    const timer = setTimeout(() => setWaitSeconds(waitSeconds - 1), 1000)
    return () => clearTimeout(timer)
  }, [waitSeconds])

  function setResult(id: number, result: Exchange['result']) {
    setExchanges((current) =>
      current.map((e) => (e.id === id ? { ...e, result } : e)),
    )
  }

  async function fetchAnswer(id: number, question: string) {
    try {
      const { answer, sources } = await sendQuestion(question)
      setResult(id, { status: 'done', answer, sources })
    } catch (error) {
      if (error instanceof RateLimitError) {
        setWaitSeconds(error.waitSeconds)
        setResult(id, {
          status: 'error',
          message: "You've reached the limit for this minute.",
        })
        return
      }
      setResult(id, { status: 'error', message: errorMessage(error) })
    }
  }

  function ask(question: string) {
    const id = nextId.current++
    setExchanges((current) => [
      ...current,
      { id, question, result: { status: 'pending' } },
    ])
    void fetchAnswer(id, question)
  }

  function retry(exchange: Exchange) {
    setResult(exchange.id, { status: 'pending' })
    void fetchAnswer(exchange.id, exchange.question)
  }

  return (
    <div className="app">
      <aside>
        <h1>Alzheimer's answers</h1>
        <DocumentUpload />
        <p className="notice">
          General information only. For medical advice, speak to a doctor.
        </p>
      </aside>
      <main>
      <MessageList
          exchanges={exchanges}
          busy={busy || waitSeconds > 0}
          onRetry={retry}
        />
        <ChatBox busy={busy} waitSeconds={waitSeconds} onSend={ask} />
      </main>
    </div>
  )
}

export default App