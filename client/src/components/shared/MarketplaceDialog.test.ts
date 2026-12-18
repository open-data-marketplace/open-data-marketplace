import { defineComponent, ref } from 'vue'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterEach, expect, it } from 'vitest'
import {
  resolveUnsavedDecision,
  unsavedDecision,
  useUnsavedChanges,
} from '../../composables/useUnsavedChanges'
import MarketplaceDialog from './MarketplaceDialog.vue'

enableAutoUnmount(afterEach)

it('keeps slotted identity and blocks every dismissal while saving', async () => {
  const wrapper = mount(MarketplaceDialog, {
    props: { title: 'Publish', busy: true, widescreen: true },
    slots: {
      heading: '<template #heading="{ titleId }"><h2 :id="titleId">Publish release</h2></template>',
      footer: '<button>Review</button>',
    },
  })
  expect(wrapper.get('h2').attributes('id')).toBe(wrapper.attributes('aria-labelledby'))
  expect(wrapper.get('footer').text()).toBe('Review')
  expect(wrapper.classes()).toContain('tag-dialog--widescreen')
  await wrapper.trigger('cancel')
  await wrapper.trigger('click')
  await wrapper.get('header button').trigger('click')
  expect(wrapper.emitted('close')).toBeUndefined()
  await wrapper.setProps({ busy: false })
  await wrapper.trigger('cancel')
  expect(wrapper.emitted('close')).toHaveLength(1)
})

it('preserves a dirty draft until the user confirms dismissal', async () => {
  const Draft = defineComponent({
    setup() {
      const value = ref('')
      useUnsavedChanges(() => value.value)
      return { value }
    },
    template: '<input v-model="value" />',
  })
  const wrapper = mount(MarketplaceDialog, {
    props: { title: 'Edit' },
    slots: { default: Draft },
    attachTo: document.body,
  })
  await wrapper.get('input').setValue('Draft')
  await wrapper.trigger('cancel')
  expect(unsavedDecision.value).not.toBeNull()
  resolveUnsavedDecision(false)
  await flushPromises()
  expect(wrapper.emitted('close')).toBeUndefined()
  expect(wrapper.get('input').element.value).toBe('Draft')
  await wrapper.trigger('click')
  resolveUnsavedDecision(true)
  await flushPromises()
  expect(wrapper.emitted('close')).toHaveLength(1)
})

it('restores focus and scrolling one dialog at a time', () => {
  const before = document.body.style.overflow
  const parent = mount(MarketplaceDialog, {
    props: { title: 'Scan', description: 'Progress', wide: true },
    attachTo: document.body,
  })
  expect(parent.attributes('aria-describedby')).toBe(parent.get('p').attributes('id'))
  const opener = parent.get('button').element
  opener.focus()
  const nested = mount(MarketplaceDialog, {
    props: { title: 'Details' },
    slots: { default: '<input />' },
    attachTo: document.body,
  })
  expect(document.activeElement).toBe(nested.get('input').element)
  nested.unmount()
  expect(document.body.style.overflow).toBe('hidden')
  expect(document.activeElement).toBe(opener)
  parent.unmount()
  expect(document.body.style.overflow).toBe(before)
})

it('restores the original scrolling mode when navigation removes an entire dialog tree', async () => {
  // Manage tags can mount a second editor after the first dialog has locked the page.
  const before = document.body.style.overflow
  document.body.style.overflow = 'auto'
  try {
    const tree = mount(
      defineComponent({
        components: { MarketplaceDialog },
        setup: () => ({ editing: ref(false) }),
        template: `<MarketplaceDialog title="Manage tags">
        <button id="create" @click="editing = true">Create tag</button>
        <MarketplaceDialog v-if="editing" title="Create tag" />
      </MarketplaceDialog>`,
      }),
      { attachTo: document.body },
    )
    await tree.get('#create').trigger('click')
    expect(tree.findAll('dialog')).toHaveLength(2)
    expect(document.body.style.overflow).toBe('hidden')
    tree.unmount()
    expect(document.body.style.overflow).toBe('auto')
  } finally {
    document.body.style.overflow = before
  }
})
