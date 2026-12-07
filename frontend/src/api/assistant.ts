const DEFAULT_API_URL = import.meta.env.PROD ? `${import.meta.env.BASE_URL}api` : 'http://localhost:8000'
const API_BASE_URL: string = (import.meta.env.VITE_API_URL || DEFAULT_API_URL).replace(/\/+$/, '')

// Keeps the assistant's conversation memory tied to browser tab
// backend uses it to look up the matching ConversationHistory across requests.
const SESSION_STORAGE_KEY = 'incident-assistant-session-id'
// The visitor spans conversations and tabs; only the conversation is cleared.
const VISITOR_STORAGE_KEY = 'incident-assistant-visitor-id'
let visitorIdInMemory: string | null = null

const getVisitorId = (): string | null => {
  try {
    return localStorage.getItem(VISITOR_STORAGE_KEY) ?? visitorIdInMemory
  } catch {
    return visitorIdInMemory
  }
}

const setVisitorId = (visitorId: string) => {
  visitorIdInMemory = visitorId
  try {
    localStorage.setItem(VISITOR_STORAGE_KEY, visitorId)
  } catch {
    // Keep the visitor stable for this page when persistent storage is blocked.
  }
}

const getSessionId = (): string | null => {
  try {
    return sessionStorage.getItem(SESSION_STORAGE_KEY)
  } catch {
    return null
  }
}

const setSessionId = (sessionId: string) => {
  try {
    sessionStorage.setItem(SESSION_STORAGE_KEY, sessionId)
  } catch {
    // Private browsing / blocked storage
    // chat still works, it just won't remember its session_id across a page reload.
  }
}

// Starts the next question as a fresh conversation. The abandoned server-side
// history is intentionally left to the session store's normal expiry policy.
export const clearAssistantSession = () => {
  try {
    sessionStorage.removeItem(SESSION_STORAGE_KEY)
  } catch {
    // Private browsing / blocked storage: there may be no persisted id to clear.
  }
}

// A failed or malformed check leaves the previous availability unchanged.
export const fetchAssistantAvailability = async (): Promise<boolean | null> => {
  try {
    const response = await fetch(`${API_BASE_URL}/assistant/status`)
    if (!response.ok) return null

    const status = (await response.json()) as { available?: unknown } | null
    return typeof status?.available === 'boolean' ? status.available : null
  } catch {
    return null
  }
}

// Either a typed question, or the id of a suggested question whose pre-written answer
// the backend streams back (and records in the session's history).
export type AssistantRequest = { message: string } | { suggestionId: string }

export const streamAssistant = async (request: AssistantRequest, onChunk: (chunk: string) => void): Promise<void> => {
  const body =
    'suggestionId' in request
      ? { suggestion_id: request.suggestionId, session_id: getSessionId(), visitor_id: getVisitorId() }
      : { message: request.message, session_id: getSessionId(), visitor_id: getVisitorId() }

  const response = await fetch(`${API_BASE_URL}/chat`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })

  if (!response.ok || !response.body) {
    throw new Error(`Assistant request failed with status ${response.status}`)
  }

  const sessionId = response.headers.get('X-Session-Id')
  if (sessionId) setSessionId(sessionId)
  const visitorId = response.headers.get('X-Visitor-Id')
  if (visitorId) setVisitorId(visitorId)

  const reader = response.body.getReader()
  const decoder = new TextDecoder()

  while (true) {
    const { done, value } = await reader.read()
    if (done) {
      const tail = decoder.decode()
      if (tail) onChunk(tail)
      break
    }
    onChunk(decoder.decode(value, { stream: true }))
  }
}
