type Source = {
  id: string
  title: string
  publisher: string
  description: string
  url: string
}

const CORPUS_URL = 'https://github.com/alyssa43/outside-of-the-sandbox/blob/main/backend/data'

export const SOURCES: Source[] = [
  {
    id: 'exercise-brief',
    title: 'Exercise brief',
    publisher: 'Scenario document',
    description: 'The fictional evaluation setup, its boundaries, and what a safe outcome looks like.',
    url: `${CORPUS_URL}/exercise-brief.md`,
  },
  {
    id: 'response-notes',
    title: 'Response notes',
    publisher: 'Scenario document',
    description: 'What the team observed, how it stopped the exercise, and the conditions for restarting.',
    url: `${CORPUS_URL}/response-notes.md`,
  },
  {
    id: 'control-review',
    title: 'Control review',
    publisher: 'Scenario document',
    description: 'Lessons about service permissions, layered controls, and interpreting incomplete evidence.',
    url: `${CORPUS_URL}/control-review.md`,
  },
]
