import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { Database } from '@lucide/vue'
import AppSelect from './AppSelect.vue'
import { flushAsyncViews } from '../../testUtils'

const options = [
  { value: 10, label: 'Finance', description: 'Finance data', icon: 'database' },
  { value: 11, label: 'Risk', description: 'Risk data', icon: 'shield' },
  { value: 12, label: 'People', description: 'People data', disabled: true },
]

const originalInnerHeight = Object.getOwnPropertyDescriptor(window, 'innerHeight')

function setViewportHeight(height: number) {
  Object.defineProperty(window, 'innerHeight', { configurable: true, value: height })
}

function setElementHeight(element: HTMLElement, height: number) {
  Object.defineProperty(element, 'scrollHeight', { configurable: true, value: height })
  vi.spyOn(element, 'getBoundingClientRect').mockImplementation(() => {
    const maxHeight = Number.parseFloat(element.style.maxHeight)
    const measuredHeight = Number.isNaN(maxHeight) ? height : Math.min(height, maxHeight)
    return new DOMRect(20, 0, 240, measuredHeight)
  })
}

describe('AppSelect', () => {
  it.each([
    { selected: 11, choice: 'International', expected: 10 },
    { selected: 10, choice: 'Belgium', expected: 11 },
    { selected: 11, choice: 'All domains', expected: null },
    { selected: 10, choice: 'String ID', expected: '10' },
  ])(
    'uses the shared tree without changing a scalar selection: $choice',
    async ({ selected, choice, expected }) => {
      // Choosing one Domain must never promote its parent or implicitly select descendants.
      const wrapper = mount(AppSelect, {
        props: {
          id: 'domain-tree',
          label: 'Domain',
          mode: 'tree',
          modelValue: selected,
          options: [
            { value: null, label: 'All domains' },
            { value: 10, label: 'International' },
            { value: 11, label: 'Belgium', parentValue: 10 },
            { value: '10', label: 'String ID' },
          ],
        },
        attachTo: document.body,
      })
      try {
        await wrapper.get('[role="combobox"]').trigger('click')
        await flushAsyncViews()
        const menu = document.getElementById('domain-tree-listbox')!
        expect(menu.getAttribute('role')).toBe('dialog')
        expect(menu.querySelector('[role="radiogroup"]')).not.toBeNull()
        expect(wrapper.emitted('update:modelValue')).toBeUndefined()
        expect(menu.textContent).not.toContain('Belgium')
        const search = menu.querySelector<HTMLInputElement>('input[type="search"]')!
        expect(document.activeElement).toBe(search)
        search.value = choice
        search.dispatchEvent(new Event('input', { bubbles: true }))
        await flushPromises()
        if (choice === 'Belgium') expect(menu.textContent).toContain('International')
        const label = [...menu.querySelectorAll('label')].find(
          (label) => label.textContent?.trim() === choice,
        )!
        document.getElementById(label.htmlFor)!.click()
        await flushPromises()
        expect(wrapper.emitted('update:modelValue')).toEqual([[expected]])
        expect(document.getElementById('domain-tree-listbox')).toBeNull()
        expect(document.activeElement).toBe(wrapper.get('[role="combobox"]').element)
      } finally {
        wrapper.unmount()
      }
    },
  )

  it('keeps tree disclosure independent and lets Tab reach its native controls', async () => {
    const wrapper = mount(AppSelect, {
      props: {
        id: 'domain-tree',
        label: 'Domain',
        mode: 'tree',
        modelValue: 11,
        options: [
          { value: 10, label: 'International' },
          { value: 11, label: 'Belgium', parentValue: 10 },
          { value: 12, label: 'Czechia', parentValue: 10, disabled: true },
        ],
      },
      attachTo: document.body,
    })
    try {
      await wrapper.get('[role="combobox"]').trigger('keydown', { key: 'ArrowDown' })
      await flushAsyncViews()
      const menu = document.getElementById('domain-tree-listbox')!
      menu.querySelector<HTMLButtonElement>('[aria-label="Expand International"]')!.click()
      await flushPromises()
      expect(menu.querySelector<HTMLInputElement>('[value="11"]')!.checked).toBe(true)
      expect(menu.querySelector<HTMLInputElement>('[value="10"]')!.checked).toBe(false)
      expect(menu.querySelector<HTMLInputElement>('[value="12"]')!.disabled).toBe(true)
      menu
        .querySelector('input')!
        .dispatchEvent(new KeyboardEvent('keydown', { key: 'Tab', bubbles: true }))
      await flushPromises()
      expect(document.getElementById('domain-tree-listbox')).not.toBeNull()
      expect(wrapper.emitted('update:modelValue')).toBeUndefined()
      menu.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
      await flushPromises()
      expect(document.getElementById('domain-tree-listbox')).toBeNull()
      expect(document.activeElement).toBe(wrapper.get('[role="combobox"]').element)
    } finally {
      wrapper.unmount()
    }
  })

  afterEach(() => {
    vi.restoreAllMocks()
    if (originalInnerHeight) Object.defineProperty(window, 'innerHeight', originalInnerHeight)
  })

  it('keeps a wider Domain tree inside the viewport without resizing its trigger', async () => {
    const wrapper = mount(AppSelect, {
      props: {
        id: 'narrow-domain',
        label: 'Domain',
        mode: 'tree',
        modelValue: 'all',
        options: [{ value: 'all', label: 'All domains' }],
      },
      attachTo: document.body,
    })
    const trigger = wrapper.get('[role="combobox"]')
    let left = window.innerWidth - 180
    vi.spyOn(trigger.element, 'getBoundingClientRect').mockImplementation(
      () => new DOMRect(left, 100, 160, 36),
    )
    await trigger.trigger('click')
    await flushAsyncViews()
    const menu = document.getElementById('narrow-domain-listbox')!
    Object.defineProperty(menu, 'offsetWidth', { configurable: true, value: 260 })
    window.dispatchEvent(new Event('resize'))
    expect(Number.parseFloat(menu.style.left) + menu.offsetWidth).toBeLessThan(window.innerWidth)
    expect(menu.style.width).toBe('160px')
    left = 0
    window.dispatchEvent(new Event('resize'))
    expect(Number.parseFloat(menu.style.left)).toBeGreaterThan(0)
    expect(trigger.attributes('style')).toBeUndefined()
    wrapper.unmount()
  })

  it('does not remeasure the menu when its results are scrolled', async () => {
    // Result scrolling keeps the current position; scrolling the surrounding page still tracks the trigger.
    const wrapper = mount(AppSelect, {
      props: { id: 'people-select', label: 'People', modelValue: 10, options, searchable: true },
      attachTo: document.body,
    })
    try {
      await wrapper.get('[role="combobox"]').trigger('click')
      await flushPromises()
      const measure = vi.spyOn(wrapper.get('[role="combobox"]').element, 'getBoundingClientRect')
      document.querySelector('.app-select__options')!.dispatchEvent(new Event('scroll'))
      expect(measure).not.toHaveBeenCalled()
      window.dispatchEvent(new Event('scroll'))
      expect(measure).toHaveBeenCalledOnce()
    } finally {
      wrapper.unmount()
    }
  })

  it('keeps a native scrollbar focus transfer inside its modal open', async () => {
    // The dialog receives focus during scrollbar use, while a different form control should still dismiss results.
    const dialog = document.createElement('dialog')
    const outside = document.createElement('button')
    document.body.append(dialog, outside)
    const wrapper = mount(AppSelect, {
      props: { id: 'people-select', label: 'People', modelValue: 10, options, searchable: true },
      attachTo: dialog,
    })
    try {
      await wrapper.get('[role="combobox"]').trigger('click')
      await flushPromises()
      const query = document.querySelector('[role="searchbox"]')!
      query.dispatchEvent(new FocusEvent('focusout', { bubbles: true, relatedTarget: dialog }))
      await flushPromises()
      expect(dialog.querySelector('.app-select__menu')).not.toBeNull()
      query.dispatchEvent(new FocusEvent('focusout', { bubbles: true, relatedTarget: outside }))
      await flushPromises()
      expect(dialog.querySelector('.app-select__menu')).toBeNull()
    } finally {
      wrapper.unmount()
      dialog.remove()
      outside.remove()
    }
  })

  it('keeps a compact two-option menu attached when opening upward', async () => {
    setViewportHeight(800)
    const wrapper = mount(AppSelect, {
      props: {
        id: 'status-select',
        label: 'Status',
        modelValue: 'public',
        options: [
          { value: 'public', label: 'Public' },
          { value: 'private', label: 'Private' },
        ],
      },
      attachTo: document.body,
    })
    vi.spyOn(wrapper.get('[role="combobox"]').element, 'getBoundingClientRect').mockReturnValue(
      new DOMRect(20, 700, 240, 44),
    )
    await wrapper.get('[role="combobox"]').trigger('click')
    await flushPromises()

    const menu = document.body.querySelector<HTMLElement>('.app-select__menu')!
    setElementHeight(menu, 112)
    window.dispatchEvent(new Event('resize'))

    expect(menu.style.top).toBe('582px')
    expect(menu.style.maxHeight).toBe('320px')
    wrapper.unmount()
  })

  it('opens downward with the same gap and repositions after scrolling', async () => {
    setViewportHeight(800)
    const wrapper = mount(AppSelect, {
      props: {
        id: 'domain-select',
        label: 'Domain',
        modelValue: 10,
        options: [{ value: 10, label: 'Finance' }],
      },
      attachTo: document.body,
    })
    let triggerRect = new DOMRect(20, 80, 240, 44)
    vi.spyOn(wrapper.get('[role="combobox"]').element, 'getBoundingClientRect').mockImplementation(
      () => triggerRect,
    )
    await wrapper.get('[role="combobox"]').trigger('click')
    await flushPromises()

    const menu = document.body.querySelector<HTMLElement>('.app-select__menu')!
    setElementHeight(menu, 70)
    window.dispatchEvent(new Event('resize'))
    expect(menu.style.top).toBe('130px')

    triggerRect = new DOMRect(20, 300, 240, 44)
    window.dispatchEvent(new Event('scroll'))
    expect(menu.style.top).toBe('350px')
    wrapper.unmount()
  })

  it('constrains a tall searchable menu and keeps it attached to the trigger', async () => {
    setViewportHeight(400)
    const wrapper = mount(AppSelect, {
      props: { id: 'domain-select', label: 'Domain', modelValue: 10, options, searchable: true },
      attachTo: document.body,
    })
    vi.spyOn(wrapper.get('[role="combobox"]').element, 'getBoundingClientRect').mockReturnValue(
      new DOMRect(20, 220, 240, 44),
    )
    await wrapper.get('[role="combobox"]').trigger('click')
    await flushPromises()

    const menu = document.body.querySelector<HTMLElement>('.app-select__menu')!
    setElementHeight(menu, 600)
    window.dispatchEvent(new Event('resize'))

    expect(menu.style.maxHeight).toBe('202px')
    expect(menu.style.top).toBe('12px')
    expect(menu.querySelector('.app-select__search')).not.toBeNull()
    expect(menu.querySelector('.app-select__options')).not.toBeNull()
    wrapper.unmount()
  })

  it('searches options and emits the original numeric value', async () => {
    const wrapper = mount(AppSelect, {
      props: {
        id: 'domain-select',
        label: 'Domain',
        modelValue: 10,
        options,
        searchable: true,
        searchPlaceholder: 'Search domains...',
      },
      attachTo: document.body,
    })
    await wrapper.get('[role="combobox"]').trigger('click')
    await flushPromises()

    const searchbox = document.body.querySelector<HTMLInputElement>('[role="searchbox"]')
    expect(searchbox).toBe(document.activeElement)
    searchbox!.value = 'risk'
    searchbox!.dispatchEvent(new Event('input', { bubbles: true }))
    await flushPromises()
    expect(document.body.querySelectorAll('[role="option"]')).toHaveLength(1)
    document.body.querySelector<HTMLButtonElement>('[role="option"]')!.click()
    await flushPromises()

    expect(wrapper.emitted('update:modelValue')).toEqual([[11]])
    expect(document.body.querySelector('[role="listbox"]')).toBeNull()
    wrapper.unmount()
  })

  it('renders Lucide component icons for selected and menu options', async () => {
    const wrapper = mount(AppSelect, {
      props: {
        id: 'domain-select',
        label: 'Domain',
        modelValue: 10,
        options: [{ value: 10, label: 'Finance', icon: Database }],
      },
      attachTo: document.body,
    })

    expect(wrapper.find('.app-select__trigger .app-select__icon').exists()).toBe(true)
    await wrapper.get('[role="combobox"]').trigger('click')
    await flushPromises()
    expect(document.body.querySelector('.app-select__option .app-select__icon')).not.toBeNull()
    wrapper.unmount()
  })

  it('supports keyboard navigation, selection, and Escape focus restoration', async () => {
    const wrapper = mount(AppSelect, {
      props: {
        id: 'status-select',
        label: 'Status',
        modelValue: 'draft',
        options: [
          { value: 'draft', label: 'Draft' },
          { value: 'published', label: 'Published' },
        ],
      },
      attachTo: document.body,
    })
    const trigger = wrapper.get('[role="combobox"]')
    await trigger.trigger('keydown', { key: 'ArrowDown' })
    await flushPromises()
    expect(trigger.attributes('aria-expanded')).toBe('true')
    await trigger.trigger('keydown', { key: 'ArrowDown' })
    await trigger.trigger('keydown', { key: 'Enter' })
    expect(wrapper.emitted('update:modelValue')).toEqual([['published']])

    await trigger.trigger('keydown', { key: 'ArrowDown' })
    await trigger.trigger('keydown', { key: 'Escape' })
    await flushPromises()
    expect(trigger.attributes('aria-expanded')).toBe('false')
    expect(trigger.element).toBe(document.activeElement)
    wrapper.unmount()
  })

  it('exposes errors and prevents opening when disabled', async () => {
    const wrapper = mount(AppSelect, {
      props: {
        id: 'role-select',
        label: 'Role',
        modelValue: null,
        options: [{ value: 'guest', label: 'Guest' }],
        placeholder: 'Select a role',
        error: 'A role is required.',
        disabled: true,
      },
    })

    expect(wrapper.get('[role="combobox"]').attributes('aria-invalid')).toBe('true')
    expect(wrapper.get('[role="alert"]').text()).toBe('A role is required.')
    await wrapper.get('[role="combobox"]').trigger('click')
    expect(wrapper.find('[role="listbox"]').exists()).toBe(false)
  })
  it('retries a failed remote query through a real keyboard button without resetting the search', async () => {
    // The recovery button is not a listbox option and Enter must not select a stale result.
    const remoteSearch = vi
      .fn()
      .mockRejectedValueOnce(new Error('Offline'))
      .mockResolvedValueOnce([{ value: 7, label: 'Recovered owner' }])
    const wrapper = mount(AppSelect, {
      attachTo: document.body,
      props: {
        id: 'retry-owner',
        label: 'Owner',
        modelValue: null,
        options: [],
        searchable: true,
        remoteSearch,
      },
    })
    await wrapper.get('[role=combobox]').trigger('click')
    await flushAsyncViews()
    const retry = document.querySelector<HTMLButtonElement>('.retry-notice button')!
    expect(retry.textContent).toContain('Retry')
    const event = new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true })
    retry.dispatchEvent(event)
    expect(event.defaultPrevented).toBe(false)
    retry.click()
    await flushPromises()
    expect(remoteSearch.mock.calls.map(([query]) => query)).toEqual(['', ''])
    expect(document.body.textContent).toContain('Recovered owner')
    expect(wrapper.emitted('update:modelValue')).toBeUndefined()
    wrapper.unmount()
  })
})

describe('selected option context', () => {
  it('shows a selected scope badge only when the caller requests it', async () => {
    // Existing selectors keep their appearance; the mapper can retain the chosen Database/Table kind.
    const wrapper = mount(AppSelect, {
      props: {
        id: 'asset-kind',
        label: 'Scope',
        modelValue: 10,
        options: [{ value: 10, label: 'Registry', badge: 'Table' }],
      },
    })
    expect(wrapper.get('[role="combobox"]').text()).not.toContain('Table')
    await wrapper.setProps({ showSelectedBadge: true })
    expect(wrapper.get('[role="combobox"]').text()).toContain('Table')
    wrapper.unmount()
  })
})
