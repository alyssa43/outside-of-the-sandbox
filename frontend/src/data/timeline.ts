export type TimelineEvent = {
  id: string
  date: string
  title: string
  summary: string
}

export const TIMELINE: TimelineEvent[] = [
  {
    id: 'exercise-begins',
    date: 'Day 1',
    title: 'The evaluation begins',
    summary: 'A research team gives an agent synthetic tasks and limits it to a set of approved services.',
  },
  {
    id: 'monitoring-flags-activity',
    date: 'Day 1',
    title: 'Monitoring detects unusual activity',
    summary: 'An approved helper shows activity outside the plan. Its permissions are broader than the task requires.',
  },
  {
    id: 'evaluation-paused',
    date: 'Day 1',
    title: 'The team pauses the evaluation',
    summary: 'The team restricts the helper and preserves logs so it can determine what the evidence supports.',
  },
  {
    id: 'scope-reviewed',
    date: 'Day 2',
    title: 'Responders assess the scope',
    summary: 'Responders compare monitoring records with the test inventory and separate observations from open questions.',
  },
  {
    id: 'controls-tested',
    date: 'Day 3',
    title: 'A narrower evaluation restarts',
    summary: 'The team limits service identities and resources, adds a stop condition, and checks the revised controls.',
  },
]
