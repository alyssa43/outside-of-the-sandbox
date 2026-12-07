const Hero = () => {
  return (
    <section className="hero" id="home" aria-labelledby="hero-title">
      <p className="hero-badge">Fictional AI containment case study</p>

      <div className="text-glow">
        <h1 className="hero-title" id="hero-title">
          Outside of the
          <br />
          Sandbox
        </h1>

        <p className="hero-intro">
          Follow a simulated evaluation from the first alert through containment, investigation, and a safer restart.
        </p>
      </div>

      <div className="hero-actions">
        <a className="hero-btn hero-btn-primary" href="#timeline">
          Explore the timeline
        </a>
        <a className="hero-btn hero-btn-secondary" href="#source-explorer">
          Browse sources
        </a>
      </div>
    </section>
  )
}

export default Hero
