import { mount } from '@vue/test-utils'
import { ref } from 'vue'
import { afterEach, expect, it, vi } from 'vitest'
import { getAssetQualityAggregate } from '../services/dataQuality'
import { aggregateFixture } from '../components/data_quality/qualityFixtures'
import { flushAsyncViews } from '../testUtils'
import { useAssetQualityAggregate } from './useAssetQualityAggregate'

vi.mock('../services/dataQuality', () => ({ getAssetQualityAggregate: vi.fn() }))
afterEach(() => vi.clearAllMocks())

it('waits for an Asset and shares bounded contributor pages without stale responses', async () => {
  const id = ref<number | null>(null)
  let state!: ReturnType<typeof useAssetQualityAggregate>
  const wrapper = mount({
    setup() {
      state = useAssetQualityAggregate(() => id.value)
      return () => null
    },
  })
  expect(getAssetQualityAggregate).not.toHaveBeenCalled()
  let resolveFirst!: (value: ReturnType<typeof aggregateFixture>) => void
  vi.mocked(getAssetQualityAggregate).mockReturnValueOnce(
    new Promise((resolve) => {
      resolveFirst = resolve
    }),
  )
  id.value = 5
  await flushAsyncViews()
  vi.mocked(getAssetQualityAggregate).mockResolvedValue(aggregateFixture({ asset_id: 6 }))
  id.value = 6
  await flushAsyncViews()
  resolveFirst(aggregateFixture())
  await flushAsyncViews()
  expect(state.assessment.value?.asset_id).toBe(6)
  await state.load(10)
  expect(getAssetQualityAggregate).toHaveBeenLastCalledWith(6, 10)
  vi.mocked(getAssetQualityAggregate).mockRejectedValueOnce(new Error('Offline'))
  await state.load()
  expect(state.error.value).toContain('Effective quality could not be loaded')
  vi.mocked(getAssetQualityAggregate).mockResolvedValue(aggregateFixture({ asset_id: 6 }))
  await state.load()
  expect(state.error.value).toBe('')
  wrapper.unmount()
})
