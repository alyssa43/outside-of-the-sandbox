import { act, renderHook } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { clearAssistantSession, streamAssistant } from '../api/assistant'
import { useIncidentChat } from './useIncidentChat'

vi.mock('../api/assistant', () => ({
  clearAssistantSession: vi.fn(),
  streamAssistant: vi.fn(),
}))

const FALLBACK = 'Sorry, something went wrong. Please try again.'

// Lets a test push chunks into the in-progress answer and decide when it finishes.
type Stream = {
  chunk: (text: string) => void
  finish: () => void
  fail: () => void
}

const controlStream = (): Stream => {
  const stream = {} as Stream
  vi.mocked(streamAssistant).mockImplementationOnce(
    (_request, onChunk) =>
      new Promise<void>((resolve, reject) => {
        stream.chunk = (text) => act(() => onChunk(text))
        stream.finish = resolve
        stream.fail = () => reject(new Error('network error'))
      }),
  )
  return stream
}

const settle = () => act(async () => {})

describe('useIncidentChat', () => {
  beforeEach(() => {
    vi.mocked(clearAssistantSession).mockReset()
    vi.mocked(streamAssistant).mockReset()
  })

  it('shows the question right away, then streams the answer into one message', async () => {
    const stream = controlStream()
    const { result } = renderHook(() => useIncidentChat())

    act(() => {
      result.current.send('  What happened?  ')
    })

    expect(result.current.messages).toEqual([{ id: 0, role: 'user', content: 'What happened?' }])
    expect(result.current.isLoading).toBe(true)
    expect(result.current.isResponding).toBe(true)
    expect(streamAssistant).toHaveBeenCalledWith({ message: 'What happened?' }, expect.any(Function))

    stream.chunk('An ')
    expect(result.current.isLoading).toBe(false)
    expect(result.current.isResponding).toBe(true)

    stream.chunk('answer.')
    stream.finish()
    await settle()

    expect(result.current.messages).toEqual([
      { id: 0, role: 'user', content: 'What happened?' },
      { id: 1, role: 'assistant', content: 'An answer.' },
    ])
    expect(result.current.isResponding).toBe(false)
  })

  it('sends a suggestion by id while showing its question', async () => {
    const stream = controlStream()
    const { result } = renderHook(() => useIncidentChat())

    act(() => result.current.sendSuggestion('what-happened', 'What happened?'))
    stream.finish()
    await settle()

    expect(streamAssistant).toHaveBeenCalledWith({ suggestionId: 'what-happened' }, expect.any(Function))
    expect(result.current.messages[0]).toMatchObject({ role: 'user', content: 'What happened?' })
  })

  it('ignores a new question while an answer is still streaming', async () => {
    const stream = controlStream()
    const { result } = renderHook(() => useIncidentChat())

    act(() => {
      result.current.send('first')
    })
    act(() => {
      result.current.send('second')
    })
    stream.chunk('answer')
    stream.finish()
    await settle()

    expect(streamAssistant).toHaveBeenCalledTimes(1)
    expect(result.current.messages.map((message) => message.content)).toEqual(['first', 'answer'])
  })

  it('ignores a blank question', () => {
    const { result } = renderHook(() => useIncidentChat())

    act(() => {
      result.current.send('   ')
    })

    expect(streamAssistant).not.toHaveBeenCalled()
    expect(result.current.messages).toEqual([])
  })

  it('rejects an oversized question before it reaches the backend', () => {
    const { result } = renderHook(() => useIncidentChat())

    const sendResult = result.current.send('x'.repeat(4_001))

    expect(sendResult).toBe('too-long')
    expect(streamAssistant).not.toHaveBeenCalled()
    expect(result.current.messages).toEqual([])
    expect(result.current.isResponding).toBe(false)
  })

  it('clears the messages and starts message ids over', async () => {
    const first = controlStream()
    const { result } = renderHook(() => useIncidentChat())

    act(() => {
      result.current.send('first')
    })
    first.chunk('answer')
    first.finish()
    await settle()

    act(() => result.current.clear())

    expect(result.current.messages).toEqual([])
    expect(clearAssistantSession).toHaveBeenCalledOnce()

    const second = controlStream()
    act(() => {
      result.current.send('fresh start')
    })
    expect(result.current.messages).toEqual([{ id: 0, role: 'user', content: 'fresh start' }])
    second.finish()
    await settle()
  })

  it('ignores clear while an answer is still streaming', async () => {
    const stream = controlStream()
    const { result } = renderHook(() => useIncidentChat())

    act(() => {
      result.current.send('still answering')
    })
    act(() => result.current.clear())

    expect(result.current.messages).toEqual([{ id: 0, role: 'user', content: 'still answering' }])
    expect(clearAssistantSession).not.toHaveBeenCalled()

    stream.finish()
    await settle()
  })

  it('shows an apology when the request fails', async () => {
    const stream = controlStream()
    const { result } = renderHook(() => useIncidentChat())

    act(() => {
      result.current.send('hi')
    })
    stream.fail()
    await settle()

    expect(result.current.messages.at(-1)).toMatchObject({ role: 'assistant', content: FALLBACK })
    expect(result.current.isLoading).toBe(false)
    expect(result.current.isResponding).toBe(false)
  })

  it('shows an apology when the answer comes back empty', async () => {
    const stream = controlStream()
    const { result } = renderHook(() => useIncidentChat())

    act(() => {
      result.current.send('hi')
    })
    stream.finish()
    await settle()

    expect(result.current.messages.at(-1)).toMatchObject({ role: 'assistant', content: FALLBACK })
  })

  it('calls onSettled after both successful and failed answers', async () => {
    const onSettled = vi.fn()
    const { result } = renderHook(() => useIncidentChat({ onSettled }))

    const success = controlStream()
    act(() => {
      result.current.send('one')
    })
    success.chunk('ok')
    success.finish()
    await settle()
    expect(onSettled).toHaveBeenCalledTimes(1)

    const failure = controlStream()
    act(() => {
      result.current.send('two')
    })
    failure.fail()
    await settle()
    expect(onSettled).toHaveBeenCalledTimes(2)
  })
})
