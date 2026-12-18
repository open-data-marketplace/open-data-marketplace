import { mount, flushPromises } from '@vue/test-utils'
import { it, expect, vi } from 'vitest'
import { getAssetHistory } from '../../services/assetHistory'
import AssetHistory from './AssetHistory.vue'
vi.mock('../../services/assetHistory', () => ({ getAssetHistory: vi.fn() }))

it('compares the newest scan, links its operation and filters earlier revisions', async () => {
  // The scanner run and its operation have separate identifiers.
  const read = vi.mocked(getAssetHistory)
  read
    .mockResolvedValueOnce({
      fields: ['Data type'],
      more: true,
      items: [
        {
          revision: 22,
          source: 'scan',
          actor: 'Database scan',
          run_id: 5,
          operation_id: 12,
          recorded_at: '2026-01-01T10:00:00Z',
          changes: [{ field: 'Data type', previous: 'INT', current: 'BIGINT' }],
        },
      ],
    })
    .mockResolvedValue({ fields: ['Data type'], items: [], more: false })
  const wrapper = mount(AssetHistory, { props: { assetId: 4, systemId: 9 } })
  await flushPromises()
  // A revision is audited in UTC even for reviewers west of midnight.
  expect(wrapper.get('time').attributes('datetime')).toBe('2026-01-01T10:00:00Z')
  expect(wrapper.get('time').text()).toContain('10:00 UTC')
  expect(wrapper.get('table').text()).toContain('BIGINT')
  expect(wrapper.get('a').attributes('href')).toContain('/9/history?operation=12')
  await wrapper.get('article button').trigger('click')
  expect(wrapper.find('table').exists()).toBe(false)
  await wrapper.get('section > button').trigger('click')
  await flushPromises()
  expect(read.mock.calls[1][1].get('before')).toBe('22')
  await wrapper.get('select').setValue('Data type')
  await flushPromises()
  expect(read.mock.calls[2][1].get('field')).toBe('Data type')
  expect(wrapper.text()).toContain('No changes match')
})
