const Hero = () => {
  return (
    <section className="hero" id="home" aria-labelledby="hero-title">
      <p className="hero-badge">OpenAI–Hugging Face incident · July 2026</p>

      <div className="text-glow">
        <h1 className="hero-title" id="hero-title">
          Outside of the
          <br />
          Sandbox
        </h1>

        <p className="hero-intro">
          Follow what the companies disclosed, what investigators found, and what the incident teaches about AI agent containment.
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
