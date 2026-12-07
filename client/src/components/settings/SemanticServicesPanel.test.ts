import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import SemanticServicesPanel from './SemanticServicesPanel.vue'
import { getSemanticServices, getSemanticSetup } from '../../services/semanticServices'
import type { SemanticServicesStatus } from '../../services/generated/semantic_services_status'

vi.mock('../../services/semanticServices', () => ({
  getSemanticServices: vi.fn(),
  getSemanticSetup: vi.fn(),
}))
const stopped: SemanticServicesStatus = {
  checked_at: '2026-10-21T12:00:00Z',
  embedding_backend: 'qwen3_local',
  embedding_loaded_in_api: false,
  indexing: {
    state: 'stopped',
    live: false,
    can_start: true,
    detail: 'The indexing worker is stopped.',
  },
  embedding: {
    state: 'not_configured',
    live: false,
    can_start: false,
    detail: 'No Qwen model revision is configured.',
  },
  statistics: {
    data_products: 15,
    use_cases: 24,
    business_terms: 200,
    data_issues: 6,
    pending_jobs: 3,
    processing_jobs: 0,
    failed_jobs: 1,
  },
  active_model: 'Qwen/Qwen3-Embedding-0.6B',
  model_revision: 'a'.repeat(40),
  active_workers: 0,
  last_heartbeat_at: null,
  vector_store_ready: true,
}
let wrapper: ReturnType<typeof mount> | undefined
beforeEach(() => {
  vi.mocked(getSemanticServices).mockResolvedValue(stopped)
  vi.mocked(getSemanticSetup).mockResolvedValue({
    state: 'PREPARED',
    available_models: [],
    active_model_id: 1,
    active_model_name: stopped.active_model,
    requires_model_switch: false,
    vector_store_ready: true,
    worker_ready: false,
    detail: 'Model prepared.',
  })
})
afterEach(() => {
  wrapper?.unmount()
  vi.resetAllMocks()
  vi.useRealTimers()
})

describe('semantic service settings', () => {
  it('shows distinct item counts and red stopped services with start controls', async () => {
    // Catalogue metrics come from the semantic index contract rather than listing all source entities.
    wrapper = mount(SemanticServicesPanel)
    await flushPromises()
    expect(wrapper.findAll('.semantic-status--off')).toHaveLength(2)
    expect(wrapper.findAll('.semantic-counts strong').map((item) => item.text())).toEqual([
      '15',
      '24',
      '200',
      '6',
    ])
    expect(wrapper.text()).toContain('245 indexed items')
    expect(wrapper.text()).toContain('Data Issues')
    expect(wrapper.text()).toContain('protected records used to find similar')
    expect(wrapper.findAll('button').map((item) => item.text())).toContain('Start indexing')
    expect(wrapper.findAll('button').map((item) => item.text())).not.toContain('Start embedding')
  })
  it('shows a configured, downloaded Qwen model green without loading it in the API', async () => {
    // Model availability is independent of an allocated API instance or a standalone embedding server.
    vi.mocked(getSemanticServices).mockResolvedValue({
      ...stopped,
      embedding: {
        state: 'configured',
        live: true,
        can_start: true,
        detail: 'Configured model files are available locally.',
      },
    })
    wrapper = mount(SemanticServicesPanel)
    await flushPromises()
    expect(wrapper.findAll('.semantic-status--live')).toHaveLength(1)
    expect(wrapper.text()).toContain('Configured')
    expect(wrapper.text()).toContain('Not loaded in this API process')
    expect(wrapper.text()).toContain('each load their own model instance')
    expect(wrapper.findAll('button').map((item) => item.text())).not.toContain('Start embedding')
  })
  it('names Azure OpenAI and describes it as cloud-hosted when it is the embedding backend', async () => {
    vi.mocked(getSemanticServices).mockResolvedValue({
      ...stopped,
      embedding_backend: 'azure_openai',
      active_model: 'text-embedding-3-small',
      embedding: { state: 'configured', live: true, can_start: false, detail: 'Cloud.' },
    })
    wrapper = mount(SemanticServicesPanel)
    await flushPromises()
    expect(wrapper.text()).toContain('Azure OpenAI embedding model')
    expect(wrapper.text()).toContain('Runs in the cloud on Azure OpenAI')
    expect(wrapper.text()).toContain('Hosted by Azure OpenAI')
    expect(wrapper.text()).not.toContain('Qwen')
    expect(wrapper.text()).not.toContain('Not loaded in this API process')
  })
  it('opens the compact workflow rather than starting an unprepared worker', async () => {
    // Preparation and readiness are handled inside the workflow, never inferred from a click.
    wrapper = mount(SemanticServicesPanel)
    await flushPromises()
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Start indexing')!
      .trigger('click')
    await flushPromises()
    expect(document.querySelectorAll('dialog')).toHaveLength(1)
    expect(document.body.textContent).toContain('Enable semantic indexing')
  })
  it('marks stale successes as unverified after a failed status probe and recovers', async () => {
    // Provider failures must not leave old green statuses presented as current evidence.
    vi.mocked(getSemanticServices)
      .mockResolvedValueOnce({
        ...stopped,
        indexing: { state: 'running', live: true, can_start: false, detail: 'Worker live.' },
        active_workers: 1,
      })
      .mockRejectedValueOnce(new Error('Status unavailable'))
      .mockResolvedValue(stopped)
    wrapper = mount(SemanticServicesPanel)
    await flushPromises()
    expect(wrapper.findAll('.semantic-status--live')).toHaveLength(1)
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Refresh status')!
      .trigger('click')
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('unverified')
    expect(wrapper.findAll('.semantic-status--live')).toHaveLength(0)
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Retry status check')!
      .trigger('click')
    await flushPromises()
    expect(wrapper.find('[role="alert"]').exists()).toBe(false)
  })
  it('does not overlap status probes and stops polling when closed', async () => {
    // An unresponsive provider must not accumulate background requests from the settings panel.
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
    let resolve!: (value: SemanticServicesStatus) => void
    vi.mocked(getSemanticServices).mockReturnValueOnce(
      new Promise((done) => {
        resolve = done
      }),
    )
    wrapper = mount(SemanticServicesPanel)
    await vi.advanceTimersByTimeAsync(10000)
    expect(getSemanticServices).toHaveBeenCalledTimes(1)
    resolve(stopped)
    await flushPromises()
    await vi.advanceTimersByTimeAsync(5000)
    await flushPromises()
    expect(getSemanticServices).toHaveBeenCalledTimes(2)
    wrapper.unmount()
    wrapper = undefined
    await vi.advanceTimersByTimeAsync(10000)
    expect(getSemanticServices).toHaveBeenCalledTimes(2)
  })
})
