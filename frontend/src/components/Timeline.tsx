import { useCallback, useEffect, useRef, useState } from 'react'
import { SOURCES } from '../data/sources'
import type { TimelineEvent } from '../data/timeline'

type TimelineProps = {
  events: TimelineEvent[]
  /** Sends a question to the Incident Assistant and opens its modal. Omitted when the
      assistant is disabled, which hides the "Ask about this" buttons and the tip. */
  onAsk?: (question: string) => void
}

const LightbulbIcon = () => (
  <svg className="timeline-tip-icon" viewBox="0 0 32 32" fill="none" aria-hidden="true">
    <path
      d="M16 4a9 9 0 0 0-5 16.5c.9.6 1.4 1.6 1.4 2.6V24h7.2v-.9c0-1 .5-2 1.4-2.6A9 9 0 0 0 16 4z"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinejoin="round"
    />
    <path d="M12.5 28h7" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" />
    <path d="M16 4V2.5M25 8l1.2-1.2M7 8 5.8 6.8" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" />
  </svg>
)

const Timeline = ({ events, onAsk }: TimelineProps) => {
  const scrollRef = useRef<HTMLDivElement>(null)
  const [scrollPosition, setScrollPosition] = useState({ atStart: true, atEnd: false })

  const updateScrollPosition = useCallback(() => {
    const scroller = scrollRef.current
    if (!scroller) return

    const edgeTolerance = 2
    const nextPosition = {
      atStart: scroller.scrollLeft <= edgeTolerance,
      atEnd: scroller.scrollLeft + scroller.clientWidth >= scroller.scrollWidth - edgeTolerance,
    }

    setScrollPosition((current) =>
      current.atStart === nextPosition.atStart && current.atEnd === nextPosition.atEnd
        ? current
        : nextPosition,
    )
  }, [])

  useEffect(() => {
    const scroller = scrollRef.current
    if (!scroller) return

    updateScrollPosition()

    const resizeObserver = new ResizeObserver(updateScrollPosition)
    resizeObserver.observe(scroller)
    if (scroller.firstElementChild) resizeObserver.observe(scroller.firstElementChild)

    return () => resizeObserver.disconnect()
  }, [events.length, updateScrollPosition])

  const scrollTimeline = (direction: -1 | 1) => {
    const scroller = scrollRef.current
    if (!scroller) return

    const card = scroller.querySelector<HTMLElement>('.timeline-card')
    const distance = card ? card.offsetWidth + 24 : scroller.clientWidth * 0.75
    scroller.scrollBy({ left: direction * distance, behavior: 'smooth' })
  }

  const renderCard = (event: TimelineEvent) => (
    <article className="timeline-card frosted">
      <p className="timeline-date">{event.date}</p>
      <h3 className="timeline-card-title">{event.title}</h3>
      <p className="timeline-card-summary">{event.summary}</p>
      <ul className="timeline-sources" aria-label="Sources">
        {event.sources.map((id) => (
          <li key={id}>
            <a href={SOURCES[id].url} target="_blank" rel="noopener noreferrer">
              {SOURCES[id].label} <span aria-hidden="true">↗</span>
            </a>
          </li>
        ))}
      </ul>
      {onAsk && (
        <button
          type="button"
          className="timeline-ask"
          onClick={() => onAsk(`Tell me more about "${event.title}" (${event.date}).`)}
        >
          Ask about this →
        </button>
      )}
    </article>
  )

  return (
    <section className="section timeline" id="timeline" aria-labelledby="timeline-title">
      <div className="timeline-header">
        <div className="text-glow">
          <p className="section-eyebrow">Timeline</p>
          <h2 className="section-title" id="timeline-title">
            How it unfolded
          </h2>
          <div className="timeline-intro">
            <p className="section-lede">
              Follow the July disclosures and the investigations that followed.
            </p>
            {onAsk && (
              <p className="timeline-tip">
                <LightbulbIcon />
                <span>
                  <strong>Tip:</strong> Have a question about a specific event? Use “Ask about this” to ask the
                  AI Assistant for more details.
                </span>
              </p>
            )}
          </div>
        </div>
      </div>

      {/* Scrolls horizontally: cards keep a fixed, readable width, and the timeline advances
          one --timeline-step per event (see App.css) rather than squeezing cards to fit
          however many events there are.
          Every event gets its own column (so dots never double up at the same spot on
          the line) and alternates top/bottom row — even-indexed events on top, odd-indexed
          directly after on the bottom (via CSS grid, see .timeline-node-top/-bottom in
          App.css) — so the zigzag staggers left to right in chronological order at every
          viewport width. */}
      <div
        className={`timeline-scroll-shell${scrollPosition.atStart ? ' is-at-start' : ''}${scrollPosition.atEnd ? ' is-at-end' : ''}`}
      >
        <button
          type="button"
          className="timeline-scroll-button timeline-scroll-button-left"
          onClick={() => scrollTimeline(-1)}
          disabled={scrollPosition.atStart}
          aria-label="Scroll timeline left"
        >
          <svg viewBox="0 0 24 24" aria-hidden="true">
            <path d="m15 5-7 7 7 7" />
          </svg>
        </button>

        <div
          ref={scrollRef}
          className="timeline-body"
          tabIndex={0}
          role="group"
          aria-label="Timeline, scrolls horizontally"
          onScroll={updateScrollPosition}
        >
          <ol
            className="timeline-track"
            style={{ gridTemplateColumns: `repeat(${events.length}, var(--timeline-step))` }}
            aria-label="Timeline events"
          >
            {events.map((event, index) => {
              const isTop = index % 2 === 0
              const column = index + 1
              return (
                <li
                  className={`timeline-node ${isTop ? 'timeline-node-top' : 'timeline-node-bottom'}`}
                  style={{ gridColumn: column }}
                  key={event.id}
                >
                  {isTop ? (
                    <>
                      {renderCard(event)}
                      <span className="timeline-stem" aria-hidden="true" />
                      <span className="timeline-dot" aria-hidden="true" />
                    </>
                  ) : (
                    <>
                      <span className="timeline-dot" aria-hidden="true" />
                      <span className="timeline-stem" aria-hidden="true" />
                      {renderCard(event)}
                    </>
                  )}
                </li>
              )
            })}
          </ol>
        </div>

        <button
          type="button"
          className="timeline-scroll-button timeline-scroll-button-right"
          onClick={() => scrollTimeline(1)}
          disabled={scrollPosition.atEnd}
          aria-label="Scroll timeline right"
        >
          <svg viewBox="0 0 24 24" aria-hidden="true">
            <path d="m9 5 7 7-7 7" />
          </svg>
        </button>
      </div>
    </section>
  )
}

export default Timeline
