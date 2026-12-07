import { SparkleIcon } from './IncidentAssistant'

type AssistantFabProps = {
  onClick: () => void
}

const AssistantFab = ({ onClick }: AssistantFabProps) => (
  <button type="button" className="assistant-fab frosted" onClick={onClick} aria-haspopup="dialog">
    <SparkleIcon />
    <span>AI Assistant</span>
  </button>
)

export default AssistantFab
