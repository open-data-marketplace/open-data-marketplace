import type { RetrievalResult } from '../../services/generated/retrieval_result'
import type { ChatSource } from '../../services/generated/chat_source'

export type AgentEntityType = ChatSource['entity_type']

export interface AgentEntity {
  entityType: AgentEntityType
  id: number
  name: string
  description?: string | null
  domain?: { id: number; name: string } | null
  status: string
  evidence?: string[]
}

export interface AgentTurn {
  id: string
  prompt: string
  submittedAt: string
  status: 'loading' | 'ready' | 'error'
  entities: AgentEntity[]
  degraded: boolean
  partial?: boolean
  answer?: string
  activity?: string
  executionStep?: number
  cancelled?: boolean
  error?: string
  requestId?: string
}

export interface AgentConversation {
  id: string
  title: string
  createdAt: string
  updatedAt: string
  selectedEntityKey: string | null
  turns: AgentTurn[]
  serverId?: string
}

const entityLabels: Record<AgentEntityType, { singular: string; plural: string }> = {
  data_product: { singular: 'data product', plural: 'data products' },
  use_case: { singular: 'use case', plural: 'use cases' },
  business_term: { singular: 'business term', plural: 'business terms' },
  data_asset: { singular: 'data asset', plural: 'data assets' },
  data_domain: { singular: 'data domain', plural: 'data domains' },
  data_issue: { singular: 'data issue', plural: 'data issues' },
  source_system: { singular: 'source system', plural: 'source systems' },
  access_request: { singular: 'access request', plural: 'access requests' },
}

export function normalizeAgentResult(result: RetrievalResult): AgentEntity {
  return {
    entityType: result.entity_type,
    id: result.entity_id,
    name: result.name,
    description: result.description,
    domain: result.domain,
    status: result.status,
  }
}

export function entityKey(entity: Pick<AgentEntity, 'entityType' | 'id'>): string {
  return `${entity.entityType}:${entity.id}`
}

export function conversationEntities(conversation: AgentConversation | null): AgentEntity[] {
  const unique = new Map<string, AgentEntity>()
  for (const turn of conversation?.turns ?? []) {
    for (const entity of turn.entities) {
      if (!unique.has(entityKey(entity))) unique.set(entityKey(entity), entity)
    }
  }
  return [...unique.values()]
}

export function buildRetrievalSummary(entities: AgentEntity[]): string {
  if (!entities.length) {
    return 'I could not find relevant marketplace matches for this question. Try using a business term, domain, data product, or use-case name.'
  }

  const counts = new Map<AgentEntityType, number>()
  for (const entity of entities) {
    counts.set(entity.entityType, (counts.get(entity.entityType) ?? 0) + 1)
  }
  const countsText = [...counts.entries()]
    .map(
      ([type, count]) =>
        `${count} relevant ${count === 1 ? entityLabels[type].singular : entityLabels[type].plural}`,
    )
    .join(', ')
  const names = entities.map((entity) => entity.name)
  const sourceNames =
    names.length === 1
      ? names[0]
      : `${names.slice(0, -1).join(', ')} and ${names[names.length - 1]}`

  return `I found ${countsText}. Matching marketplace sources: ${sourceNames}.`
}

export function conversationTitle(prompt: string): string {
  const title = prompt.replace(/\s+/g, ' ').trim()
  return title.length > 48 ? `${title.slice(0, 45).trimEnd()}...` : title
}

export function entityRoute(entity: AgentEntity): string {
  const routeByType: Record<AgentEntityType, string> = {
    data_product: 'products',
    use_case: 'use-cases',
    business_term: 'business-terms',
    data_asset: 'assets',
    data_domain: 'domains',
    data_issue: 'data-issues',
    access_request: 'access-requests',
    source_system: 'source-systems',
  }
  return `${routeByType[entity.entityType]}/${entity.id}`
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null
}

function isAgentEntity(value: unknown): value is AgentEntity {
  return (
    isRecord(value) &&
    (value.entityType === 'data_product' ||
      value.entityType === 'use_case' ||
      value.entityType === 'business_term' ||
      value.entityType === 'data_asset' ||
      value.entityType === 'data_domain' ||
      value.entityType === 'data_issue' ||
      value.entityType === 'source_system' ||
      value.entityType === 'access_request') &&
    typeof value.id === 'number' &&
    typeof value.name === 'string' &&
    typeof value.status === 'string' &&
    (value.description === undefined ||
      value.description === null ||
      typeof value.description === 'string') &&
    (value.domain === undefined ||
      value.domain === null ||
      (isRecord(value.domain) &&
        typeof value.domain.id === 'number' &&
        typeof value.domain.name === 'string'))
  )
}

function isAgentTurn(value: unknown): value is AgentTurn {
  return (
    isRecord(value) &&
    typeof value.id === 'string' &&
    typeof value.prompt === 'string' &&
    typeof value.submittedAt === 'string' &&
    (value.status === 'loading' || value.status === 'ready' || value.status === 'error') &&
    Array.isArray(value.entities) &&
    value.entities.every(isAgentEntity) &&
    typeof value.degraded === 'boolean'
  )
}

function isAgentConversation(value: unknown): value is AgentConversation {
  return (
    isRecord(value) &&
    typeof value.id === 'string' &&
    typeof value.title === 'string' &&
    typeof value.createdAt === 'string' &&
    Number.isFinite(Date.parse(value.createdAt)) &&
    typeof value.updatedAt === 'string' &&
    Number.isFinite(Date.parse(value.updatedAt)) &&
    (typeof value.selectedEntityKey === 'string' || value.selectedEntityKey === null) &&
    Array.isArray(value.turns) &&
    value.turns.every(isAgentTurn)
  )
}

export function restoreConversations(value: unknown): AgentConversation[] | null {
  if (!Array.isArray(value) || !value.every(isAgentConversation)) return null
  return value.map((conversation) => ({
    ...conversation,
    turns: conversation.turns.map((turn) =>
      turn.status === 'loading' ? { ...turn, status: 'error' } : turn,
    ),
  }))
}

export function answerSegments(
  answer: string,
  entities: AgentEntity[],
): { text: string; entity?: AgentEntity }[] {
  // Only authorized structured sources can turn a generated citation into navigation.
  const segments: { text: string; entity?: AgentEntity }[] = []
  let offset = 0
  for (const match of answer.matchAll(
    /\[(data_product|use_case|business_term|data_asset|data_domain|data_issue|access_request|source_system):([1-9]\d*)\]/g,
  )) {
    const index = entities.findIndex((entity) => entityKey(entity) === `${match[1]}:${match[2]}`)
    segments.push({ text: answer.slice(offset, match.index) })
    segments.push(
      index >= 0 ? { text: `[${index + 1}]`, entity: entities[index] } : { text: match[0] },
    )
    offset = match.index + match[0].length
  }
  segments.push({ text: answer.slice(offset) })
  return segments
}
