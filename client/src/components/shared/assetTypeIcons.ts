import {
  Brain,
  Braces,
  Boxes,
  FileChartColumn,
  CircleHelp,
  Columns3,
  Database,
  DatabaseZap,
  Eye,
  File,
  Folder,
  HardDrive,
  LayoutDashboard,
  Library,
  RadioTower,
  Server,
  Table2,
} from '@lucide/vue'
import type { Component } from 'vue'

// Physical Asset kinds retain the same recognizable symbol across discovery and governance.
const iconByType: Record<string, Component> = {
  database: Database,
  catalog: Library,
  schema: Database,
  table: Table2,
  collection: Boxes,
  field: Braces,
  view: Eye,
  column: Columns3,
  volume: HardDrive,
  directory: Folder,
  file: File,
  dataset: DatabaseZap,
  data_model: Boxes,
  dashboard: LayoutDashboard,
  report: FileChartColumn,
  api: Braces,
  event: RadioTower,
  event_stream: RadioTower,
  stream: RadioTower,
  system: Server,
  ai_model: Brain,
}

const aliases: Record<string, string> = {
  catalogue: 'catalog',
  catalogs: 'catalog',
  catalogues: 'catalog',
  databases: 'database',
  schemas: 'schema',
  tables: 'table',
  collections: 'collection',
  fields: 'field',
  views: 'view',
  columns: 'column',
  files: 'file',
  data_set: 'dataset',
  data_sets: 'dataset',
  data_model: 'data_model',
  data_models: 'data_model',
  model: 'data_model',
  models: 'data_model',
  systems: 'system',
  ai_models: 'ai_model',
  dashboards: 'dashboard',
  reports: 'report',
  apis: 'api',
  events: 'event',
  streams: 'stream',
}

export function normalizeAssetType(value: string): string {
  const normalized = value
    .trim()
    .toLocaleLowerCase()
    .replace(/[\s-]+/g, '_')
    .replace(/_+/g, '_')
  return aliases[normalized] ?? normalized
}

export function assetTypeIcon(value: string): Component {
  return iconByType[normalizeAssetType(value)] ?? CircleHelp
}

const pluralLabels: Record<string, string> = {
  database: 'Databases',
  catalog: 'Catalogs',
  schema: 'Schemas',
  table: 'Tables',
  collection: 'Collections',
  field: 'Fields',
  view: 'Views',
  column: 'Columns',
  file: 'Files',
  dataset: 'Data sets',
  data_model: 'Data models',
  dashboard: 'Dashboards',
  report: 'Reports',
  api: 'APIs',
  event: 'Events',
  event_stream: 'Event streams',
  stream: 'Streams',
  system: 'Systems',
  ai_model: 'AI models',
}

export function assetTypeLabel(value: string, label: string, count: number): string {
  if (count === 1) return label
  return pluralLabels[normalizeAssetType(value)] ?? `${label}s`
}
