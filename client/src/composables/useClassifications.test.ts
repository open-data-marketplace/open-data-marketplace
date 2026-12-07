import { defineComponent, h, ref } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { useClassifications } from './useClassifications'
import {
  getEffectiveClassifications,
  type EffectiveClassification,
} from '../services/classifications'
vi.mock('../services/classifications', async (original) => ({
  ...(await original<typeof import('../services/classifications')>()),
  getEffectiveClassifications: vi.fn(),
}))
afterEach(() => vi.clearAllMocks())
function result(id: number): EffectiveClassification {
  // Only the backend's calculated empty state is represented as Unclassified.
  return {
    target_type: 'DATA_ASSET',
    target_id: id,
    direct_classification: null,
    direct_assignment_id: null,
    effective_classification: { code: 'UNCLASSIFIED', rank: null },
    is_inherited: false,
    inherited_from: [],
  }
}
describe('visible classification batches', () => {
  it('ignores stale responses after navigation and makes failures retryable', async () => {
    // Even a transport ignoring cancellation must not paint another entity's metadata.
    let oldResponse: (rows: EffectiveClassification[]) => void = () => {}
    vi.mocked(getEffectiveClassifications)
      .mockImplementationOnce(
        () =>
          new Promise((resolve) => {
            oldResponse = resolve
          }),
      )
      .mockResolvedValueOnce([result(2)])
    const id = ref(1)
    let state!: ReturnType<typeof useClassifications>
    const wrapper = mount(
      defineComponent({
        setup() {
          state = useClassifications(() => [{ target_type: 'DATA_ASSET', target_id: id.value }])
          return () => h('div')
        },
      }),
    )
    expect(state.loading.value).toBe(true)
    id.value = 2
    await flushPromises()
    oldResponse([result(1)])
    await flushPromises()
    expect(state.items.value.has('DATA_ASSET:2')).toBe(true)
    expect(state.items.value.has('DATA_ASSET:1')).toBe(false)
    vi.mocked(getEffectiveClassifications).mockRejectedValueOnce(new Error('Network unavailable'))
    await state.reload()
    expect(state.items.value.size).toBe(0)
    expect(state.error.value).toBe('Network unavailable')
    vi.mocked(getEffectiveClassifications).mockResolvedValueOnce([result(2)])
    await state.reload()
    expect(state.error.value).toBe('')
    expect(state.items.value.get('DATA_ASSET:2')?.effective_classification.code).toBe(
      'UNCLASSIFIED',
    )
    wrapper.unmount()
  })
  it('does not request classifications when a page has no visible entities', () => {
    // Empty listing pages require no follow-up endpoint call.
    const wrapper = mount(
      defineComponent({
        setup() {
          useClassifications(() => [])
          return () => h('div')
        },
      }),
    )
    expect(getEffectiveClassifications).not.toHaveBeenCalled()
    wrapper.unmount()
  })
})
