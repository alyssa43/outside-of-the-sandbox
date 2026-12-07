import { useEffect, useRef, useState } from 'react'
import type { ReactNode, SubmitEvent } from 'react'
import type { ChatMessage, SendResult } from '../hooks/useIncidentChat'
import { SUGGESTED_QUESTIONS } from '../data/suggestedQuestions'

const MESSAGE_TOO_LONG = 'Sorry, your message is too long. Please shorten or rephrase your question and try again.'

type IncidentAssistantProps = {
  // False when the backend reports the assistant is down; the conversation stays
  // readable but nothing new can be asked until it's back.
  isAvailable: boolean
  messages: ChatMessage[]
  isLoading: boolean
  // Still answering (including while streaming): sending is blocked until it's done
  isResponding: boolean
  onSend: (text: string) => SendResult

  // When user clicks a suggested question, the backend streams back its ready-made answer
  onSelectSuggestion: (suggestionId: string, question: string) => void
  onClear: () => void
}

// Matches the "[label](url)" citation format same as backend
const LINK_PATTERN = /\[([^[\]]+)\]\((https?:\/\/[^\s)]+)\)/g

const renderMessageContent = (content: string): ReactNode[] => {
  const nodes: ReactNode[] = []
  let lastIndex = 0
  let match: RegExpExecArray | null
  let key = 0

  LINK_PATTERN.lastIndex = 0
  while ((match = LINK_PATTERN.exec(content)) !== null) {
    if (match.index > lastIndex) {
      nodes.push(content.slice(lastIndex, match.index))
    }

    const [fullMatch, label, url] = match
    nodes.push(
      <a key={key++} className="chat-bubble-link" href={url} target="_blank" rel="noopener noreferrer">
        {label}
      </a>,
    )

    lastIndex = match.index + fullMatch.length
  }

  if (lastIndex < content.length) {
    nodes.push(content.slice(lastIndex))
  }

  return nodes
}

export const SparkleIcon = () => (
  <svg className="assistant-sparkle" viewBox="0 0 32 32" fill="none" aria-hidden="true">
    <path
      d="M13 6l2.6 7.4L23 16l-7.4 2.6L13 26l-2.6-7.4L3 16l7.4-2.6L13 6z"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinejoin="round"
    />
    <path
      d="M24 3l1.1 3.1L28.2 7.2l-3.1 1.1L24 11.4l-1.1-3.1-3.1-1.1 3.1-1.1L24 3z"
      stroke="currentColor"
      strokeWidth="1.6"
      strokeLinejoin="round"
    />
  </svg>
)

const ChatIcon = () => (
  <svg className="assistant-empty-icon" viewBox="0 0 88 72" fill="none" aria-hidden="true">
    <rect x="34" y="26" width="46" height="32" rx="9" fill="#fff" opacity="0.9" />
    <path d="M62 58l8 8v-8z" fill="#fff" opacity="0.9" />
    <rect x="8" y="8" width="46" height="32" rx="9" fill="#ffd6f3" />
    <path d="M18 40l-6 8V40z" fill="#ffd6f3" />
    <circle cx="23" cy="24" r="3" fill="var(--color-accent)" />
    <circle cx="31" cy="24" r="3" fill="var(--color-accent)" />
    <circle cx="39" cy="24" r="3" fill="var(--color-accent)" />
  </svg>
)

const SendIcon = () => (
  <svg viewBox="0 0 24 24" width="22" height="22" fill="none" aria-hidden="true">
    <path
      d="M21.5 2.5L10.5 13.5M21.5 2.5l-6.8 19-4.2-8.2-8.2-4.2 19.2-6.6z"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
    />
  </svg>
)


const IncidentAssistant = ({
  isAvailable,
  messages,
  isLoading,
  isResponding,
  onSend,
  onSelectSuggestion,
  onClear,
}: IncidentAssistantProps) => {
  const [draft, setDraft] = useState('')
  const [validationError, setValidationError] = useState<string | null>(null)
  const logRef = useRef<HTMLDivElement>(null)

  // Keep the newest message in view. Scrolls the log itself, never the page.
  useEffect(() => {
    const log = logRef.current
    if (log) log.scrollTop = log.scrollHeight
  }, [messages, isLoading])

  const handleSubmit = (event: SubmitEvent) => {
    event.preventDefault()
    const text = draft.trim()
    if (!text || isResponding || !isAvailable) return
    const result = onSend(text)

    if (result === 'too-long') {
      setValidationError(MESSAGE_TOO_LONG)
      return
    }

    if (result === 'sent') {
      setValidationError(null)
      setDraft('')
    }
  }

  const handleClear = () => {
    if (isResponding) return
    onClear()
    setValidationError(null)
    setDraft('')
  }

  return (
    <aside className="assistant assistant-panel frosted">
      <header className="assistant-header">
        <SparkleIcon />
        <h2 className="assistant-title" id="assistant-title">
          Incident Assistant
        </h2>
        <div className="assistant-header-actions">
          <span className={`assistant-status${isAvailable ? '' : ' assistant-status-offline'}`}>
            {isAvailable ? 'Online' : 'Unavailable'}
          </span>
          {messages.length > 0 && (
            <button
              className="assistant-clear"
              type="button"
              disabled={isResponding}
              onClick={handleClear}
            >
              Clear
            </button>
          )}
        </div>
      </header>

      {!isAvailable && (
        <p className="assistant-notice" role="status">
          The assistant is temporarily unavailable. Your conversation is still here, and you can ask
          again once it's back.
        </p>
      )}

      <div className="assistant-log" ref={logRef} role="log" aria-live="polite">
        {messages.length === 0 ? (
          <div className="assistant-empty">
            <ChatIcon />
            <p>Get clear, evidence-backed answers about the July 2026 OpenAI–Hugging Face incident.</p>

            <ul className="assistant-suggestions">
              {SUGGESTED_QUESTIONS.map(({ id, question }) => (
                <li key={id}>
                  <button
                    type="button"
                    className="assistant-suggestion"
                    disabled={!isAvailable}
                    onClick={() => onSelectSuggestion(id, question)}
                  >
                    {question}
                  </button>
                </li>
              ))}
            </ul>
          </div>
        ) : (
          messages.map(({ id, role, content }) => (
            <p key={id} className={`chat-bubble chat-bubble-${role}`}>
              {renderMessageContent(content)}
            </p>
          ))
        )}

        {isLoading && (
          <p className="chat-bubble chat-bubble-assistant chat-typing" aria-label="Assistant is typing">
            <span />
            <span />
            <span />
          </p>
        )}
      </div>

      <form className="assistant-composer" onSubmit={handleSubmit}>
        {validationError && (
          <p className="assistant-composer-error" id="assistant-input-error" role="alert">
            {validationError}
          </p>
        )}
        <input
          className="assistant-input"
          type="text"
          value={draft}
          onChange={(event) => {
            setDraft(event.target.value)
            setValidationError(null)
          }}
          placeholder="Ask about the incident…"
          aria-label="Ask about the incident"
          aria-describedby={validationError ? 'assistant-input-error' : undefined}
          aria-invalid={validationError ? true : undefined}
          autoComplete="off"
          disabled={!isAvailable}
        />
        <button
          className="assistant-send"
          type="submit"
          aria-label="Send message"
          disabled={!draft.trim() || isResponding || !isAvailable}
        >
          <SendIcon />
        </button>
      </form>
    </aside>
  )
}

export default IncidentAssistant
