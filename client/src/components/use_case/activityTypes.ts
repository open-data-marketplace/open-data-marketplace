import type { UseCaseActivityResponse } from '../../services/useCaseActivities'

export type ActivityType = NonNullable<UseCaseActivityResponse['activity_type']>

// Share the execution classifications between the Activities list and the editor.
export const activityTypes = {
  manual: { label: 'Manual', description: 'Performed by a human.' },
  automated: { label: 'Automated', description: 'Executed by a system or application.' },
  ai_agentic: {
    label: 'AI / Agentic',
    description: 'Executed or supported by AI models or agents.',
  },
  hybrid: { label: 'Hybrid', description: 'Combines human and automated execution.' },
} satisfies Record<ActivityType, { label: string; description: string }>
