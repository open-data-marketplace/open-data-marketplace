import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import * as chat from '../../services/agentChat'
import type { ChatConversation } from '../../services/generated/chat_conversation'
import type { ChatEvent } from '../../services/generated/chat_event'
import type { ChatSource } from '../../services/generated/chat_source'
import AgentPage from './AgentPage.vue'

vi.mock('../../services/agentChat', () => ({
  listAgentConversations: vi.fn(),
  createAgentConversation: vi.fn(),
  getAgentConversation: vi.fn(),
  getAgentInvestigation: vi.fn(),
  getAgentEvidence: vi.fn(),
  continueAgentInvestigation: vi.fn(),
  selectAgentEvidenceRecord: vi.fn(),
  streamAgentMessage: vi.fn(),
  deleteAgentConversation: vi.fn(),
  deleteAllAgentConversations: vi.fn(),
}))

const source: ChatSource = {
  entity_type: 'data_product',
  entity_id: 42,
  name: 'Customer 360',
  description: 'Customer information',
  domain: { id: 2, name: 'Customer' },
  status: 'published',
  url: '#products/42',
}
const conversation: ChatConversation = {
  id: 'server-chat',
  title: 'Customer retention',
  created_at: '2026-01-01T10:00:00',
  updated_at: '2026-01-01T10:00:00',
  turns: [],
}

function event(type: ChatEvent['type'], text = '', sources = [source]): ChatEvent {
  // Use the generated server contract for every mocked stream event.
  return {
    type,
    text,
    sources,
    conversation_id: conversation.id,
    message_id: 'server-message',
    sequence: 1,
    degraded: false,
  }
}

async function submit(wrapper: ReturnType<typeof mount>, question = 'Find customer data') {
  // Exercise the semantic form control used by keyboard and pointer submissions.
  await wrapper.get('textarea').setValue(question)
  await wrapper.get('form').trigger('submit')
  await flushPromises()
}

beforeEach(() => {
  vi.resetAllMocks()
  HTMLDialogElement.prototype.showModal = function () {
    this.setAttribute('open', '')
  }
  HTMLDialogElement.prototype.close = function () {
    this.removeAttribute('open')
  }
  vi.mocked(chat.deleteAgentConversation).mockResolvedValue(undefined)
  localStorage.clear()
  sessionStorage.clear()
  vi.mocked(chat.listAgentConversations).mockResolvedValue([])
  vi.mocked(chat.createAgentConversation).mockResolvedValue(conversation)
  vi.mocked(chat.getAgentConversation).mockResolvedValue(conversation)
  vi.mocked(chat.streamAgentMessage).mockImplementation(async (_id, _body, receive) => {
    receive(event('tool_started', '', []))
    receive(event('answer_delta', 'Use Customer 360 '))
    receive(event('sources_updated'))
    receive(event('message_completed', 'Use Customer 360 [data_product:42].'))
  })
})

