import { act, renderHook } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { fetchAssistantAvailability } from '../api/assistant'
import { useAssistantAvailability } from './useAssistantAvailability'

vi.mock('../api/assistant', () => ({ fetchAssistantAvailability: vi.fn() }))

const POLL_MS = 30_000
const check = vi.mocked(fetchAssistantAvailability)

const advance = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms))

const setVisibility = (state: DocumentVisibilityState) => {
  Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => state })
  act(() => {
    document.dispatchEvent(new Event('visibilitychange'))
  })
}

describe('useAssistantAvailability', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    check.mockReset()
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  it('checks once on mount and does not poll while available', async () => {
    check.mockResolvedValue(true)
    const { result } = renderHook(() => useAssistantAvailability())
    await advance(0)

    expect(result.current.isAvailable).toBe(true)
    await advance(POLL_MS * 3)
    expect(check).toHaveBeenCalledTimes(1)
  })

  it('hides chat until the backend confirms availability', async () => {
    check.mockResolvedValueOnce(null).mockResolvedValueOnce(true).mockResolvedValueOnce(null)
    const { result } = renderHook(() => useAssistantAvailability())
    await advance(0)
    expect(result.current.isAvailable).toBe(false)

    await advance(POLL_MS)
    expect(result.current.isAvailable).toBe(true)

    await act(() => result.current.recheck())
    expect(result.current.isAvailable).toBe(true)
  })

  it('polls while unavailable and stops once the assistant is back', async () => {
    check.mockResolvedValue(false)
    const { result } = renderHook(() => useAssistantAvailability())
    await advance(0)
    expect(result.current.isAvailable).toBe(false)

    await advance(POLL_MS)
    expect(check).toHaveBeenCalledTimes(2)

    check.mockResolvedValue(true)
    await advance(POLL_MS)
    expect(result.current.isAvailable).toBe(true)

    await advance(POLL_MS * 3)
    expect(check).toHaveBeenCalledTimes(3)
  })

  it('rechecks when the tab becomes visible while unavailable', async () => {
    check.mockResolvedValue(false)
    renderHook(() => useAssistantAvailability())
    await advance(0)

    setVisibility('hidden')
    expect(check).toHaveBeenCalledTimes(1)

    setVisibility('visible')
    expect(check).toHaveBeenCalledTimes(2)
  })

  it('ignores a slow response that a newer check has overtaken', async () => {
    let resolveSlow: (available: boolean) => void = () => {}
    check.mockImplementationOnce(() => new Promise((resolve) => (resolveSlow = resolve)))
    check.mockResolvedValueOnce(true)
    const { result } = renderHook(() => useAssistantAvailability())

    await act(() => result.current.recheck())
    await act(async () => {
      resolveSlow(false)
      await Promise.resolve()
    })

    expect(result.current.isAvailable).toBe(true)
  })
})
