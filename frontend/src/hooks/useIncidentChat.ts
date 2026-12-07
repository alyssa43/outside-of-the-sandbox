import { useCallback, useEffect, useRef, useState } from 'react'
import { clearAssistantSession, streamAssistant } from '../api/assistant'
import type { AssistantRequest } from '../api/assistant'

export type ChatMessage = {
  id: number
  role: 'user' | 'assistant'
  content: string
}

export type SendResult = 'sent' | 'empty' | 'busy' | 'too-long'

const MAX_MESSAGE_LENGTH = 4_000

type UseIncidentChatOptions = {
  /** Called when each answer finishes, whether it succeeded or failed. */
  onSettled?: () => void
}

/**
 * Owns the chat state. It lives in App (not inside the panel) so other parts of the
 * page can call `send` too.
 */
export const useIncidentChat = ({ onSettled }: UseIncidentChatOptions = {}) => {
  const [messages, setMessages] = useState<ChatMessage[]>([])
  const [isLoading, setIsLoading] = useState(false)
  // True for the whole request, including while the answer streams in (isLoading only
  // covers the wait for the first chunk). The backend answers one question per session
  // at a time, so nothing new is sent until this clears. The ref lets `send` see the
  // current value even when called from a stale closure (e.g. the timeline's Ask buttons).
  const [isResponding, setIsResponding] = useState(false)
  const isRespondingRef = useRef(false)
  const nextId = useRef(0)
  // A ref so `ask` stays stable even if the caller passes a new function each render.
  const onSettledRef = useRef(onSettled)
  useEffect(() => {
    onSettledRef.current = onSettled
  }, [onSettled])

  const addMessage = useCallback((role: ChatMessage['role'], content: string) => {
    setMessages((prev) => [...prev, { id: nextId.current++, role, content }])
  }, [])

  // Shows `question` as the user's turn and streams the backend's answer in beneath it.
  const ask = useCallback(
    async (question: string, request: AssistantRequest) => {
      if (isRespondingRef.current) return

      addMessage('user', question)
      setIsLoading(true)
      isRespondingRef.current = true
      setIsResponding(true)

      // Assigned once the first chunk arrives, so the typing indicator stays up
      // until there's real content to show in its place.
      let assistantId: number | null = null

      try {
        await streamAssistant(request, (chunk) => {
          if (assistantId === null) {
            assistantId = nextId.current++
            setIsLoading(false)
            setMessages((prev) => [...prev, { id: assistantId as number, role: 'assistant', content: chunk }])
            return
          }

          setMessages((prev) =>
            prev.map((message) =>
              message.id === assistantId ? { ...message, content: message.content + chunk } : message,
            ),
          )
        })

        if (assistantId === null) {
          addMessage('assistant', 'Sorry, something went wrong. Please try again.')
        }
      } catch {
        addMessage('assistant', 'Sorry, something went wrong. Please try again.')
      } finally {
        setIsLoading(false)
        isRespondingRef.current = false
        setIsResponding(false)
        onSettledRef.current?.()
      }
    },
    [addMessage],
  )

  const send = useCallback(
    (text: string): SendResult => {
      const question = text.trim()
      if (!question) return 'empty'
      if (question.length > MAX_MESSAGE_LENGTH) return 'too-long'
      if (isRespondingRef.current) return 'busy'

      void ask(question, { message: question })
      return 'sent'
    },
    [ask],
  )

  // For the suggested-question buttons: the backend streams back its pre-written answer
  // and records the turn in the session's history, so follow-ups have it as context.
  const sendSuggestion = useCallback(
    (suggestionId: string, question: string) => {
      void ask(question, { suggestionId })
    },
    [ask],
  )

  const clear = useCallback(() => {
    // The UI disables Clear while an answer is in progress; keep the same guard here
    // so a stale callback or direct caller cannot let late chunks repopulate the chat.
    if (isRespondingRef.current) return

    setMessages([])
    nextId.current = 0
    clearAssistantSession()
  }, [])

  return { messages, isLoading, isResponding, send, sendSuggestion, clear }
}
