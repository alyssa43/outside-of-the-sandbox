type SuggestedQuestion = {
  // Must match the keys in backend/assistant/suggested.py.
  id: string
  question: string
}

export const SUGGESTED_QUESTIONS: SuggestedQuestion[] = [
  { id: 'what-happened', question: 'What happened in the July 2026 incident?' },
  { id: 'sandbox-escape', question: 'What did the incident reveal about isolation?' },
  { id: 'after-access', question: 'What did Hugging Face report about the impact?' },
  { id: 'response', question: 'What defensive lessons came out of the investigations?' },
]
