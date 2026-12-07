import { afterEach, describe, expect, it, vi } from 'vitest'
import { handleTabKeydown } from './tabNavigation'
import { nextTick } from 'vue'

afterEach(() => document.querySelectorAll('[data-tab-fixture]').forEach((e) => e.remove()))

function widget() {
  // Represent two independent catalogue widgets so keyboard actions cannot cross their boundaries.
  const root = document.createElement('div')
  root.dataset.tabFixture = 'true'
  root.innerHTML = `<div role="tablist">
    <button role="tab" id="first">Overview</button>
    <button role="tab" disabled>Unavailable</button>
    <button role="tab" aria-disabled="true">Restricted</button>
    <button role="tab" hidden>Hidden</button>
    <button role="tab" id="last">Relationships</button>
  </div><div role="tablist"><button role="tab" id="other">Other widget</button></div>`
  document.body.append(root)
  const activate = vi.fn()
  root.querySelectorAll<HTMLButtonElement>('[role="tab"]').forEach((tab) => {
    tab.addEventListener('keydown', handleTabKeydown)
    tab.addEventListener('click', () => activate(tab.id))
  })
  return { root, activate }
}

describe('catalogue tab keyboard navigation', () => {
  it.each([
    ['first', 'ArrowRight', 'last'],
    ['last', 'ArrowRight', 'first'],
    ['first', 'ArrowLeft', 'last'],
    ['last', 'ArrowLeft', 'first'],
    ['last', 'Home', 'first'],
    ['first', 'End', 'last'],
  ])('moves from %s with %s to %s, skipping unavailable sections', (from, key, to) => {
    // The user's new section is focused and activated through its ordinary click action.
    const { root, activate } = widget()
    const event = new KeyboardEvent('keydown', { key, bubbles: true, cancelable: true })
    root.querySelector(`#${from}`)!.dispatchEvent(event)
    expect(document.activeElement?.id).toBe(to)
    expect(activate).toHaveBeenCalledExactlyOnceWith(to)
    expect(event.defaultPrevented).toBe(true)
  })

  it('keeps a single-tab widget local and leaves native activation and browser shortcuts alone', () => {
    // Enter/Space use native button behavior; Alt+Left must remain browser Back.
    const { root, activate } = widget()
    const current = root.querySelector<HTMLButtonElement>('#other')!
    current.dispatchEvent(new KeyboardEvent('keydown', { key: 'End' }))
    expect(activate).toHaveBeenCalledExactlyOnceWith('other')
    activate.mockClear()
    for (const options of [
      { key: 'Enter' },
      { key: ' ' },
      { key: 'Tab' },
      { key: 'ArrowLeft', altKey: true },
      { key: 'Home', ctrlKey: true },
    ]) {
      const event = new KeyboardEvent('keydown', { ...options, cancelable: true })
      current.dispatchEvent(event)
      expect(event.defaultPrevented).toBe(false)
    }
    expect(activate).not.toHaveBeenCalled()
  })

  it('does not navigate from an unavailable tab or a control outside a tablist', () => {
    // Disabled sections and unrelated controls cannot become a route to hidden functionality.
    const { root, activate } = widget()
    root
      .querySelector('[aria-disabled="true"]')!
      .dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight', cancelable: true }))
    const outside = document.createElement('button')
    root.append(outside)
    outside.addEventListener('keydown', handleTabKeydown)
    outside.dispatchEvent(new KeyboardEvent('keydown', { key: 'Home' }))
    expect(activate).not.toHaveBeenCalled()
  })
  it('restores focus after an authorized destination remounts its tablist', async () => {
    // A route permission check must not strand a reader on the document body.
    const { root } = widget()
    root.querySelector('#last')!.addEventListener('click', () => root.remove())
    root.querySelector('#first')!.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight' }))
    await nextTick()
    const replacement = widget()
    await vi.waitFor(() =>
      expect(document.activeElement).toBe(replacement.root.querySelector('#last')),
    )
  })

  it('restores focus when the destination moves the same tab into a different position', async () => {
    // Reordering a connected tab can blur it without replacing the tab or tablist.
    const { root } = widget()
    const target = root.querySelector<HTMLButtonElement>('#last')!
    target.addEventListener('click', () => {
      target.parentElement?.prepend(target)
      target.blur()
    })
    root.querySelector('#first')!.dispatchEvent(new KeyboardEvent('keydown', { key: 'End' }))
    await nextTick()
    expect(document.activeElement).toBe(target)
  })

  it('cancels pending remount focus when the reader chooses another control', async () => {
    // A delayed section load never steals focus after another explicit keyboard action.
    const { root } = widget()
    root.querySelector('#last')!.addEventListener('click', () => root.remove())
    root.querySelector('#first')!.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight' }))
    await nextTick()
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Tab' }))
    const replacement = widget()
    await nextTick()
    expect(document.activeElement).not.toBe(replacement.root.querySelector('#last'))
  })
})
