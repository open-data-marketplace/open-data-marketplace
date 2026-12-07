import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import SourceAssetMoves from './SourceAssetMoves.vue'
import MarketplaceConfirmationDialog from '../shared/MarketplaceConfirmationDialog.vue'
import {
  listMoveAssets,
  moveAssets,
  previewAssetMove,
  validateAssetMove,
  searchMoveSources,
} from '../../services/assetMoves'
import type { AssetMoveItem } from '../../services/generated/asset_move_item'
import { chooseSelectOption } from '../../testUtils'

vi.mock('../../services/assetMoves', () => ({
  MOVE_ASSET_PAGE_SIZE: 25,
  listMoveAssets: vi.fn(),
  moveAssets: vi.fn(),
  previewAssetMove: vi.fn(),
  validateAssetMove: vi.fn(),
  searchMoveSources: vi.fn(),
}))
const rows: AssetMoveItem[] = [
  {
    id: 1,
    name: 'finance_core',
    source_system_id: 1,
    source_system_name: 'Finance Warehouse',
    catalog: 'finance_core',
    kind: 'catalog',
    child_count: 240,
  },
  {
    id: 2,
    name: 'bronze_crm',
    source_system_id: 2,
    source_system_name: 'Customer Analytics',
    catalog: 'customer_data',
    kind: 'schema',
    child_count: 107,
  },
]
beforeEach(() => {
  // Services return authoritative review totals independently of the visible table counts.
  vi.mocked(listMoveAssets).mockResolvedValue({ items: rows, total: 27 })
  vi.mocked(searchMoveSources).mockResolvedValue([
    { id: 1, name: 'Finance Warehouse' },
    { id: 3, name: 'Enterprise Data Platform' },
  ])
  vi.mocked(previewAssetMove).mockImplementation(async (ids) => ({
    items: rows.filter((row) => ids.includes(row.id)),
    asset_count: 20,
    child_count: 20 - ids.length,
    token: 'a'.repeat(64),
  }))
  vi.mocked(validateAssetMove).mockResolvedValue({
    valid: true,
    conflicts: [],
    validation_token: 'b'.repeat(64),
  })
  vi.mocked(moveAssets).mockResolvedValue({ moved_count: 20 })
})
afterEach(() => {
  // Remove teleported dialogs and reset request histories between independent user journeys.
  vi.clearAllMocks()
  document.body.innerHTML = ''
})
describe('Source Asset moves', () => {
  it('reviews multi-selection, disables incomplete confirmation and sends one reviewed move', async () => {
    // The exact server receipt, rather than a sum of table rows, owns the confirmed write.
    const wrapper = mount(SourceAssetMoves, {
      attachTo: document.body,
      global: { stubs: { teleport: true } },
    })
    await flushPromises()
    await wrapper.get('input[aria-label="Select all items on this page"]').setValue(true)
    await flushPromises()
    expect(wrapper.get('.marketplace-table').classes()).toContain('marketplace-table--compact')
    expect(wrapper.text()).toContain('2 items selected · 18 child assets included')
    await wrapper.get('.asset-moves__move').trigger('click')
    const dialog = wrapper.getComponent(MarketplaceConfirmationDialog)
    expect(dialog.props('confirmDisabled')).toBe(true)
    await chooseSelectOption(wrapper, 'move-destination', 'Enterprise Data Platform')
    expect(dialog.props('confirmDisabled')).toBe(true)
    await wrapper.get('.asset-moves__validate').trigger('click')
    await flushPromises()
    expect(dialog.props('confirmDisabled')).toBe(false)
    dialog.vm.$emit('decide', true)
    dialog.vm.$emit('decide', true)
    await flushPromises()
    expect(moveAssets).toHaveBeenCalledExactlyOnceWith({
      asset_ids: [1, 2],
      destination_source_system_id: 3,
      token: 'a'.repeat(64),
      validation_token: 'b'.repeat(64),
    })
    expect(wrapper.text()).toContain('20 assets moved successfully.')
    expect(wrapper.find('.asset-moves__selection').exists()).toBe(false)
    wrapper.unmount()
  })
  it.each([2, 3])(
    'shows every checked item when %s selections overlap one catalog',
    async (count) => {
      // The displayed selection stays distinct from the server's deduplicated write scope.
      const hierarchy: AssetMoveItem[] = [
        {
          ...rows[0],
          name: 'customer_analytics',
          source_system_name: 'Customer Analytics',
          child_count: 352,
        },
        { ...rows[1], source_system_id: 1 },
        { ...rows[1], id: 3, name: 'gold_marketing', source_system_id: 1, child_count: 112 },
      ]
      vi.mocked(listMoveAssets).mockResolvedValue({ items: hierarchy, total: hierarchy.length })
      vi.mocked(previewAssetMove).mockResolvedValue({
        items: [hierarchy[0]],
        asset_count: 353,
        child_count: 352,
        token: 'a'.repeat(64),
      })
      const wrapper = mount(SourceAssetMoves, {
        attachTo: document.body,
        global: { stubs: { teleport: true } },
      })
      await flushPromises()
      for (const item of hierarchy.slice(0, count)) {
        await wrapper
          .get(`input[aria-label="Select ${item.name} from ${item.source_system_name}"]`)
          .setValue(true)
      }
      await flushPromises()
      expect(wrapper.findAll('tbody input:checked')).toHaveLength(count)
      expect(wrapper.get('.asset-moves__selection').text()).toContain(
        `${count} items selected · ${353 - count} child assets included`,
      )
      await wrapper.get('.asset-moves__move').trigger('click')
      const dialog = wrapper.getComponent(MarketplaceConfirmationDialog)
      expect(dialog.props('message')).toBe(
        `Move ${count} selected items and all ${353 - count} child assets to another source system.`,
      )
      expect(wrapper.findAll('.asset-moves__summary li strong').map((item) => item.text())).toEqual(
        hierarchy.slice(0, count).map((item) => item.name),
      )
      await chooseSelectOption(wrapper, 'move-destination', 'Enterprise Data Platform')
      await wrapper.get('.asset-moves__validate').trigger('click')
      await flushPromises()
      dialog.vm.$emit('decide', true)
      await flushPromises()
      // Confirmation still submits the canonical catalog exactly once, preserving the reviewed token.
      expect(moveAssets).toHaveBeenCalledExactlyOnceWith({
        asset_ids: [1],
        destination_source_system_id: 3,
        token: 'a'.repeat(64),
        validation_token: 'b'.repeat(64),
      })
      wrapper.unmount()
    },
  )

  it('keeps selection across paging and cancellation without moving anything', async () => {
    // Changing the search view never silently discards selected parent identities.
    const wrapper = mount(SourceAssetMoves, {
      attachTo: document.body,
      global: { stubs: { teleport: true } },
    })
    await flushPromises()
    await wrapper
      .get('input[aria-label="Select finance_core from Finance Warehouse"]')
      .setValue(true)
    await flushPromises()
    await wrapper.get('[aria-label="Page 2"]').trigger('click')
    await flushPromises()
    expect(listMoveAssets).toHaveBeenLastCalledWith('', null, '', 25, expect.any(AbortSignal))
    expect(wrapper.text()).toContain('1 item selected')
    await wrapper.get('.asset-moves__move').trigger('click')
    await wrapper.get('[aria-label="Close move dialog"]').trigger('click')
    await flushPromises()
    expect(moveAssets).not.toHaveBeenCalled()
    expect(wrapper.find('.asset-moves__selection').exists()).toBe(true)
    wrapper.unmount()
  })
  it('preserves failed selection and requires a fresh review for retry', async () => {
    // A stale hierarchy cannot be replayed with an old receipt after a rejected write.
    vi.mocked(moveAssets).mockRejectedValueOnce(new Error('The selected Assets changed'))
    const wrapper = mount(SourceAssetMoves, {
      attachTo: document.body,
      global: { stubs: { teleport: true } },
    })
    await flushPromises()
    await wrapper.get('input[aria-label="Select all items on this page"]').setValue(true)
    await flushPromises()
    await wrapper.get('.asset-moves__move').trigger('click')
    await chooseSelectOption(wrapper, 'move-destination', 'Enterprise Data Platform')
    await wrapper.get('.asset-moves__validate').trigger('click')
    await flushPromises()
    wrapper.getComponent(MarketplaceConfirmationDialog).vm.$emit('decide', true)
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('The selected Assets changed')
    expect(wrapper.get('.asset-moves__move').attributes('disabled')).toBeDefined()
    await wrapper.get('[role="alert"] button').trigger('click')
    await flushPromises()
    expect(wrapper.get('.asset-moves__move').attributes('disabled')).toBeUndefined()
    wrapper.unmount()
  })
  it('shows loading, empty and retryable overview errors', async () => {
    // Failure is distinct from an empty catalogue and can be retried in place.
    vi.mocked(listMoveAssets).mockRejectedValueOnce(new Error('Inventory unavailable'))
    const wrapper = mount(SourceAssetMoves, {
      attachTo: document.body,
      global: { stubs: { teleport: true } },
    })
    expect(wrapper.text()).toContain('Loading assets')
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('Inventory unavailable')
    vi.mocked(listMoveAssets).mockResolvedValueOnce({ items: [], total: 0 })
    await wrapper.get('[role="alert"] button').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('No assets found')
    wrapper.unmount()
  })
  it('displays conflicting catalog names and keeps confirmation disabled', async () => {
    // A failed destination check must remain inside the dialog and never trigger a move.
    vi.mocked(validateAssetMove).mockResolvedValue({
      valid: false,
      validation_token: null,
      conflicts: [
        {
          kind: 'catalog',
          name: 'finance_core',
          message: 'Catalog "finance_core" already exists in "Enterprise Data Platform".',
        },
      ],
    })
    const wrapper = mount(SourceAssetMoves, {
      attachTo: document.body,
      global: { stubs: { teleport: true } },
    })
    await flushPromises()
    await wrapper.get('input[aria-label="Select all items on this page"]').setValue(true)
    await flushPromises()
    await wrapper.get('.asset-moves__move').trigger('click')
    await chooseSelectOption(wrapper, 'move-destination', 'Enterprise Data Platform')
    expect(wrapper.getComponent(MarketplaceConfirmationDialog).props('confirmDisabled')).toBe(true)
    await wrapper.get('.asset-moves__validate').trigger('click')
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('Catalog "finance_core" already exists')
    expect(wrapper.getComponent(MarketplaceConfirmationDialog).props('confirmDisabled')).toBe(true)
    expect(moveAssets).not.toHaveBeenCalled()
    wrapper.unmount()
  })
  it('requires validation again when the destination changes', async () => {
    // A green result for one Source never authorizes another Source's name namespace.
    vi.mocked(searchMoveSources).mockResolvedValue([
      { id: 3, name: 'Enterprise Data Platform' },
      { id: 4, name: 'Another destination' },
    ])
    const wrapper = mount(SourceAssetMoves, {
      attachTo: document.body,
      global: { stubs: { teleport: true } },
    })
    await flushPromises()
    await wrapper.get('input[aria-label="Select all items on this page"]').setValue(true)
    await flushPromises()
    await wrapper.get('.asset-moves__move').trigger('click')
    await chooseSelectOption(wrapper, 'move-destination', 'Enterprise Data Platform')
    await wrapper.get('.asset-moves__validate').trigger('click')
    await flushPromises()
    expect(wrapper.getComponent(MarketplaceConfirmationDialog).props('confirmDisabled')).toBe(false)
    await chooseSelectOption(wrapper, 'move-destination', 'Another destination')
    expect(wrapper.getComponent(MarketplaceConfirmationDialog).props('confirmDisabled')).toBe(true)
    expect(wrapper.find('.asset-moves__validation-success').exists()).toBe(false)
    wrapper.unmount()
  })
})
