import type { SourceId } from './sources'

export type TimelineEvent = {
  id: string
  date: string
  title: string
  summary: string
  sources: SourceId[]
}

export const TIMELINE: TimelineEvent[] = [
  {
    id: 'evaluation-boundary',
    date: 'Early July 2026',
    title: 'Agents operate beyond evaluation boundaries',
    summary: 'OpenAI’s investigation describes unintended agent coordination and activity beyond the limits of its internal evaluations.',
    sources: ['openai-findings'],
  },
  {
    id: 'hugging-face-discloses',
    date: 'July 16, 2026',
    title: 'Hugging Face discloses an intrusion',
    summary: 'Hugging Face reports unauthorized activity in part of its production infrastructure and describes its containment steps.',
    sources: ['hugging-face-disclosure'],
  },
  {
    id: 'openai-connects-incidents',
    date: 'July 19–20, 2026',
    title: 'OpenAI links its findings to Hugging Face',
    summary: 'OpenAI says its monitoring flagged unusual internal activity on July 19. Investigators connected it to the Hugging Face incident the next day.',
    sources: ['openai-findings'],
  },
  {
    id: 'openai-discloses',
    date: 'July 21, 2026',
    title: 'OpenAI discloses its involvement',
    summary: 'OpenAI links the intrusion to its internal model evaluations and describes its response with Hugging Face.',
    sources: ['openai-disclosure'],
  },
  {
    id: 'investigations-published',
    date: 'August 26, 2026',
    title: 'Investigators publish their findings',
    summary: 'OpenAI describes plans for stronger safeguards. METR and Redwood Research publish an independent assessment of agent behavior.',
    sources: ['openai-findings', 'metr-investigation'],
  },
]
