import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { listLinkedTermAssets } from '../../services/linkedTermAssets'
import LinkedTermAssetsCard from './LinkedTermAssetsCard.vue'

vi.mock('../../services/linkedTermAssets', () => ({ listLinkedTermAssets: vi.fn() }))

const load = vi.mocked(listLinkedTermAssets)
const asset = {
  id: 501,
  name: 'benefit_registry',
  qualified_name: 'catalogue.pensions.benefit_registry',
  asset_type: 'Table',
  asset_type_code: 'table',
}

beforeEach(() => load.mockReset())

describe('LinkedTermAssetsCard', () => {
  it('lets readers retry a failed lookup and shows an explicit empty state', async () => {
    load
      .mockRejectedValueOnce(new Error('Unavailable'))
      .mockResolvedValueOnce({ items: [], total: 0 })
    const wrapper = mount(LinkedTermAssetsCard, { props: { termId: 261 } })
    expect(wrapper.text()).toContain('Loading linked data assets')
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('could not be loaded')
    await wrapper.get('button').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('No data assets linked yet.')
  })

  it('pages linked catalogue records and represents unavailable qualified paths', async () => {
    load.mockResolvedValueOnce({ items: [asset], total: 11 }).mockResolvedValueOnce({
      items: [{ ...asset, id: 502, qualified_name: null }],
      total: 11,
    })
    const wrapper = mount(LinkedTermAssetsCard, { props: { termId: 261 } })
    await flushPromises()
    expect(wrapper.get('a').attributes('href')).toBe('#assets/501')
    // Use the catalogue Asset badge so linked Terms follow the same theme treatment.
    expect(wrapper.get('.asset-type-icon').attributes('data-entity-type')).toBe('data_asset')
    expect(wrapper.get('.asset-type-icon').attributes('data-asset-kind')).toBe('table')
    expect(wrapper.get('tbody').text()).toContain(asset.qualified_name)
    await wrapper.get('nav button:last-child').trigger('click')
    await flushPromises()
    expect(load).toHaveBeenLastCalledWith(261, 10, 10, expect.any(AbortSignal))
    expect(wrapper.get('a').attributes('href')).toBe('#assets/502')
    expect(wrapper.get('tbody').text()).toContain('Not available')
    expect(wrapper.get('nav [role="status"]').text()).toBe('11–11 of 11')
  })
})
