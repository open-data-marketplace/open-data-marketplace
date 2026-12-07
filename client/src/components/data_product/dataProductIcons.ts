import {
  Activity,
  Boxes,
  Building2,
  Cable,
  ChartColumn,
  ChartLine,
  ChartNoAxesColumnIncreasing,
  ChartNoAxesCombined,
  ChartPie,
  Cloud,
  CloudCog,
  Database,
  Files,
  FileSpreadsheet,
  Folder,
  Gauge,
  GitBranch,
  Globe2,
  HardDrive,
  Layers3,
  Lightbulb,
  Network,
  Package,
  Search,
  Server,
  ShieldCheck,
  TableProperties,
  Target,
  TrendingUp,
  UserRound,
  Users,
  Workflow,
} from '@lucide/vue'
import type { Component } from 'vue'
import type { EntityIconOption } from '../shared/entityIcons'

export const DEFAULT_DATA_PRODUCT_ICON = 'database'

export const DATA_PRODUCT_ICONS = [
  { key: 'database', label: 'Database', keywords: ['data', 'dataset', 'storage'], icon: Database },
  {
    key: 'tables',
    label: 'Tables',
    keywords: ['table', 'properties', 'dataset', 'spreadsheet'],
    icon: TableProperties,
  },
  { key: 'files', label: 'Files', keywords: ['file', 'documents', 'assets'], icon: Files },
  {
    key: 'spreadsheet',
    label: 'Spreadsheet',
    keywords: ['file', 'table', 'excel', 'rows'],
    icon: FileSpreadsheet,
  },
  {
    key: 'folder',
    label: 'Folder',
    keywords: ['directory', 'collection', 'storage'],
    icon: Folder,
  },
  { key: 'boxes', label: 'Boxes', keywords: ['data', 'assets', 'collection'], icon: Boxes },
  { key: 'package', label: 'Package', keywords: ['product', 'bundle', 'assets'], icon: Package },
  { key: 'layers', label: 'Layers', keywords: ['data', 'stack', 'architecture'], icon: Layers3 },
  {
    key: 'server',
    label: 'Server',
    keywords: ['infrastructure', 'storage', 'compute'],
    icon: Server,
  },
  {
    key: 'hard-drive',
    label: 'Hard drive',
    keywords: ['storage', 'disk', 'infrastructure'],
    icon: HardDrive,
  },
  { key: 'cloud', label: 'Cloud', keywords: ['storage', 'platform', 'hosting'], icon: Cloud },
  {
    key: 'cloud-settings',
    label: 'Cloud settings',
    keywords: ['cloud', 'configuration', 'platform'],
    icon: CloudCog,
  },
  {
    key: 'network',
    label: 'Network',
    keywords: ['connectivity', 'systems', 'workflow'],
    icon: Network,
  },
  {
    key: 'workflow',
    label: 'Workflow',
    keywords: ['process', 'network', 'pipeline'],
    icon: Workflow,
  },
  { key: 'branch', label: 'Branch', keywords: ['git', 'workflow', 'network'], icon: GitBranch },
  {
    key: 'cable',
    label: 'Cable',
    keywords: ['connection', 'connectivity', 'integration'],
    icon: Cable,
  },
  {
    key: 'analytics',
    label: 'Analytics',
    keywords: ['insights', 'metrics', 'data'],
    icon: ChartNoAxesCombined,
  },
  {
    key: 'chart',
    label: 'Chart',
    keywords: ['analytics', 'report', 'metrics'],
    icon: ChartNoAxesColumnIncreasing,
  },
  {
    key: 'pie-chart',
    label: 'Pie chart',
    keywords: ['chart', 'analytics', 'distribution'],
    icon: ChartPie,
  },
  { key: 'trending-up', label: 'Trending up', keywords: ['growth', 'analytics'], icon: TrendingUp },
  { key: 'gauge', label: 'Gauge', keywords: ['metrics', 'performance', 'analytics'], icon: Gauge },
  {
    key: 'activity',
    label: 'Activity',
    keywords: ['metrics', 'monitoring', 'events'],
    icon: Activity,
  },
  {
    key: 'bar-chart',
    label: 'Bar chart',
    keywords: ['chart', 'analytics', 'columns'],
    icon: ChartColumn,
  },
  {
    key: 'line-chart',
    label: 'Line chart',
    keywords: ['chart', 'analytics', 'trend'],
    icon: ChartLine,
  },
  { key: 'users', label: 'Users', keywords: ['customer', 'people', 'subject'], icon: Users },
  { key: 'person', label: 'Person', keywords: ['customer', 'user', 'subject'], icon: UserRound },
  {
    key: 'building',
    label: 'Building',
    keywords: ['organisation', 'company', 'business'],
    icon: Building2,
  },
  { key: 'globe', label: 'Globe', keywords: ['global', 'world', 'geography'], icon: Globe2 },
  {
    key: 'security',
    label: 'Security',
    keywords: ['protection', 'trust', 'certification'],
    icon: ShieldCheck,
  },
  { key: 'search', label: 'Search', keywords: ['discovery', 'find', 'catalogue'], icon: Search },
  { key: 'target', label: 'Target', keywords: ['goal', 'use case', 'focus'], icon: Target },
  {
    key: 'lightbulb',
    label: 'Lightbulb',
    keywords: ['insight', 'idea', 'analytics'],
    icon: Lightbulb,
  },
] satisfies readonly EntityIconOption[]

const iconsByKey = new Map(DATA_PRODUCT_ICONS.map((option) => [option.key, option]))

export function isValidDataProductIcon(key: string | null | undefined): key is string {
  return key !== undefined && key !== null && iconsByKey.has(key)
}

export function getDataProductIcon(key: string | null | undefined): Component {
  return iconsByKey.get(isValidDataProductIcon(key) ? key : DEFAULT_DATA_PRODUCT_ICON)!.icon
}
