import {
  Award,
  Bell,
  BookOpen,
  Building2,
  CalendarDays,
  ChartNoAxesColumnIncreasing,
  ChartNoAxesCombined,
  ChartPie,
  Cloud,
  Cpu,
  CreditCard,
  Database,
  FileText,
  Flag,
  Folder,
  Globe2,
  Heart,
  Layers3,
  Leaf,
  Lightbulb,
  Link,
  Lock,
  MessageCircle,
  Network,
  Server,
  Settings,
  Shield,
  Star,
  Tag,
  Target,
  TrendingUp,
  Users,
} from '@lucide/vue'
import type { EntityIconOption } from '../shared/entityIcons'

export const DEFAULT_DOMAIN_ICON = 'layers-3' as const

export const DOMAIN_ICONS = [
  {
    key: 'chart-no-axes-combined',
    label: 'Chart',
    keywords: ['analytics', 'metrics'],
    icon: ChartNoAxesCombined,
  },
  { key: 'database', label: 'Database', keywords: ['data', 'storage', 'platform'], icon: Database },
  { key: 'users', label: 'Users', keywords: ['customer', 'people', 'hr'], icon: Users },
  { key: 'shield', label: 'Shield', keywords: ['risk', 'security', 'insurance'], icon: Shield },
  { key: 'building-2', label: 'Building', keywords: ['business', 'company'], icon: Building2 },
  { key: 'globe-2', label: 'Globe', keywords: ['geography', 'international'], icon: Globe2 },
  { key: 'layers-3', label: 'Layers', keywords: ['domain', 'group'], icon: Layers3 },
  { key: 'settings', label: 'Settings', keywords: ['operations', 'configuration'], icon: Settings },
  { key: 'credit-card', label: 'Credit card', keywords: ['finance', 'payment'], icon: CreditCard },
  { key: 'trending-up', label: 'Trending up', keywords: ['finance', 'growth'], icon: TrendingUp },
  { key: 'chart-pie', label: 'Pie chart', keywords: ['analytics', 'finance'], icon: ChartPie },
  { key: 'target', label: 'Target', keywords: ['goals', 'products'], icon: Target },
  { key: 'lightbulb', label: 'Lightbulb', keywords: ['ideas', 'innovation'], icon: Lightbulb },
  { key: 'file-text', label: 'File text', keywords: ['documents', 'regulation'], icon: FileText },
  { key: 'link', label: 'Link', keywords: ['relationships'], icon: Link },
  { key: 'network', label: 'Network', keywords: ['technology', 'connections'], icon: Network },
  { key: 'server', label: 'Server', keywords: ['technology', 'platform'], icon: Server },
  { key: 'cloud', label: 'Cloud', keywords: ['technology', 'platform'], icon: Cloud },
  { key: 'lock', label: 'Lock', keywords: ['security', 'privacy'], icon: Lock },
  { key: 'cpu', label: 'CPU', keywords: ['technology', 'computing'], icon: Cpu },
  {
    key: 'chart-no-axes-column-increasing',
    label: 'Bar chart',
    keywords: ['analytics', 'metrics'],
    icon: ChartNoAxesColumnIncreasing,
  },
  { key: 'calendar-days', label: 'Calendar', keywords: ['planning', 'time'], icon: CalendarDays },
  { key: 'folder', label: 'Folder', keywords: ['documents', 'files'], icon: Folder },
  { key: 'tag', label: 'Tag', keywords: ['products', 'classification'], icon: Tag },
  { key: 'book-open', label: 'Book', keywords: ['knowledge', 'glossary'], icon: BookOpen },
  { key: 'heart', label: 'Heart', keywords: ['health', 'care'], icon: Heart },
  { key: 'leaf', label: 'Leaf', keywords: ['environment', 'sustainability'], icon: Leaf },
  {
    key: 'message-circle',
    label: 'Message',
    keywords: ['communication', 'customer'],
    icon: MessageCircle,
  },
  { key: 'flag', label: 'Flag', keywords: ['country', 'geography'], icon: Flag },
  { key: 'star', label: 'Star', keywords: ['important', 'quality'], icon: Star },
  { key: 'bell', label: 'Bell', keywords: ['alerts', 'notifications'], icon: Bell },
  { key: 'award', label: 'Award', keywords: ['quality', 'recognition'], icon: Award },
] as const satisfies readonly EntityIconOption[]

export type DomainIconKey = (typeof DOMAIN_ICONS)[number]['key']

const iconsByKey = new Map(DOMAIN_ICONS.map((option) => [option.key, option]))

export function resolveDomainIcon(iconKey: string | null | undefined) {
  return iconsByKey.get(iconKey as DomainIconKey)?.icon ?? iconsByKey.get(DEFAULT_DOMAIN_ICON)!.icon
}
