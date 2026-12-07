type SuggestedQuestion = {
  // Must match the keys in backend/assistant/suggested.py.
  id: string
  question: string
}

export const SUGGESTED_QUESTIONS: SuggestedQuestion[] = [
  { id: 'what-happened', question: 'What happened in the fictional exercise?' },
  { id: 'sandbox-escape', question: 'Why did the helper matter to the sandbox boundary?' },
  { id: 'after-access', question: 'What could the team infer from the alert?' },
  { id: 'response', question: 'What did the team change before restarting?' },
]