describe('Ask the Agent conversation', () => {
  it('uses the shared hero and integrated breadcrumb only for the standalone page', () => {
    const page = mount(AgentPage, { props: { currentUserId: 3 } })
    expect(page.get('.entity-hero #agent-page-title').text()).toBe('Ask the Agent')
    expect(page.get('.entity-hero .app-breadcrumb--overlay').text()).toContain('Ask the agent')
    expect(page.findAll('h1')).toHaveLength(1)
    // Standalone discovery gets themed artwork; the embedded assistant never adds a second hero.
    expect(page.get('.entity-hero').attributes('data-hero-variant')).toBe('graphical')
    expect(page.get('.entity-hero').attributes('data-hero-artwork')).toBe('calm')
    expect(page.get('.entity-hero').attributes('style')).toContain('hero-agent-calm.svg')
    expect(page.find('.marketplace-page-frame__content .agent-layout').exists()).toBe(true)
    page.unmount()
    const compact = mount(AgentPage, { props: { currentUserId: 3, compact: true } })
    expect(compact.find('.entity-hero').exists()).toBe(false)
    expect(compact.find('.app-breadcrumb').exists()).toBe(false)
    compact.unmount()
  })

  it('offers the maturity conversation in general history without reopening it automatically', async () => {
    // Page context travels with the question while the server conversation remains canonical.
    vi.mocked(chat.listAgentConversations).mockResolvedValue([conversation])
    vi.mocked(chat.getAgentInvestigation).mockResolvedValue({
      context: { evidence_refs: [], page_context: { domain_ids: [10], domain_scope: 'direct' } },
      revision: 1,
    })
    const maturity = mount(AgentPage, {
      props: {
        currentUserId: 3,
        compact: true,
        compactScope: 'maturity',
        pageContext: { origin: 'maturity', scope: { domain_ids: [10], domain_scope: 'direct' } },
      },
    })
    await flushPromises()
    await submit(maturity, 'Customer Product reuse')
    expect(vi.mocked(chat.streamAgentMessage).mock.lastCall?.[0]).toBe(conversation.id)
    expect(vi.mocked(chat.streamAgentMessage).mock.lastCall?.[1].page_context?.origin).toBe(
      'maturity',
    )
    maturity.unmount()
    vi.mocked(chat.getAgentConversation).mockClear()
    const general = mount(AgentPage, { props: { currentUserId: 3 } })
    await flushPromises()
    expect(chat.getAgentConversation).not.toHaveBeenCalled()
    expect(general.findAll('.agent-user-message')).toHaveLength(0)
    await general.get('.agent-history-row').trigger('click')
    await flushPromises()
    expect(vi.mocked(chat.getAgentConversation).mock.lastCall?.[0]).toBe(conversation.id)
    general.unmount()
  })

  it('opens a fresh conversation despite a saved selection and preserves previous chats', async () => {
    sessionStorage.setItem('marketplace:assistant-conversation:3', conversation.id)
    vi.mocked(chat.listAgentConversations).mockResolvedValue([conversation])
    vi.mocked(chat.createAgentConversation).mockResolvedValue({
      ...conversation,
      id: 'new-server-chat',
    })
    const wrapper = mount(AgentPage, { props: { currentUserId: 3 } })
    await flushPromises()
    expect(chat.getAgentConversation).not.toHaveBeenCalled()
    expect(wrapper.findAll('.agent-user-message')).toHaveLength(0)
    expect(wrapper.get('.agent-history-row').text()).toContain('Customer retention')
    await submit(wrapper)
    expect(vi.mocked(chat.streamAgentMessage).mock.lastCall?.[0]).toBe('new-server-chat')
    expect(wrapper.findAll('.agent-history-row')).toHaveLength(2)
    expect(chat.deleteAgentConversation).not.toHaveBeenCalled()
    expect(chat.deleteAllAgentConversations).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('offers a focused data-product discovery panel without loading saved history', async () => {
    // The overview assistant starts with product-specific guidance and shares the tested chat flow.
    const wrapper = mount(AgentPage, {
      props: { currentUserId: 3, compact: true },
      attachTo: document.body,
    })
    await flushPromises()
    expect(chat.listAgentConversations).not.toHaveBeenCalled()
    expect(wrapper.get('#agent-title').text()).toBe('AI Assistant')
    expect(wrapper.get('.agent-empty-state').text()).toContain('data product assistant')
    expect(wrapper.get('.agent-example-prompts').text()).toContain('risk reporting')
    await wrapper.get('button[aria-label="Close data product assistant"]').trigger('click')
    expect(wrapper.emitted('close')).toEqual([[]])
    wrapper.unmount()
  })

  it('uses a use-case inspiration scope and shows authorized cases and linked products', async () => {
    const useCase: ChatSource = {
      ...source,
      entity_type: 'use_case',
      entity_id: 43,
      name: 'Retention analysis',
      description: 'Identify churn patterns and prioritize outreach.',
      url: '#use-cases/43',
      domain: { id: 2, name: 'Customer' },
    }
    vi.mocked(chat.streamAgentMessage).mockImplementationOnce(async (_id, _body, receive) => {
      receive(
        event(
          'message_completed',
          'Retention analysis focuses on customer churn [use_case:43]. Customer 360 is linked to it [data_product:42].',
          [useCase, source],
        ),
      )
    })
    const wrapper = mount(AgentPage, {
      props: { currentUserId: 3, compact: true, compactScope: 'use-case' },
    })
    await flushPromises()
    expect(wrapper.get('.agent-empty-state').text()).toContain('use case inspiration assistant')
    expect(wrapper.get('.agent-empty-state').text()).toContain('recorded business value')
    expect(wrapper.get('.agent-example-prompts').text()).toContain('business value')
    expect(
      wrapper.get('textarea[aria-label="Ask about marketplace data"]').attributes('placeholder'),
    ).toContain('linked data products')

    await submit(wrapper, 'Find retention use cases and linked data')
    expect(chat.streamAgentMessage).toHaveBeenCalledWith(
      'server-chat',
      {
        message: 'Find retention use cases and linked data',
        request_id: expect.any(String),
        scope: 'use_case_inspiration',
      },
      expect.any(Function),
      expect.any(AbortSignal),
    )
    expect(wrapper.findAll('.agent-result-card')).toHaveLength(2)
    expect(wrapper.get('[aria-label="View use case: Retention analysis"]').attributes('href')).toBe(
      '#use-cases/43',
    )
    expect(wrapper.get('[aria-label="View data product: Customer 360"]').attributes('href')).toBe(
      '#products/42',
    )
    expect(wrapper.text()).toContain('Which Data Products are linked to Retention analysis?')
    wrapper.unmount()
  })

  it('submits to the server, renders generated content and preserves source cards and navigation', async () => {
    const wrapper = mount(AgentPage, { props: { currentUserId: 3 } })
    await submit(wrapper)
    expect(chat.createAgentConversation).toHaveBeenCalledOnce()
    expect(chat.streamAgentMessage).toHaveBeenCalledWith(
      'server-chat',
      { message: 'Find customer data', request_id: expect.any(String) },
      expect.any(Function),
      expect.any(AbortSignal),
    )
    expect(wrapper.get('.agent-summary').text()).toBe('Use Customer 360 [1].')
    expect(wrapper.findAll('.agent-result-card')).toHaveLength(1)
    expect(wrapper.get('[aria-label="Source: Customer 360"]').attributes('href')).toBe(
      '#products/42',
    )
    await wrapper.get('[aria-label="Select Customer 360 data product"]').trigger('click')
    expect(wrapper.get('.agent-context-panel h3').text()).toBe('Customer 360')
    await wrapper.get('.agent-result-action').trigger('click')
    expect(wrapper.emitted('navigate')).toEqual([['products/42']])
    expect(localStorage.length).toBe(0)
    wrapper.unmount()
  })

  it('groups compact source context below history and lets readers inspect and open sources', async () => {
    // Sources stay available beside the answer without requiring a separate right rail.
    const useCase: ChatSource = {
      ...source,
      entity_type: 'use_case',
      entity_id: 43,
      name: 'Retention analysis',
      url: '#use-cases/43',
    }
    vi.mocked(chat.streamAgentMessage).mockImplementationOnce(async (_id, _body, receive) => {
      receive(event('message_completed', 'Two relevant sources.', [source, useCase]))
    })
    const wrapper = mount(AgentPage, { props: { currentUserId: 3 } })
    await submit(wrapper)
    const sidebar = wrapper.get('.agent-history-panel')
    expect(sidebar.get('.agent-history-list').element.nextElementSibling?.id).toBe('agent-context')
    expect(sidebar.findAll('.agent-context-source')).toHaveLength(2)
    expect(sidebar.get('.agent-count-summary').text()).toBe('1 data product · 1 use case')
    expect(sidebar.get('.agent-preview').attributes('open')).toBeUndefined()
    await sidebar.get('[aria-label="Inspect Retention analysis"]').trigger('click')
    expect(
      sidebar.get('[aria-label="Inspect Retention analysis"]').attributes('aria-pressed'),
    ).toBe('true')
    expect(sidebar.get('.agent-preview h3').text()).toBe('Retention analysis')
    await sidebar.get('[aria-label="Explore use case: Retention analysis"]').trigger('click')
    expect(wrapper.emitted('navigate')).toEqual([['use-cases/43']])
    await wrapper.get('.agent-new-chat').trigger('click')
    expect(sidebar.findAll('.agent-context-source')).toHaveLength(0)
    expect(sidebar.get('.agent-count-summary').text()).toBe('No sources yet')
    wrapper.unmount()
  })

  it('shows tool activity and progressive text, then replaces final text without duplicates', async () => {
    let finish: (() => void) | undefined
    let receive: ((event: ChatEvent) => void) | undefined
    vi.mocked(chat.streamAgentMessage).mockImplementation((_id, _body, callback) => {
      receive = callback
      return new Promise<void>((resolve) => {
        finish = resolve
      })
    })
    const wrapper = mount(AgentPage, { props: { currentUserId: 3 } })
    await submit(wrapper)
    receive?.({ ...event('tool_started'), tool: 'search_marketplace' })
    await flushPromises()
    expect(wrapper.text()).toContain('Searching marketplace metadata...')
    receive?.(event('answer_delta', 'Generated answer'))
    await flushPromises()
    expect(wrapper.get('.agent-summary').text()).toBe('Generated answer')
    receive?.(event('message_completed', 'Generated answer [data_product:42]'))
    finish?.()
    await flushPromises()
    expect(wrapper.get('.agent-summary').text()).toBe('Generated answer [1]')
    wrapper.unmount()
  })

  it('shows execution milestones and collapses the timeline when answer delivery starts', async () => {
    let finish: (() => void) | undefined
    let receive: ((event: ChatEvent) => void) | undefined
    vi.mocked(chat.streamAgentMessage).mockImplementation((_id, _body, callback) => {
      receive = callback
      return new Promise<void>((resolve) => {
        finish = resolve
      })
    })
    const wrapper = mount(AgentPage, { props: { currentUserId: 3 } })
    await submit(wrapper)

    expect(wrapper.get('.agent-acknowledgement').text()).toContain('trusted metadata')
    expect(wrapper.get('.agent-execution-step-count').text()).toBe('Step 1 of 5')
    expect(
      wrapper.get<HTMLProgressElement>('.agent-execution-progress progress').element.value,
    ).toBe(0)
    expect(wrapper.find('.agent-skeletons').exists()).toBe(false)

    receive?.({ ...event('tool_started', '', []), tool: 'search_marketplace' })
    await flushPromises()
    expect(wrapper.get('.agent-execution-step--active strong').text()).toBe('Search marketplace')
    expect(wrapper.get('.agent-execution-step-count').text()).toBe('Step 2 of 5')
    expect(
      wrapper.get<HTMLProgressElement>('.agent-execution-progress progress').element.value,
    ).toBe(20)

    receive?.(event('tool_completed'))
    await flushPromises()
    expect(wrapper.get('.agent-execution-step--active strong').text()).toBe(
      'Evaluate and rank results',
    )
    expect(
      wrapper.get<HTMLProgressElement>('.agent-execution-progress progress').element.value,
    ).toBe(40)

    receive?.(event('answer_delta', 'A partial answer'))
    await flushPromises()
    expect(wrapper.get('.agent-execution-step-count').text()).toBe('Step 5 of 5')
    expect(
      wrapper.get<HTMLProgressElement>('.agent-execution-progress progress').element.value,
    ).toBe(80)
    expect(wrapper.get('.agent-execution-card').attributes('open')).toBeUndefined()

    receive?.(event('message_completed', 'A complete answer'))
    finish?.()
    await flushPromises()
    expect(wrapper.find('.agent-execution-card').exists()).toBe(false)
    expect(wrapper.get('.agent-summary').text()).toBe('A complete answer')
    wrapper.unmount()
  })

  it('marks a stopped response as cancelled and retains a semantic stop button', async () => {
    let signal: AbortSignal | undefined
    vi.mocked(chat.streamAgentMessage).mockImplementation((_id, _body, _callback, abort) => {
      signal = abort
      return new Promise<void>(() => undefined)
    })
    const wrapper = mount(AgentPage, { props: { currentUserId: 3 } })
    await submit(wrapper)
    const stopButton = wrapper.get('.agent-stop-response')
    expect(stopButton.element.tagName).toBe('BUTTON')
    await stopButton.trigger('click')

    expect(signal?.aborted).toBe(true)
    expect(wrapper.find('.agent-stop-response').exists()).toBe(false)
    expect(wrapper.get('.agent-execution-card').attributes('data-state')).toBe('cancelled')
    expect(wrapper.get('.agent-execution-card').text()).toContain('Response stopped')
    expect(wrapper.get('.agent-retry').text()).toBe('Try again')
    wrapper.unmount()
  })

  it('retains the server conversation for follow-ups and creates a different context for new chat', async () => {
    const wrapper = mount(AgentPage, { props: { currentUserId: 3 } })
    await submit(wrapper)
    await submit(wrapper, 'Only Life & Pensions')
    expect(chat.createAgentConversation).toHaveBeenCalledTimes(1)
    expect(vi.mocked(chat.streamAgentMessage).mock.calls[1][0]).toBe('server-chat')
    await wrapper.get('.agent-new-chat').trigger('click')
    expect(wrapper.findAll('.agent-user-message')).toHaveLength(0)
    await submit(wrapper, 'Define policyholder')
    expect(chat.createAgentConversation).toHaveBeenCalledTimes(2)
    wrapper.unmount()
  })

  it('restores server history and reauthorizes on conversation switching', async () => {
    vi.mocked(chat.listAgentConversations).mockResolvedValue([conversation])
    vi.mocked(chat.getAgentConversation).mockResolvedValue({
      ...conversation,
      turns: [
        {
          id: 'stored',
          prompt: 'Previous question',
          answer: 'Stored answer [data_product:42]',
          sources: [source],
          status: 'completed',
          degraded: true,
          created_at: conversation.created_at,
        },
      ],
    })
    const wrapper = mount(AgentPage, { props: { currentUserId: 3 } })
    await flushPromises()
    expect(chat.getAgentConversation).not.toHaveBeenCalled()
    expect(wrapper.findAll('.agent-user-message')).toHaveLength(0)
    await wrapper.get('.agent-history-row').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('Previous question')
    expect(wrapper.text()).toContain('Stored answer')
    expect(wrapper.get('.agent-partial-notice').text()).toContain(
      'Semantic search may be unavailable',
    )
    vi.mocked(chat.createAgentConversation).mockResolvedValueOnce({
      ...conversation,
      id: 'new-chat',
    })
    await wrapper.get('.agent-new-chat').trigger('click')
    await wrapper.get('.agent-history-row[aria-pressed="false"]').trigger('click')
    await flushPromises()
    expect(chat.getAgentConversation).toHaveBeenCalledTimes(2)
    wrapper.unmount()
  })

  it.each([false, true])(
    'opens a fresh standalone chat when a saved selection exists: %s',
    async (saved) => {
      // Neither a remembered selection nor the latest history item should restore content on arrival.
      if (saved) sessionStorage.setItem('marketplace:assistant-conversation:3', conversation.id)
      vi.mocked(chat.listAgentConversations).mockResolvedValue([conversation])
      const wrapper = mount(AgentPage, { props: { currentUserId: 3 } })
      await flushPromises()
      expect(wrapper.find('.agent-empty-state').exists()).toBe(true)
      expect(wrapper.findAll('.agent-history-row')).toHaveLength(1)
      expect(wrapper.find('.agent-history-row[aria-pressed="true"]').exists()).toBe(false)
      expect(chat.getAgentConversation).not.toHaveBeenCalled()
      expect(chat.createAgentConversation).not.toHaveBeenCalled()
      await submit(wrapper, 'A new question')
      expect(chat.createAgentConversation).toHaveBeenCalledTimes(1)
      wrapper.unmount()
    },
  )

  it('handles unavailable generation, retry, empty answers and safe text rendering', async () => {
    vi.mocked(chat.streamAgentMessage).mockRejectedValueOnce(new Error('Provider unavailable'))
    const wrapper = mount(AgentPage, { props: { currentUserId: 3 } })
    await submit(wrapper)
    expect(wrapper.get('[role="alert"]').text()).toContain('Provider unavailable')
    vi.mocked(chat.streamAgentMessage).mockImplementationOnce(async (_id, _body, receive) => {
      receive(event('message_completed', 'No suitable matches. <script>alert(1)</script>', []))
    })
    await wrapper.get('.agent-retry').trigger('click')
    await flushPromises()
    expect(wrapper.get('.agent-summary').text()).toContain('No suitable matches')
    expect(wrapper.find('script').exists()).toBe(false)
    expect(wrapper.findAll('.agent-result-card')).toHaveLength(0)
    wrapper.unmount()
  })

  it('confirms cleaning all history and supports retry after failure', async () => {
    // Older chats are included, and failed deletion preserves the history.
    vi.mocked(chat.listAgentConversations).mockResolvedValue([
      conversation,
      { ...conversation, id: 'older-chat', title: 'Older chat' },
    ])
    const wrapper = mount(AgentPage, { props: { currentUserId: 41 } })
    await flushPromises()
    await wrapper.get('.agent-clean-all').trigger('click')
    expect(wrapper.get('dialog h2').text()).toBe('Delete all chats?')
    await wrapper.get('.button-secondary').trigger('click')
    expect(chat.deleteAllAgentConversations).not.toHaveBeenCalled()
    vi.mocked(chat.deleteAllAgentConversations).mockRejectedValueOnce(new Error('Unavailable'))
    await wrapper.get('.agent-clean-all').trigger('click')
    await wrapper.get('.agent-delete-confirm').trigger('click')
    await flushPromises()
    expect(wrapper.findAll('.agent-history-row')).toHaveLength(2)
    expect(wrapper.get('dialog [role="alert"]').text()).toContain('could not be deleted')
    vi.mocked(chat.deleteAllAgentConversations).mockResolvedValueOnce(undefined)
    await wrapper.get('.agent-delete-confirm').trigger('click')
    await flushPromises()
    expect(wrapper.findAll('.agent-history-row')).toHaveLength(0)
  })

  it('confirms deletion in an HTML dialog and removes the active chat', async () => {
    const wrapper = mount(AgentPage, { props: { currentUserId: 3 } })
    await submit(wrapper)
    await wrapper.get('.agent-history-delete').trigger('click')
    await flushPromises()
    expect(wrapper.get('dialog').attributes()).toHaveProperty('open')
    expect(wrapper.get('dialog').text()).toContain('Find customer data')
    expect(chat.deleteAgentConversation).not.toHaveBeenCalled()
    await wrapper.get('dialog .button-secondary').trigger('click')
    expect(wrapper.findAll('.agent-history-row')).toHaveLength(1)
    await wrapper.get('.agent-history-delete').trigger('click')
    await flushPromises()
    await wrapper.get('.agent-delete-confirm').trigger('click')
    await flushPromises()
    expect(chat.deleteAgentConversation).toHaveBeenCalledWith('server-chat')
    expect(wrapper.findAll('.agent-history-row')).toHaveLength(0)
    expect(wrapper.findAll('.agent-user-message')).toHaveLength(0)
    wrapper.unmount()
  })

  it('keeps failed deletions retryable and blocks dismissal during deletion', async () => {
    vi.mocked(chat.deleteAgentConversation).mockRejectedValueOnce(new Error('Unavailable'))
    const wrapper = mount(AgentPage, { props: { currentUserId: 3 } })
    await submit(wrapper)
    await wrapper.get('.agent-history-delete').trigger('click')
    await flushPromises()
    await wrapper.get('.agent-delete-confirm').trigger('click')
    await flushPromises()
    expect(wrapper.get('dialog [role="alert"]').text()).toContain('could not be deleted')
    expect(wrapper.findAll('.agent-history-row')).toHaveLength(1)
    let complete: (() => void) | undefined
    vi.mocked(chat.deleteAgentConversation).mockImplementationOnce(
      () =>
        new Promise<void>((resolve) => {
          complete = resolve
        }),
    )
    await wrapper.get('.agent-delete-confirm').trigger('click')
    expect(wrapper.get('.agent-delete-confirm').attributes()).toHaveProperty('disabled')
    await wrapper.get('dialog').trigger('cancel')
    expect(wrapper.get('dialog').attributes()).toHaveProperty('open')
    complete?.()
    await flushPromises()
    expect(wrapper.findAll('.agent-history-row')).toHaveLength(0)
    wrapper.unmount()
  })

  it('restores a completed response when its terminal delivery was lost', async () => {
    vi.mocked(chat.streamAgentMessage).mockRejectedValueOnce(new Error('Interrupted stream'))
    const wrapper = mount(AgentPage, { props: { currentUserId: 3 } })
    await submit(wrapper)
    const requestId = vi.mocked(chat.streamAgentMessage).mock.calls[0][1].request_id
    vi.mocked(chat.getAgentConversation).mockResolvedValueOnce({
      ...conversation,
      turns: [
        {
          id: 'completed-on-server',
          request_id: requestId,
          prompt: 'Find customer data',
          answer: 'Persisted answer [data_product:42]',
          sources: [source],
          status: 'completed',
          degraded: false,
          created_at: conversation.created_at,
        },
      ],
    })
    await wrapper.get('.agent-retry').trigger('click')
    await flushPromises()
    expect(wrapper.get('.agent-summary').text()).toBe('Persisted answer [1]')
    expect(chat.streamAgentMessage).toHaveBeenCalledTimes(1)
    wrapper.unmount()
  })

  it('stops and ignores late events when a new chat interrupts a stream', async () => {
    let signal: AbortSignal | undefined
    let receive: ((event: ChatEvent) => void) | undefined
    vi.mocked(chat.streamAgentMessage).mockImplementation((_id, _body, callback, abort) => {
      signal = abort
      receive = callback
      return new Promise(() => undefined)
    })
    const wrapper = mount(AgentPage, { props: { currentUserId: 3 } })
    await submit(wrapper)
    await wrapper.get('.agent-new-chat').trigger('click')
    expect(signal?.aborted).toBe(true)
    receive?.(event('message_completed', 'Late answer'))
    await flushPromises()
    expect(wrapper.text()).not.toContain('Late answer')
    wrapper.unmount()
  })
})
