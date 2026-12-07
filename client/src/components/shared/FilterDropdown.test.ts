import { defineComponent, ref } from 'vue'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it } from 'vitest'
import FilterDropdown from './FilterDropdown.vue'
import type { FilterOption } from './FilterDropdown.vue'

enableAutoUnmount(afterEach)

function mountFilter(immediate = false) {
  return mount(
    defineComponent({
      components: { FilterDropdown },
      setup() {
        return {
          open: ref(false),
          selected: ref(['finance']),
          immediate,
          options: [
            { value: 'finance', label: 'Finance', count: 2 },
            { value: 'international', label: 'International', count: 1 },
          ],
        }
      },
      template: `<FilterDropdown id="test-domain" v-model="selected" v-model:open="open"
      label="Domain" icon="database" :options="options" :immediate="immediate"
      search-placeholder="Search domains..." />`,
    }),
    { attachTo: document.body },
  )
}

describe('FilterDropdown', () => {
  it('opens with the keyboard, labels checkboxes and commits changes only with Apply', async () => {
    const wrapper = mountFilter()
    const trigger = wrapper.get('button')
    await trigger.trigger('keydown', { key: 'ArrowDown' })
    await flushPromises()
    expect(trigger.attributes('aria-expanded')).toBe('true')
    expect(document.activeElement?.id).toBe('test-domain-search')
    const checkbox = document.querySelector<HTMLInputElement>('input[value="international"]')!
    expect(checkbox.closest('label')?.textContent).toContain('International')
    checkbox.click()
    await flushPromises()
    expect(trigger.text()).toContain('Domain · 1')
    document.querySelector<HTMLButtonElement>('.filter-dropdown__footer .button')!.click()
    await flushPromises()
    expect(trigger.text()).toContain('Domain · 2')
    expect(trigger.attributes('aria-expanded')).toBe('false')
    expect(document.activeElement).toBe(trigger.element)
  })

  const hierarchy: FilterOption[] = [
    { value: '1', label: 'International', count: 12 },
    { value: '2', label: 'Belgium', parentValue: '1', count: 5 },
    { value: '3', label: 'Czechia', parentValue: '1', count: 4 },
    { value: '4', label: 'Regional', parentValue: '2', count: 2 },
    { value: '5', label: 'Banking', count: 3 },
  ]
  async function mountTree(options = hierarchy, values: string[] = []) {
    const wrapper = mount(
      defineComponent({
        components: { FilterDropdown },
        setup: () => ({ open: ref(false), selected: ref(values), options }),
        template: `<FilterDropdown id="tree" v-model="selected" v-model:open="open"
          label="Domain" icon="database" mode="tree" :options="options"
          search-placeholder="Search domains..." />`,
      }),
      { attachTo: document.body },
    )
    await wrapper.get('button').trigger('click')
    await flushPromises()
    return wrapper
  }
  function checkbox(value: string) {
    return document.querySelector<HTMLInputElement>(`#tree-panel input[value="${value}"]`)!
  }
  async function disclose(name: string) {
    document.querySelector<HTMLButtonElement>(`#tree-panel button[aria-label="${name}"]`)!.click()
    await flushPromises()
  }
  async function choose(value: string) {
    checkbox(value).click()
    await flushPromises()
  }
  async function search(query: string) {
    const input = document.getElementById('tree-search') as HTMLInputElement
    input.value = query
    input.dispatchEvent(new Event('input'))
    await flushPromises()
  }
  async function applyTree() {
    document
      .querySelector<HTMLButtonElement>('#tree-panel .filter-dropdown__footer .button')!
      .click()
    await flushPromises()
  }

  describe('Domain tree filters', () => {
    it('starts collapsed, exposes counts and separates disclosure from draft selection', async () => {
      const wrapper = await mountTree()
      expect(checkbox('1').checked).toBe(false)
      expect(checkbox('2')).toBeNull()
      expect(checkbox('5').closest('li')!.textContent).toContain('3')
      expect(document.querySelector('[aria-label="Expand Banking"]')).toBeNull()
      await disclose('Expand International')
      expect(checkbox('2').checked).toBe(false)
      expect(checkbox('2').closest('li')!.textContent).toContain('5')
      expect(checkbox('1').closest('li')!.textContent).toContain('12')
      await disclose('Collapse International')
      expect(checkbox('2')).toBeNull()
      await applyTree()
      expect(wrapper.vm.selected).toEqual([])
    })

    it('selects and clears collapsed descendants beyond two levels with deterministic IDs', async () => {
      const wrapper = await mountTree()
      await choose('1')
      expect(wrapper.vm.selected).toEqual([])
      await disclose('Expand International')
      await disclose('Expand Belgium')
      expect(['1', '2', '3', '4'].every((id) => checkbox(id).checked)).toBe(true)
      await applyTree()
      expect(wrapper.vm.selected).toEqual(['1', '2', '4', '3'])
      await wrapper.get('button').trigger('click')
      await flushPromises()
      expect(checkbox('2')).toBeNull()
      expect(checkbox('1').checked).toBe(true)
      await choose('1')
      await applyTree()
      expect(wrapper.vm.selected).toEqual([])
    })

    it('derives mixed parents, promotes complete child selections and demotes partial branches', async () => {
      const wrapper = await mountTree()
      await disclose('Expand International')
      await disclose('Expand Belgium')
      await choose('4')
      expect(checkbox('2').checked).toBe(true)
      expect(checkbox('1').indeterminate).toBe(true)
      expect(checkbox('1').getAttribute('aria-checked')).toBe('mixed')
      await choose('3')
      expect(checkbox('1').checked).toBe(true)
      expect(checkbox('1').indeterminate).toBe(false)
      await choose('4')
      expect(checkbox('2').checked).toBe(false)
      expect(checkbox('1').indeterminate).toBe(true)
      await applyTree()
      expect(wrapper.vm.selected).toEqual(['3'])
    })

    it('finds collapsed descendants with ancestor context without changing selections or expansion', async () => {
      const wrapper = await mountTree(hierarchy, ['5'])
      await search('  REGIONAL ')
      expect(['1', '2', '4'].every((id) => checkbox(id))).toBe(true)
      expect(checkbox('3')).toBeNull()
      expect(checkbox('5')).toBeNull()
      expect(
        document.getElementById(checkbox('4').getAttribute('aria-describedby')!)!.textContent,
      ).toContain('International / Belgium / Regional')
      await disclose('Collapse Belgium')
      await search('')
      expect(checkbox('2')).toBeNull()
      expect(checkbox('5').checked).toBe(true)
      await applyTree()
      expect(wrapper.vm.selected).toEqual(['5'])
    })

    it('restores expanded branches after search and supports searching parent names', async () => {
      await mountTree()
      await disclose('Expand International')
      await search('Belgium')
      expect(checkbox('2')).not.toBeNull()
      expect(checkbox('3')).toBeNull()
      await search('')
      expect(checkbox('3')).not.toBeNull()
      expect(checkbox('4')).toBeNull()
      await search('International')
      expect(checkbox('4')).not.toBeNull()
    })

    it('clears only the draft and discards unapplied changes on Escape', async () => {
      const wrapper = await mountTree(hierarchy, ['5'])
      await choose('1')
      document.querySelector<HTMLButtonElement>('#tree-panel .text-link')!.click()
      await flushPromises()
      expect(checkbox('1').checked).toBe(false)
      expect(checkbox('5').checked).toBe(false)
      document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }))
      await flushPromises()
      expect(wrapper.vm.selected).toEqual(['5'])
      expect(document.activeElement).toBe(wrapper.get('button').element)
      await wrapper.get('button').trigger('click')
      await flushPromises()
      expect(checkbox('5').checked).toBe(true)
    })

    it('ignores disabled descendants when selecting a branch and completing parents', async () => {
      const wrapper = await mountTree([
        { value: '1', label: 'Parent' },
        { value: '2', label: 'Available', parentValue: '1' },
        { value: '3', label: 'Unavailable', parentValue: '1', disabled: true },
      ])
      await disclose('Expand Parent')
      expect(checkbox('3').disabled).toBe(true)
      await choose('2')
      expect(checkbox('1').checked).toBe(true)
      expect(checkbox('3').checked).toBe(false)
      await applyTree()
      expect(wrapper.vm.selected).toEqual(['1', '2'])
    })

    it.each([{ options: [] }, { options: hierarchy }])(
      'renders empty and no-match states without fabricating options',
      async ({ options }) => {
        await mountTree(options)
        await search('unmatched domain')
        expect(document.querySelector('#tree-panel [role="status"]')!.textContent).toContain(
          'No domains found',
        )
        expect(document.querySelectorAll('#tree-panel input[type="checkbox"]')).toHaveLength(0)
      },
    )

    it('surfaces invalid parent references and safely detaches cycles and duplicates', async () => {
      await mountTree([
        { value: '1', label: 'First', parentValue: '2' },
        { value: '2', label: 'Second', parentValue: '1' },
        { value: '3', label: 'Orphan', parentValue: 'missing' },
        { value: '3', label: 'Duplicate' },
      ])
      expect(document.querySelector('#tree-panel [role="alert"]')!.textContent).toContain('invalid')
      expect(checkbox('3')).not.toBeNull()
      await disclose('Expand Second')
      expect(checkbox('1')).not.toBeNull()
      await choose('2')
      await applyTree()
      expect(document.querySelector('#tree-panel')).toBeNull()
    })
  })

  it('discards unapplied changes on Escape, outside pointer and focus departure', async () => {
    const wrapper = mountFilter()
    const trigger = wrapper.get('button')
    for (const reason of ['escape', 'pointer', 'focus']) {
      await trigger.trigger('click')
      await flushPromises()
      document.querySelector<HTMLInputElement>('input[value="finance"]')!.click()
      if (reason === 'escape')
        document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
      else
        document.body.dispatchEvent(
          new Event(reason === 'pointer' ? 'pointerdown' : 'focusin', { bubbles: true }),
        )
      await flushPromises()
      expect(trigger.attributes('aria-expanded')).toBe('false')
      expect(trigger.text()).toContain('Domain · 1')
    }
    await trigger.trigger('click')
    await flushPromises()
    expect(document.querySelector<HTMLInputElement>('input[value="finance"]')!.checked).toBe(true)
  })

  it('applies issue-style choices immediately while retaining the rounded shared panel', async () => {
    const wrapper = mountFilter(true)
    await wrapper.get('button').trigger('click')
    await flushPromises()
    document.querySelector<HTMLInputElement>('input[value="international"]')!.click()
    await flushPromises()
    expect(wrapper.get('button').text()).toContain('Domain · 2')
    expect(document.querySelector('.filter-dropdown__footer .button')).toBeNull()
  })
})
