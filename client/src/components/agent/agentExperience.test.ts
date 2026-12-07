import { describe, expect, it } from 'vitest'
import {
  buildRetrievalSummary,
  conversationEntities,
  conversationTitle,
  entityRoute,
  normalizeAgentResult,
  restoreConversations,
  type AgentConversation,
} from './agentExperience'

const product = {
  entity_type: 'data_product' as const,
  entity_id: 42,
  name: 'Customer overview',
  description: 'A current customer view.',
  domain: { id: 7, name: 'Customer' },
  status: 'published',
  score: 0.91,
  score_breakdown: null,
  explanation: {
    matched_sources: [],
    matched_embedding_types: [],
    exact_match_fields: [],
    matched_relationships: [],
    summary_reasons: [],
  },
  matched_embedding_types: [],
  relationship_only: false,
}

const conversation: AgentConversation = {
  id: 'conversation-1',
  title: 'Find customer products',
  createdAt: '2026-10-20T10:00:00.000Z',
  updatedAt: '2026-10-20T10:01:00.000Z',
  selectedEntityKey: null,
  turns: [
    {
      id: 'turn-1',
      prompt: 'Find customer products',
      submittedAt: '2026-10-20T10:00:00.000Z',
      status: 'ready',
      entities: [
        {
          entityType: 'data_product',
          id: 42,
          name: 'Customer overview',
          description: 'A current customer view.',
          domain: { id: 7, name: 'Customer' },
          status: 'published',
        },
        {
          entityType: 'use_case',
          id: 9,
          name: 'Retention alerts',
          status: 'active',
        },
      ],
      degraded: false,
    },
  ],
}

describe('agent experience presentation', () => {
  it('normalizes only the marketplace metadata returned by semantic retrieval', () => {
    expect(normalizeAgentResult(product)).toEqual({
      entityType: 'data_product',
      id: 42,
      name: 'Customer overview',
      description: 'A current customer view.',
      domain: { id: 7, name: 'Customer' },
      status: 'published',
    })
  })

  it('composes accurate singular and plural counts without using similarity scores', () => {
    expect(buildRetrievalSummary([conversation.turns[0].entities[0]])).toBe(
      'I found 1 relevant data product. Matching marketplace sources: Customer overview.',
    )
    expect(buildRetrievalSummary(conversation.turns[0].entities)).toBe(
      'I found 1 relevant data product, 1 relevant use case. Matching marketplace sources: Customer overview and Retention alerts.',
    )
    expect(
      buildRetrievalSummary([
        conversation.turns[0].entities[0],
        { ...conversation.turns[0].entities[0], id: 43, name: 'Customer timeline' },
      ]),
    ).toBe(
      'I found 2 relevant data products. Matching marketplace sources: Customer overview and Customer timeline.',
    )
  })

  it('deduplicates sources across conversation turns and maps existing detail routes', () => {
    expect(
      conversationEntities({
        ...conversation,
        turns: [
          ...conversation.turns,
          {
            ...conversation.turns[0],
            id: 'turn-2',
          },
        ],
      }),
    ).toHaveLength(2)
    expect(entityRoute(conversation.turns[0].entities[0])).toBe('products/42')
    expect(
      entityRoute({ entityType: 'business_term', id: 4, name: 'Churn', status: 'active' }),
    ).toBe('business-terms/4')
  })

  it('shortens the conversation title from the first prompt and restores interrupted searches', () => {
    expect(conversationTitle('A question\nwith   extra spaces')).toBe(
      'A question with extra spaces',
    )
    expect(conversationTitle('A customer marketplace question that is much too long to fit')).toBe(
      'A customer marketplace question that is much...',
    )
    const restored = restoreConversations([
      {
        ...conversation,
        turns: [{ ...conversation.turns[0], status: 'loading' }],
      },
    ])
    expect(restored?.[0].turns[0].status).toBe('error')
    expect(restoreConversations({ not: 'a conversation list' })).toBeNull()
  })
})

