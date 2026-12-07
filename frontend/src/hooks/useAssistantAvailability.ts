import { useCallback, useEffect, useRef, useState } from 'react'
import { fetchAssistantAvailability } from '../api/assistant'

// Matches the backend's RETRY_INTERVAL_SECONDS: checking more often than the backend
// retries the database can't learn anything new.
const UNAVAILABLE_POLL_MS = 30_000

// Show chat after the first successful check. Unconfirmed or unavailable chat
// is checked on a timer so the rest of the site can be served on its own.
export const useAssistantAvailability = () => {
  const [isAvailable, setIsAvailable] = useState(false)
  // Only the newest check may update state, so a slow, stale response can't overwrite it.
  const latestCheck = useRef(0)

  const recheck = useCallback(async () => {
    const check = ++latestCheck.current
    const available = await fetchAssistantAvailability()
    if (check === latestCheck.current && available !== null) setIsAvailable(available)
  }, [])

  useEffect(() => {
    void recheck()
  }, [recheck])

  useEffect(() => {
    if (isAvailable) return

    const interval = window.setInterval(() => void recheck(), UNAVAILABLE_POLL_MS)
    const handleVisibilityChange = () => {
      if (document.visibilityState === 'visible') void recheck()
    }

    document.addEventListener('visibilitychange', handleVisibilityChange)
    return () => {
      window.clearInterval(interval)
      document.removeEventListener('visibilitychange', handleVisibilityChange)
    }
  }, [isAvailable, recheck])

  return { isAvailable, recheck }
}
