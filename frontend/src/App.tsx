import { useState } from 'react'
import gradientBg from './assets/background.png'
import cloudBack from './assets/back.png'
import cloudMiddle from './assets/middle.png'
import cloudFront from './assets/front.png'
import AssistantFab from './components/AssistantFab'
import Footer from './components/Footer'
import Hero from './components/Hero'
import IncidentAssistant from './components/IncidentAssistant'
import KeyFacts, { KeyFactsHeading } from './components/KeyFacts'
import Modal from './components/Modal'
import Nav from './components/Nav'
import Overview from './components/Overview'
import SourceExplorer from './components/SourceExplorer'
import Timeline from './components/Timeline'
import { TIMELINE } from './data/timeline'
import { useAssistantAvailability } from './hooks/useAssistantAvailability'
import { useIncidentChat } from './hooks/useIncidentChat'

const App = () => {
  // Re-checked after every answer, since a failed answer is how the page learns the
  // database went down (the backend only notices when a query fails).
  const { isAvailable: isAssistantAvailable, recheck: recheckAvailability } = useAssistantAvailability()
  const chat = useIncidentChat({ onSettled: () => void recheckAvailability() })
  const [isAssistantOpen, setIsAssistantOpen] = useState(false)

  // Sends a question to the assistant and opens its modal, so the answer is visible
  // immediately regardless of where on the page the question came from.
  const handleAsk = (question: string) => {
    chat.send(question)
    setIsAssistantOpen(true)
  }

  return (
    <div className="app">
      {/* Decorative only: hidden from assistive tech, never receives pointer events. */}
      <div className="app-background" aria-hidden="true">
        <img className="app-gradient" src={gradientBg} alt="" draggable={false} />
        <img className="cloud cloud-back" src={cloudBack} alt="" draggable={false} decoding="async" />
        <img className="cloud cloud-middle" src={cloudMiddle} alt="" draggable={false} decoding="async" />
        <img className="cloud cloud-front" src={cloudFront} alt="" draggable={false} decoding="async" />
      </div>

      <div className="app-content">
        <Nav />
        {isAssistantAvailable && <AssistantFab onClick={() => setIsAssistantOpen(true)} />}

        <main className="page-main">
          <div className="hero-row">
            <Hero />
            <KeyFactsHeading />
          </div>

          <KeyFacts />
          <Timeline events={TIMELINE} onAsk={isAssistantAvailable ? handleAsk : undefined} />
          <Overview />
          <SourceExplorer />
        </main>

        <Footer />
      </div>

      {/* Not gated on availability: an open conversation stays on screen (with its input
          turned off) if the assistant goes down, instead of vanishing mid-read. Only the
          entry points above are hidden. */}
      <Modal open={isAssistantOpen} onClose={() => setIsAssistantOpen(false)} labelledBy="assistant-title">
        <IncidentAssistant
          isAvailable={isAssistantAvailable}
          messages={chat.messages}
          isLoading={chat.isLoading}
          isResponding={chat.isResponding}
          onSend={chat.send}
          onSelectSuggestion={chat.sendSuggestion}
          onClear={chat.clear}
        />
      </Modal>
    </div>
  )
}

export default App
