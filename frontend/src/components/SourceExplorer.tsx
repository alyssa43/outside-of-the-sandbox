import { SOURCES } from '../data/sources'

// "https://www.example.com/a/b" -> "example.com"
const getHost = (url: string) => {
  try {
    return new URL(url).hostname.replace(/^www\./, '')
  } catch {
    return url
  }
}

const SourceExplorer = () => {
  return (
    <section className="section" id="source-explorer" aria-labelledby="sources-title">
      <div className="text-glow">
        <p className="section-eyebrow">Source Explorer</p>
        <h2 className="section-title" id="sources-title">
          Where does this information come from?
        </h2>
        <p className="section-lede">
          Read the original disclosures and investigations behind the timeline and the assistant’s summaries.
        </p>
      </div>

      <ul className="sources-grid">
        {Object.entries(SOURCES).map(([id, { title, publisher, description, url }], index) => (
          <li key={id}>
            <article className="source-card frosted" id={id}>
              <p className="source-meta">
                <span className="source-number">{String(index + 1).padStart(2, '0')}</span>
                <span className="source-publisher">{publisher}</span>
              </p>

              <h3 className="source-title">{title}</h3>
              <p className="source-description">{description}</p>

              <a
                className="source-link"
                href={url}
                target="_blank"
                rel="noopener noreferrer"
                title={url}
                aria-label={`Read the original: ${title} (opens in a new tab)`}
              >
                {getHost(url)} <span aria-hidden="true">↗</span>
              </a>
            </article>
          </li>
        ))}
      </ul>
    </section>
  )
}

export default SourceExplorer
