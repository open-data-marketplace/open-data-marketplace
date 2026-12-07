import {
  Activity,
  AppWindow,
  Bot,
  ChartNoAxesCombined,
  History,
  Info,
  Palette,
  KeyRound,
  SearchCheck,
  SlidersHorizontal,
} from '@lucide/vue'

// The navigation and welcome directory describe the same administrator tools.
export const settingsSections = [
  {
    key: 'overview',
    label: 'Overview',
    icon: Info,
    description: 'Find the right settings for your task.',
  },
  {
    key: 'branding',
    label: 'Branding & appearance',
    icon: Palette,
    description: 'Configure installation identity, theme and the main frontpage.',
  },
  {
    key: 'agents',
    label: 'External agents',
    icon: KeyRound,
    description:
      'Connect external agents, choose their allowed tools and manage token access and expiry.',
  },
  {
    key: 'applications',
    label: 'External apps',
    icon: AppWindow,
    description: 'Register applications and manage tokens for the Data Product publication API.',
  },
  {
    key: 'semantic',
    label: 'Semantic services',
    icon: Activity,
    description:
      'Check the indexing worker and embedding provider configuration, start available services and review indexed items.',
  },
  {
    key: 'statistics',
    label: 'Domain statistics',
    icon: ChartNoAxesCombined,
    description:
      'Compare users, Data Products, Use Cases, glossaries, Business Terms and Data Use Contracts across domains.',
  },
  {
    key: 'feature-scope',
    label: 'Allow contributions',
    icon: SlidersHorizontal,
    description:
      'Allow contributions to subject groups per Data Domain. Browsing and search remain available.',
  },
  {
    key: 'audit',
    label: 'Audit log',
    icon: History,
    description:
      'Review successful changes by people, external agents and external applications. Filter by action or identity and inspect changed records.',
  },
  {
    key: 'explorer',
    label: 'Audit explorer',
    icon: SearchCheck,
    description: 'Search and investigate changes across Marketplace subjects.',
  },
  {
    key: 'mcp',
    label: 'MCP log',
    icon: Bot,
    description:
      'Inspect tool calls, caller identities and execution outcomes, including denied and failed requests.',
  },
] as const

export type SettingsSection = (typeof settingsSections)[number]['key']