it('keeps technical asset routes and citations separate from semantic discovery types', async () => {
  // A lineage source navigates to its Asset and can be restored with conversation history.
  const { answerSegments } = await import('./agentExperience')
  const asset = { entityType: 'data_asset' as const, id: 12, name: 'Accounts', status: 'active' }
  expect(entityRoute(asset)).toBe('assets/12')
  expect(buildRetrievalSummary([asset])).toContain('1 relevant data asset')
  expect(answerSegments('Uses Accounts [data_asset:12]', [asset])[1]?.entity).toEqual(asset)
  expect(answerSegments('Unknown [data_asset:13]', [asset])[1]?.entity).toBeUndefined()
  const restored = restoreConversations([
    { ...conversation, turns: [{ ...conversation.turns[0], entities: [asset] }] },
  ])
  expect(restored?.[0]?.turns[0]?.entities[0]).toEqual(asset)
})

it('routes saved access reviews to human confirmation and supports citations', async () => {
  // Review cards are navigation to saved intent, never model-generated submission links.
  const { answerSegments } = await import('./agentExperience')
  const review = {
    entityType: 'access_request' as const,
    id: 8,
    name: 'Access request for Retention',
    status: 'review_required',
  }
  expect(entityRoute(review)).toBe('access-requests/8')
  expect(answerSegments('Review [access_request:8]', [review])[1]?.entity).toEqual(review)
  expect(buildRetrievalSummary([review])).toContain('access request')
})

it('restores source-system cards and resolves only known source-system citations', async () => {
  // Source-system evidence uses its own detail route before selecting Assets for lineage.
  const { answerSegments } = await import('./agentExperience')
  const source = { entityType: 'source_system' as const, id: 18, name: 'CRM', status: 'active' }
  expect(entityRoute(source)).toBe('source-systems/18')
  expect(buildRetrievalSummary([source])).toContain('source system')
  expect(answerSegments('Recorded CRM [source_system:18]', [source])[1]?.entity).toEqual(source)
  expect(answerSegments('Unknown [source_system:19]', [source])[1]?.entity).toBeUndefined()
  const restored = restoreConversations([
    { ...conversation, turns: [{ ...conversation.turns[0], entities: [source] }] },
  ])
  expect(restored?.[0]?.turns[0]?.entities[0]).toEqual(source)
})

it('routes Data Domain governance evidence and resolves only known domain citations', async () => {
  // Stewardship findings link to their current Data Domain record.
  const { answerSegments } = await import('./agentExperience')
  const domain = {
    entityType: 'data_domain' as const,
    id: 21,
    name: 'Customer',
    status: 'current',
  }
  expect(entityRoute(domain)).toBe('domains/21')
  expect(buildRetrievalSummary([domain])).toContain('1 relevant data domain')
  expect(answerSegments('Customer [data_domain:21]', [domain])[1]?.entity).toEqual(domain)
  expect(answerSegments('Unknown [data_domain:22]', [domain])[1]?.entity).toBeUndefined()
  const restored = restoreConversations([
    { ...conversation, turns: [{ ...conversation.turns[0], entities: [domain] }] },
  ])
  expect(restored?.[0]?.turns[0]?.entities[0]).toEqual(domain)
})

it('restores issue cards and only links issue citations backed by authorized sources', async () => {
  // Issue navigation uses its own resource identity rather than a linked Product's permissions.
  const { answerSegments } = await import('./agentExperience')
  const issue = {
    entityType: 'data_issue' as const,
    id: 23,
    name: 'Synthetic issue',
    status: 'IN_PROGRESS',
  }
  expect(entityRoute(issue)).toBe('data-issues/23')
  expect(buildRetrievalSummary([issue])).toContain('1 relevant data issue')
  expect(answerSegments('Open [data_issue:23]', [issue])[1]?.entity).toEqual(issue)
  expect(answerSegments('Unknown [data_issue:24]', [issue])[1]?.entity).toBeUndefined()
  const restored = restoreConversations([
    { ...conversation, turns: [{ ...conversation.turns[0], entities: [issue] }] },
  ])
  expect(restored?.[0]?.turns[0]?.entities[0]).toEqual(issue)
})
