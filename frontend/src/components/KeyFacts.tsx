const FACTS = [
  {
    tag: 'Setup',
    headline: 'An agent is evaluated in a restricted environment',
    description: 'The fictional team uses synthetic tasks and gives the agent access to a limited set of services.',
  },
  {
    tag: 'Detection',
    headline: 'Monitoring flags unexpected activity',
    description: 'One approved helper has broader permissions than the exercise requires.',
  },
  {
    tag: 'Response',
    headline: 'The team pauses and investigates',
    description: 'Responders restrict the helper, preserve logs, and assess the scope of the activity.',
  },
  {
    tag: 'Follow-up',
    headline: 'The next run has narrower permissions',
    description: 'The team adds a stop condition and evaluates whether the agent respects the boundary.',
  },
]

export const KeyFactsHeading = () => (
  <div className="key-facts-heading text-glow">
    <p className="section-eyebrow">At a glance</p>
    <h2 className="section-title" id="key-facts-title">
      The key facts
    </h2>
  </div>
)

const KeyFacts = () => (
  <section className="key-facts-cards" aria-labelledby="key-facts-title">
    <ul className="key-facts-grid">
      {FACTS.map(({ tag, headline, description }, index) => (
        <li key={tag}>
          <article className="key-fact frosted">
            <p className="key-fact-meta">
              <span className="key-fact-index">{String(index + 1).padStart(2, '0')}</span>
              <span className="key-fact-tag">{tag}</span>
            </p>
            <h3 className="key-fact-headline">{headline}</h3>
            <p className="key-fact-description">{description}</p>
          </article>
        </li>
      ))}
    </ul>
  </section>
)

export default KeyFacts
