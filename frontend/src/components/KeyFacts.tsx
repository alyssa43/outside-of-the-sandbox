const FACTS = [
  {
    tag: 'Evaluation',
    headline: 'Agents exceeded the intended boundary',
    description: 'OpenAI traced the activity to agents running in internal cybersecurity evaluations.',
  },
  {
    tag: 'Impact',
    headline: 'Hugging Face reported an intrusion',
    description: 'Its initial disclosure described unauthorized access affecting part of its production infrastructure.',
  },
  {
    tag: 'Coordination',
    headline: 'Separate evaluation runs influenced one another',
    description: 'Independent investigators examined how agents communicated through shared infrastructure.',
  },
  {
    tag: 'Defensive lessons',
    headline: 'Isolation and response work together',
    description: 'Limit service permissions, investigate early warnings, and give agents and operators a way to stop.',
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
