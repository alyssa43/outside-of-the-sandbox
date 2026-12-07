export const SOURCES = {
  'hugging-face-disclosure': {
    title: 'Security incident disclosure, July 2026',
    label: 'Hugging Face disclosure',
    publisher: 'Hugging Face',
    description: 'The July 16 disclosure describes what Hugging Face detected and how it responded.',
    url: 'https://huggingface.co/blog/security-incident-july-2026',
  },
  'openai-disclosure': {
    title: 'OpenAI and Hugging Face partner to address security incident during model evaluation',
    label: 'OpenAI disclosure',
    publisher: 'OpenAI',
    description: 'The July 21 disclosure connects the incident to OpenAI’s internal model evaluations.',
    url: 'https://openai.com/index/hugging-face-model-evaluation-security-incident/',
  },
  'openai-findings': {
    title: 'The Hugging Face incident and the road ahead',
    label: 'OpenAI investigation',
    publisher: 'OpenAI',
    description: 'The August 26 findings cover model behavior, containment, monitoring, and incident response.',
    url: 'https://openai.com/index/hugging-face-incident-and-the-road-ahead/',
  },
  'metr-investigation': {
    title: 'Independent investigation of agent behavior during the incident',
    label: 'METR and Redwood Research',
    publisher: 'METR and Redwood Research',
    description: 'The August 26 independent report examines how agents coordinated and describes the scope of its review.',
    url: 'https://metr.org/blog/2026-08-26-openai-hugging-face-incident-investigation/',
  },
}

export type SourceId = keyof typeof SOURCES
