import { beforeEach, describe, expect, it, vi } from 'vitest'

let api: typeof import('./assistant')
beforeEach(async () => {
  vi.resetModules()
  api = await import('./assistant')
})

const SESSION_STORAGE_KEY = 'incident-assistant-session-id'
const VISITOR_STORAGE_KEY = 'incident-assistant-visitor-id'

// A streamed /chat response whose body arrives as the given byte chunks.
const streamedResponse = (chunks: Uint8Array[], init: ResponseInit = {}) =>
  new Response(
    new ReadableStream<Uint8Array>({
      start(controller) {
        chunks.forEach((chunk) => controller.enqueue(chunk))
        controller.close()
      },
    }),
    init,
  )

const encode = (text: string) => new TextEncoder().encode(text)

const stubFetch = (response: Response | (() => Response)) => {
  const fetchMock = vi.fn<typeof fetch>(() =>
    Promise.resolve(typeof response === 'function' ? response() : response),
  )
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

type ChatBody = { message?: string; suggestion_id?: string; session_id: string | null; visitor_id: string | null }

const requestBody = (fetchMock: ReturnType<typeof stubFetch>, call = 0) =>
  JSON.parse(fetchMock.mock.calls[call][1]?.body as string) as ChatBody

const collect = async (request: Parameters<typeof api.streamAssistant>[0]) => {
  const chunks: string[] = []
  await api.streamAssistant(request, (chunk) => chunks.push(chunk))
  return chunks
}

describe('streamAssistant', () => {
  it('sends a typed question as a message', async () => {
    const fetchMock = stubFetch(streamedResponse([encode('ok')]))

    await collect({ message: 'What happened?' })

    expect(fetchMock.mock.calls[0][0]).toMatch(/\/chat$/)
    expect(requestBody(fetchMock)).toEqual({ message: 'What happened?', session_id: null, visitor_id: null })
  })

  it('sends a suggested question by its id', async () => {
    const fetchMock = stubFetch(streamedResponse([encode('ok')]))

    await collect({ suggestionId: 'what-happened' })

    expect(requestBody(fetchMock)).toEqual({ suggestion_id: 'what-happened', session_id: null, visitor_id: null })
  })

  it('remembers the session id and sends it on the next request', async () => {
    const fetchMock = stubFetch(() => streamedResponse([encode('ok')], { headers: { 'X-Session-Id': 'abc-123' } }))

    await collect({ message: 'first' })
    await collect({ message: 'second' })

    expect(sessionStorage.getItem(SESSION_STORAGE_KEY)).toBe('abc-123')
    expect(requestBody(fetchMock, 1).session_id).toBe('abc-123')
  })

  it('starts a fresh session after the current one is cleared', async () => {
    const fetchMock = stubFetch(() => streamedResponse([encode('ok')], { headers: { 'X-Session-Id': 'abc-123' } }))

    await collect({ message: 'first' })
    api.clearAssistantSession()
    await collect({ message: 'second' })

    expect(requestBody(fetchMock, 1).session_id).toBeNull()
  })

  it('delivers chunks in order', async () => {
    stubFetch(streamedResponse([encode('Hello'), encode(', '), encode('world')]))

    expect((await collect({ message: 'hi' })).join('')).toBe('Hello, world')
  })

  it('decodes a character split across network chunks', async () => {
    const bytes = encode('café')
    stubFetch(streamedResponse([bytes.slice(0, -1), bytes.slice(-1)]))

    const chunks = await collect({ message: 'hi' })

    expect(chunks.join('')).toBe('café')
    expect(chunks.join('')).not.toContain('�')
  })

  it('rejects an unsuccessful response', async () => {
    stubFetch(new Response('Too many requests', { status: 429 }))

    await expect(collect({ message: 'hi' })).rejects.toThrow('429')
  })
})

describe('clearAssistantSession', () => {
  it('removes the stored session id', () => {
    sessionStorage.setItem(SESSION_STORAGE_KEY, 'abc-123')

    api.clearAssistantSession()

    expect(sessionStorage.getItem(SESSION_STORAGE_KEY)).toBeNull()
  })

  it('does not fail when browser storage is unavailable', () => {
    vi.spyOn(Storage.prototype, 'removeItem').mockImplementation(() => {
      throw new DOMException('Blocked')
    })

    expect(() => api.clearAssistantSession()).not.toThrow()
  })
})

describe('fetchAssistantAvailability', () => {
  it('reads an explicit availability result', async () => {
    stubFetch(Response.json({ available: false }))
    expect(await api.fetchAssistantAvailability()).toBe(false)

    stubFetch(Response.json({ available: true }))
    expect(await api.fetchAssistantAvailability()).toBe(true)
  })

  it('returns unknown when status is unreachable or invalid', async () => {
    stubFetch(new Response('error', { status: 500 }))
    expect(await api.fetchAssistantAvailability()).toBeNull()

    stubFetch(Response.json({}))
    expect(await api.fetchAssistantAvailability()).toBeNull()

    vi.stubGlobal('fetch', vi.fn(() => Promise.reject(new TypeError('Failed to fetch'))))
    expect(await api.fetchAssistantAvailability()).toBeNull()
  })
})

describe('visitor and conversation identity', () => {
  const visitorId = 'f459e1cd-79b6-490c-a9a7-1bf7409c43e9'

  it('keeps the visitor after Clear starts a new conversation', async () => {
    const fetchMock = stubFetch(() => streamedResponse([encode('ok')], {
      headers: { 'X-Session-Id': 'conversation', 'X-Visitor-Id': visitorId },
    }))
    await collect({ message: 'first' })
    api.clearAssistantSession()
    await collect({ message: 'new conversation' })

    expect(requestBody(fetchMock, 0).visitor_id).toBeNull()
    expect(requestBody(fetchMock, 1)).toEqual({
      message: 'new conversation', session_id: null, visitor_id: visitorId,
    })
    expect(localStorage.getItem(VISITOR_STORAGE_KEY)).toBe(visitorId)
  })

  it('retains the visitor when the page reloads or another tab reads storage', async () => {
    const fetchMock = stubFetch(() => streamedResponse([encode('ok')], {
      headers: { 'X-Session-Id': 'conversation', 'X-Visitor-Id': visitorId },
    }))
    await collect({ message: 'first' })
    // A new module has no in-memory fallback; a new tab has no conversation ID.
    sessionStorage.clear()
    vi.resetModules()
    const reloaded = await import('./assistant')
    await reloaded.streamAssistant({ suggestionId: 'what-happened' }, () => {})

    expect(requestBody(fetchMock, 1)).toEqual({
      suggestion_id: 'what-happened', session_id: null, visitor_id: visitorId,
    })
  })

  it('uses the new conversation ID returned after the backend loses its history', async () => {
    localStorage.setItem(VISITOR_STORAGE_KEY, visitorId)
    sessionStorage.setItem(SESSION_STORAGE_KEY, 'old-conversation')
    const fetchMock = stubFetch(() => streamedResponse([encode('ok')], {
      headers: { 'X-Session-Id': 'new-conversation', 'X-Visitor-Id': visitorId },
    }))
    await collect({ message: 'after restart' })
    await collect({ message: 'follow-up' })

    expect(requestBody(fetchMock, 0).session_id).toBe('old-conversation')
    expect(requestBody(fetchMock, 1).session_id).toBe('new-conversation')
    expect(requestBody(fetchMock, 0).visitor_id).toBe(visitorId)
    expect(requestBody(fetchMock, 1).visitor_id).toBe(visitorId)
  })

  it('keeps the visitor in memory when browser storage is blocked', async () => {
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => { throw new DOMException('Blocked') })
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => { throw new DOMException('Blocked') })
    const fetchMock = stubFetch(() => streamedResponse([encode('ok')], {
      headers: { 'X-Visitor-Id': visitorId },
    }))
    await collect({ message: 'first' })
    await collect({ message: 'second' })

    expect(requestBody(fetchMock, 1).visitor_id).toBe(visitorId)
  })
})
