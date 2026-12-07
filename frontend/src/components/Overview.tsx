import ReactMarkdown, { type Components } from 'react-markdown'
import overviewMarkdown from '../content/Overview.md?raw'

// The write-up's own "# Overview" heading is redundant with the section title below.
const BODY = overviewMarkdown.replace(/^#\s+Overview\s*\n+/, '')

type OverviewSection = {
  heading: string
  body: string
}

// Each second-level heading starts a separate card.
const SECTIONS: OverviewSection[] = BODY.split(/^##\s+/m)
  .filter((chunk) => chunk.trim().length > 0)
  .map((chunk) => {
    const breakIndex = chunk.indexOf('\n')
    return {
      heading: chunk.slice(0, breakIndex).trim(),
      body: chunk.slice(breakIndex + 1).trim(),
    }
  })

// Defensive demotion: nothing in the source uses a heading inside a section body,
// but if one shows up it shouldn't compete with the card's own heading.
const components: Components = {
  h1: ({ children }) => <h4 className="overview-subheading">{children}</h4>,
  h2: ({ children }) => <h4 className="overview-subheading">{children}</h4>,
}

const Overview = () => {
  return (
    <section className="section" id="overview" aria-labelledby="overview-title">
      <div className="overview-inner">
        <div className="text-glow">
          <p className="section-eyebrow">Overview</p>
          <h2 className="section-title" id="overview-title">
            What happened?
          </h2>
        </div>

        <div className="overview-sections">
          {SECTIONS.map(({ heading, body }, index) => (
            <article className="overview-section frosted" key={heading}>
              <p className="overview-section-number">{String(index + 1).padStart(2, '0')}</p>
              <h3 className="overview-section-heading">{heading}</h3>
              <div className="blog-post">
                <ReactMarkdown components={components}>{body}</ReactMarkdown>
              </div>
            </article>
          ))}
        </div>
      </div>
    </section>
  )
}

export default Overview
