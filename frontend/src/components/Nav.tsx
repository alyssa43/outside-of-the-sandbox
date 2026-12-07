import { useSyncExternalStore } from 'react'

const NAV_ITEMS = [
  { id: 'home', label: 'Home' },
  { id: 'timeline', label: 'Timeline' },
  { id: 'overview', label: 'Overview' },
  { id: 'source-explorer', label: 'Source Explorer' },
]

// A section becomes "current" once its top passes this fraction of the viewport height.
const ACTIVE_LINE = 0.4

/** Scroll spy: which section are we in right now? Returns one of the NAV_ITEMS ids. */
const getCurrentSectionId = () => {
  const first = NAV_ITEMS[0].id
  const last = NAV_ITEMS[NAV_ITEMS.length - 1].id

  // Pin the ends: the very top is always Home, and the very bottom is always the last
  // section (a short last section may never reach the line above).
  if (window.scrollY <= 8) return first
  if (window.innerHeight + window.scrollY >= document.documentElement.scrollHeight - 2) return last

  const line = window.innerHeight * ACTIVE_LINE
  let current = first
  for (const { id } of NAV_ITEMS) {
    const section = document.getElementById(id)
    if (section && section.getBoundingClientRect().top <= line) current = id
  }
  return current
}

// Re-check on scroll/resize, at most once per frame.
const subscribeToScroll = (onChange: () => void) => {
  let frame = 0
  const schedule = () => {
    if (frame) return
    frame = requestAnimationFrame(() => {
      frame = 0
      onChange()
    })
  }

  window.addEventListener('scroll', schedule, { passive: true })
  window.addEventListener('resize', schedule)
  return () => {
    cancelAnimationFrame(frame)
    window.removeEventListener('scroll', schedule)
    window.removeEventListener('resize', schedule)
  }
}

const Nav = () => {
  const currentId = useSyncExternalStore(subscribeToScroll, getCurrentSectionId)

  return (
    <header className="site-header">
      <nav className="nav" aria-label="Primary">
        <ul className="nav-list">
          {NAV_ITEMS.map(({ id, label }) => (
            <li key={id}>
              <a
                className="nav-link"
                href={`#${id}`}
                aria-current={id === currentId ? 'location' : undefined}
              >
                {label}
              </a>
            </li>
          ))}
        </ul>
      </nav>
    </header>
  )
}

export default Nav
