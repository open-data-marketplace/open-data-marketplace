import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import AssetTagsEditor from './AssetTagsEditor.vue'
import { ApiError } from '../../services/auth'
import {
  getEntityTags,
  getTagPermissions,
  listTags,
  saveEntityTags,
  type Tag,
} from '../../services/tags'
vi.mock('../../services/tags', () => ({
  getEntityTags: vi.fn(),
  getTagPermissions: vi.fn(),
  listTags: vi.fn(),
  saveEntityTags: vi.fn(),
}))
const tag = (id: number, name: string, is_active = true): Tag => ({
  id,
  name,
  slug: name.trim().toLowerCase(),
  is_active,
  created_at: '2026-11-09',
  updated_at: '2026-11-09',
})
const workforce = tag(1, 'Workforce')
const hr = tag(2, 'HR')
const inactive = tag(3, 'Retired', false)
const wrappers: ReturnType<typeof mount>[] = []
async function setup(assigned = [workforce, inactive], canAssign = true) {
  vi.mocked(getEntityTags).mockResolvedValue(assigned)
  vi.mocked(getTagPermissions).mockResolvedValue({ can_assign: canAssign, contexts: [] })
  vi.mocked(listTags).mockResolvedValue({ items: [workforce, hr], total: 2 })
  const wrapper = mount(AssetTagsEditor, {
    props: { assetId: 5, disabled: false },
    global: {
      stubs: {
        AppSelect: {
          name: 'AppSelect',
          props: ['remoteSearch', 'disabled'],
          emits: ['update:modelValue'],
          template:
            '<button :disabled="disabled" @click="$emit(\'update:modelValue\', 2)">Choose HR</button>',
        },
      },
    },
  })
  wrappers.push(wrapper)
  await flushPromises()
  return wrapper
}
afterEach(() => {
  wrappers.splice(0).forEach((wrapper) => wrapper.unmount())
  vi.resetAllMocks()
})
describe('AssetTagsEditor', () => {
  it('keeps inactive assignments, excludes selected search results, prevents duplicates and saves canonical IDs', async () => {
    const wrapper = await setup()
    expect(wrapper.text()).toContain('Retired')
    expect(wrapper.text()).toContain('(inactive)')
    const select = wrapper.findComponent({ name: 'AppSelect' })
    const search = select.props('remoteSearch') as (query: string) => Promise<{ value: number }[]>
    expect(await search(' hr ')).toEqual([{ value: 2, label: 'HR', description: undefined }])
    expect(listTags).toHaveBeenCalledWith({ search: 'hr', isActive: true, limit: 25 }, undefined)
    await wrapper.get('button').trigger('click')
    await wrapper.get('button').trigger('click')
    expect(wrapper.findAll('.tag-pill')).toHaveLength(3)
    await wrapper.get('[aria-label="Remove Workforce"]').trigger('click')
    vi.mocked(saveEntityTags).mockResolvedValue({ items: [inactive, hr], total: 2 })
    expect(await wrapper.vm.save()).toBe(true)
    expect(saveEntityTags).toHaveBeenCalledWith('data_asset', 5, [3, 2], [1, 3])
    const changes = wrapper.emitted('dirty-change') ?? []
    expect(changes[changes.length - 1]).toEqual([false])
  })
  it('prevents case-insensitive duplicates and permits removing and re-adding an active tag', async () => {
    const wrapper = await setup([workforce])
    const search = wrapper.findComponent({ name: 'AppSelect' }).props('remoteSearch') as (
      query: string,
    ) => Promise<unknown>
    vi.mocked(listTags).mockResolvedValue({ items: [tag(2, ' workforce ')], total: 1 })
    await search('')
    await wrapper.get('button').trigger('click')
    expect(wrapper.findAll('.tag-pill')).toHaveLength(1)
    await wrapper.get('[aria-label="Remove Workforce"]').trigger('click')
    await search('')
    await wrapper.get('button').trigger('click')
    expect(wrapper.findAll('.tag-pill')).toHaveLength(1)
  })
  it('retains the selection on conflict and blocks a blind retry', async () => {
    const wrapper = await setup()
    await wrapper.get('[aria-label="Remove Workforce"]').trigger('click')
    vi.mocked(saveEntityTags).mockRejectedValue(new ApiError('Selection changed', 409))
    expect(await wrapper.vm.save()).toBe(false)
    await flushPromises()
    expect(wrapper.text()).toContain('Your selection is kept.')
    expect(await wrapper.vm.save()).toBe(false)
    expect(saveEntityTags).toHaveBeenCalledTimes(1)
  })
  it('does not expose editing for read-only permission and reports failed initial loads', async () => {
    const readonly = await setup([], false)
    expect(readonly.text()).toContain('No tags assigned.')
    expect(readonly.find('.app-select').exists()).toBe(false)
    expect(readonly.text()).toContain('do not have permission')
    vi.mocked(getEntityTags).mockRejectedValue(new Error('Unavailable'))
    await readonly.setProps({ assetId: 6 })
    await flushPromises()
    expect(readonly.get('[role="alert"]').text()).toContain('Unavailable')
  })
})
