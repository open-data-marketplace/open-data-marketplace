import { flushPromises, mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import FilterGroupRules from './FilterGroupRules.vue'
import { unsavedDecision } from '../../composables/useUnsavedChanges'
import type { SourceSystemDetailRead } from '../../services/generated/source_system_detail_read'
import type { GroupRead } from '../../services/generated/group_read'
import type { GroupDraft } from '../../services/sourceFilterGroups'

function render(editable = true, settings?: GroupDraft) {
  // Preview is a separate dialog contract; opening it must not call the draft writer.
  const save = vi.fn().mockResolvedValue(true)
  const wrapper = mount(FilterGroupRules, {
    props: {
      source: {
        id: 13,
        connector_configuration: { container_kinds: ['catalog', 'schema'], dataset_type: 'table' },
      } as SourceSystemDetailRead,
      group: {
        id: 4,
        name: 'Banking catalogs',
        source_rule: { rules: [{ pattern: 'banking_*' }] },
      } as GroupRead,
      settings: settings ?? {
        default_scan_action: 'include',
        unmatched_domain_action: 'source_default',
        scope_rules: [],
        domain_rules: [],
      },
      editable,
      busy: false,
      save,
    },
    global: {
      stubs: {
        FilterGroupPreview: {
          name: 'FilterGroupPreview',
          props: ['request'],
          template: '<div class="preview-stub" />',
        },
      },
    },
  })
  return { save, wrapper }
}
describe('Connected group filters', () => {
  it('removes Regex from Unity Catalog filter authoring without changing other connectors', async () => {
    const { wrapper } = render()
    expect(wrapper.find('option[value="regex"]').exists()).toBe(true)
    await wrapper.setProps({
      source: {
        ...wrapper.props('source'),
        connector_configuration: {
          ...wrapper.props('source').connector_configuration!,
          code: 'unity_catalog',
        },
      },
    })
    expect(wrapper.find('option[value="regex"]').exists()).toBe(false)
    expect(
      wrapper
        .findAll('select[aria-label="Match type"] option')
        .map((option) => option.attributes('value')),
    ).toEqual(['exact', 'glob'])
    wrapper.unmount()
  })

  it('offers supported targets, exact match labels and on-demand inheritance guidance', () => {
    const { wrapper } = render()
    expect(wrapper.text()).toContain('No additional filters')
    expect(wrapper.get('[popover]').text()).toContain('Data Domain assignment is inherited')
    expect(wrapper.findAll('option').map((option) => option.text())).toEqual([
      'Catalog',
      'Database / schema',
      'Table',
      'Exact',
      'Glob',
      'Regex (bounded)',
    ])
    expect(wrapper.find('.mg-match-preview').exists()).toBe(false)
    wrapper.unmount()
  })
  it('explains catalog scope without requiring child names to share its prefix', async () => {
    // Inherited catalog boundaries constrain every target, while child expressions use their own names.
    const { wrapper } = render()
    expect(wrapper.text()).toContain('Must be able to match catalogs within “banking_*”')
    await wrapper.get('select[aria-label="Target"]').setValue('schema')
    expect(wrapper.text()).toContain('these names do not need the catalog prefix')
    expect(wrapper.text()).not.toContain('Must be able to match catalogs within')
    wrapper.unmount()
  })
  it('keeps details read-only for non-editors', () => {
    const { wrapper } = render(false)
    expect(wrapper.get('fieldset').attributes('disabled')).toBeDefined()
    expect(wrapper.text()).toContain('Filter details')
    expect(wrapper.text()).not.toContain('New filter')
    wrapper.unmount()
  })
  it('lets only administrators opt a Unity Catalog Schema exclusion into suspending inheritance', async () => {
    const { wrapper, save } = render()
    const source = wrapper.props('source')
    const group = wrapper.props('group')
    await wrapper.setProps({
      source: {
        ...source,
        connector_configuration: { ...source.connector_configuration!, code: 'unity_catalog' },
      },
      group: {
        ...group,
        capabilities: { administer: false, edit_policy: true, publish_policy: true, reason: '' },
      },
    })
    await wrapper.get('select[aria-label="Target"]').setValue('schema')
    const suspension = () =>
      wrapper
        .findAll('label')
        .find((label) => label.text().includes('Suspend inherited Data Domain'))
    expect(suspension()).toBeUndefined()
    await wrapper.setProps({
      group: {
        ...wrapper.props('group'),
        capabilities: {
          ...wrapper.props('group').capabilities,
          administer: true,
        },
      },
    })
    await wrapper.get('input[maxlength="255"]').setValue('Information schema')
    await wrapper.get('input[maxlength="256"]').setValue('information_schema')
    await suspension()!.get('input').setValue(true)
    await wrapper.get('form').trigger('submit')
    expect(save).toHaveBeenCalledWith(
      expect.objectContaining({
        scope_rules: [expect.objectContaining({ kind: 'schema', suspend_inherited_domain: true })],
      }),
    )
    wrapper.unmount()
  })
  it('replaces unsaved input directly without a discard confirmation', async () => {
    const { wrapper } = render()
    await wrapper.get('input[maxlength="255"]').setValue('Unsaved exclusion')
    await wrapper
      .findAll('button')
      .find((button) => button.text().includes('New filter'))!
      .trigger('click')
    expect(unsavedDecision.value).toBeNull()
    await flushPromises()
    expect(wrapper.get<HTMLInputElement>('input[maxlength="255"]').element.value).toBe('')
    wrapper.unmount()
  })
  it('previews unsaved values without saving and retains the existing stable filter ID', async () => {
    vi.spyOn(HTMLFormElement.prototype, 'reportValidity').mockReturnValueOnce(true)
    // Replacing a selected filter must not append a second overlapping draft entry.
    const id = '10000000-0000-4000-8000-000000000001'
    const { wrapper, save } = render(true, {
      default_scan_action: 'include',
      unmatched_domain_action: 'source_default',
      domain_rules: [],
      scope_rules: [
        {
          id,
          name: 'Temporary tables',
          kind: 'table',
          match: 'regex',
          pattern: '^tmp_.*',
          action: 'exclude',
        },
      ],
    })
    await flushPromises()
    await wrapper.get('input[maxlength="256"]').setValue('^scratch_.*')
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Preview filter')!
      .trigger('click')
    expect(save).not.toHaveBeenCalled()
    const request = wrapper.findComponent({ name: 'FilterGroupPreview' }).props('request')
    expect(request).toMatchObject({
      existing_filter_id: id,
      candidate: { pattern: '^scratch_.*', id, kind: 'table' },
    })
    expect(wrapper.text()).toContain('Regex matches the whole name')
    wrapper.unmount()
  })
  it('saves a new exclusion only when Validate and save is submitted', async () => {
    const { wrapper, save } = render()
    await wrapper.get('input[maxlength="255"]').setValue('Exclude sandbox')
    await wrapper.get('input[maxlength="256"]').setValue('banking_sandbox*')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(save).toHaveBeenCalledWith(
      expect.objectContaining({
        scope_rules: [expect.objectContaining({ pattern: 'banking_sandbox*', action: 'exclude' })],
      }),
    )
    wrapper.unmount()
  })
})
