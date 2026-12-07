import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import EnableSemanticIndexingDialog from './EnableSemanticIndexingDialog.vue'
import {
  enableSemanticIndexing,
  getSemanticSetup,
  prepareSemanticModel,
} from '../../services/semanticServices'
import type { SemanticSetupStatus } from '../../services/generated/semantic_setup_status'

vi.mock('../../services/semanticServices', () => ({
  getSemanticSetup: vi.fn(),
  prepareSemanticModel: vi.fn(),
  enableSemanticIndexing: vi.fn(),
}))
const available: SemanticSetupStatus = {
  state: 'MODEL_AVAILABLE',
  available_models: [
    {
      configuration_id: 'configured-deployment',
      provider: 'azure_openai',
      deployment_name: 'text-embedding-3-small',
      model_revision: 'azure-v1',
      embedding_dimensions: 1536,
    },
  ],
  active_model_id: null,
  active_model_name: null,
  requires_model_switch: false,
  vector_store_ready: false,
  worker_ready: false,
  detail: 'Select the configured model.',
}
const prepared: SemanticSetupStatus = {
  ...available,
  state: 'PREPARED',
  active_model_id: 12,
  active_model_name: 'text-embedding-3-small',
  vector_store_ready: true,
  detail: 'Model prepared.',
}
const ready: SemanticSetupStatus = {
  ...prepared,
  state: 'READY',
  worker_ready: true,
  detail: 'Indexing service ready.',
}
let wrapper: ReturnType<typeof mount>
const button = (label: string) =>
  [...document.querySelectorAll<HTMLButtonElement>('dialog button')].find(
    (element) => element.textContent?.trim() === label,
  )!
beforeEach(() => {
  vi.mocked(getSemanticSetup).mockResolvedValue(available)
  vi.mocked(prepareSemanticModel).mockResolvedValue(prepared)
  vi.mocked(enableSemanticIndexing).mockResolvedValue(ready)
})
afterEach(() => {
  wrapper?.unmount()
  vi.resetAllMocks()
})

describe('compact semantic indexing setup', () => {
  it('preselects safe metadata, prepares, starts and reconstructs readiness on reopen', async () => {
    wrapper = mount(EnableSemanticIndexingDialog)
    await flushPromises()
    expect(document.querySelector<HTMLInputElement>('input[type=radio]')?.checked).toBe(true)
    expect(button('Start indexing').disabled).toBe(true)
    button('Prepare').click()
    await flushPromises()
    expect(prepareSemanticModel).toHaveBeenCalledWith({
      configuration_id: 'configured-deployment',
      confirm_model_switch: false,
    })
    expect(button('Start indexing').disabled).toBe(false)
    button('Start indexing').click()
    await flushPromises()
    expect(document.body.textContent).toContain('Indexing service ready')
    button('Done').click()
    expect(wrapper.emitted('close')).toHaveLength(1)
    wrapper.unmount()
    vi.mocked(getSemanticSetup).mockResolvedValue(ready)
    wrapper = mount(EnableSemanticIndexingDialog)
    await flushPromises()
    expect(button('Done')).toBeDefined()
    expect(enableSemanticIndexing).toHaveBeenCalledTimes(1)
  })
  it('blocks duplicate preparation and dismissal until the response is observed', async () => {
    let resolve!: (value: SemanticSetupStatus) => void
    vi.mocked(prepareSemanticModel).mockImplementation(
      () => new Promise((done) => (resolve = done)),
    )
    wrapper = mount(EnableSemanticIndexingDialog)
    await flushPromises()
    button('Prepare').click()
    await flushPromises()
    expect(button('Preparing…').disabled).toBe(true)
    expect(button('Cancel').disabled).toBe(true)
    document.querySelector('dialog')!.dispatchEvent(new Event('cancel'))
    expect(wrapper.emitted('close')).toBeUndefined()
    resolve(prepared)
    await flushPromises()
    expect(prepareSemanticModel).toHaveBeenCalledTimes(1)
  })
  it('keeps actionable errors open and allows a safe retry', async () => {
    vi.mocked(prepareSemanticModel).mockRejectedValueOnce(new Error('Qdrant is unavailable.'))
    wrapper = mount(EnableSemanticIndexingDialog)
    await flushPromises()
    button('Prepare').click()
    await flushPromises()
    expect(document.querySelector('[role=alert]')?.textContent).toContain('Qdrant is unavailable.')
    expect(wrapper.emitted('close')).toBeUndefined()
    expect(button('Start indexing').disabled).toBe(true)
    button('Prepare').click()
    await flushPromises()
    expect(button('Start indexing').disabled).toBe(false)
  })
  it('requires explicit model-switch confirmation', async () => {
    vi.mocked(getSemanticSetup).mockResolvedValue({
      ...available,
      requires_model_switch: true,
      active_model_id: 4,
      active_model_name: 'former-model',
    })
    wrapper = mount(EnableSemanticIndexingDialog)
    await flushPromises()
    expect(button('Prepare').disabled).toBe(true)
    const confirmation = document.querySelector<HTMLInputElement>('input[type=checkbox]')!
    confirmation.click()
    await flushPromises()
    button('Prepare').click()
    await flushPromises()
    expect(prepareSemanticModel).toHaveBeenCalledWith({
      configuration_id: 'configured-deployment',
      confirm_model_switch: true,
    })
  })
  it('does not offer preparation without an environment-configured model', async () => {
    vi.mocked(getSemanticSetup).mockResolvedValue({
      ...available,
      state: 'NOT_CONFIGURED',
      available_models: [],
      detail: 'Configure the deployment on the server.',
    })
    wrapper = mount(EnableSemanticIndexingDialog)
    await flushPromises()
    expect(document.body.textContent).toContain('Configure the deployment on the server.')
    expect(button('Prepare').disabled).toBe(true)
  })
})
