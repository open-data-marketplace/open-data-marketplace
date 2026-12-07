import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import DataQualityScorePopover from './DataQualityScorePopover.vue'
import { scoreDetails, scoreItem } from './scorePopoverFixtures'

const fetchDetails = vi.hoisted(() => vi.fn())
vi.mock('../../services/dataQuality', () => ({ getDataQualityScoreDetails: fetchDetails }))
const wrappers: ReturnType<typeof mount>[] = []
function render(open = false) {
  const wrapper = mount(DataQualityScorePopover, {
    props: { item: scoreItem(), open },
    attachTo: document.body,
  })
  wrappers.push(wrapper)
  return wrapper
}
const dialog = () => document.querySelector<HTMLElement>('.dq-score-popover')

describe('Data Quality score explanation', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    fetchDetails.mockReset().mockResolvedValue(scoreDetails())
    vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(function (
      this: HTMLElement,
    ) {
      return this.classList.contains('dq-score-trigger')
        ? new DOMRect(700, 500, 60, 24)
        : new DOMRect(0, 0, 460, 300)
    })
    vi.spyOn(HTMLElement.prototype, 'scrollHeight', 'get').mockReturnValue(300)
  })
  afterEach(() => {
    wrappers.splice(0).forEach((wrapper) => wrapper.unmount())
    vi.useRealTimers()
    vi.restoreAllMocks()
    document.body.innerHTML = ''
  })
  it('waits 200ms before opening, cancels short hovers and only loads after opening', async () => {
    const wrapper = render()
    const button = wrapper.get('button')
    await button.trigger('pointerenter', { pointerType: 'mouse' })
    await vi.advanceTimersByTimeAsync(199)
    expect(wrapper.emitted('update:open')).toBeUndefined()
    expect(fetchDetails).not.toHaveBeenCalled()
    await button.trigger('pointerleave')
    await vi.advanceTimersByTimeAsync(200)
    expect(wrapper.emitted('update:open')).toBeUndefined()
    await button.trigger('pointerenter', { pointerType: 'mouse' })
    await vi.advanceTimersByTimeAsync(200)
    expect(wrapper.emitted('update:open')?.[0]).toEqual([true])
    await wrapper.setProps({ open: true })
    await flushPromises()
    expect(fetchDetails).toHaveBeenCalledWith(5)
    expect(dialog()?.textContent).toContain('Data quality · Asset 5')
  })
  it('keeps the panel open across the pointer gap and closes 150ms after leaving', async () => {
    const wrapper = render(true)
    await flushPromises()
    await wrapper.get('button').trigger('pointerleave')
    await vi.advanceTimersByTimeAsync(100)
    dialog()?.dispatchEvent(new Event('pointerenter'))
    await vi.advanceTimersByTimeAsync(200)
    expect(wrapper.emitted('update:open')).toBeUndefined()
    dialog()?.dispatchEvent(new Event('pointerleave'))
    await vi.advanceTimersByTimeAsync(149)
    expect(wrapper.emitted('update:open')).toBeUndefined()
    await vi.advanceTimersByTimeAsync(1)
    expect(wrapper.emitted('update:open')?.[0]).toEqual([false])
  })
  it('opens by native button activation, focuses the dialog, tabs to navigation and restores focus on Escape', async () => {
    const wrapper = render()
    await wrapper.get('button').trigger('click')
    await wrapper.setProps({ open: true })
    await flushPromises()
    await wrapper.get('button').trigger('keydown', { key: 'Tab' })
    expect(document.activeElement?.getAttribute('href')).toBe('#assets/5?tab=data-quality')
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
    expect(wrapper.emitted('update:open')?.slice(-1)[0]).toEqual([false])
    expect(document.activeElement).toBe(wrapper.get('button').element)
  })
  it('ignores touch hover, opens by tap, and closes on outside pointerdown', async () => {
    const wrapper = render()
    await wrapper.get('button').trigger('pointerenter', { pointerType: 'touch' })
    await vi.advanceTimersByTimeAsync(300)
    expect(wrapper.emitted('update:open')).toBeUndefined()
    await wrapper.get('button').trigger('click')
    expect(wrapper.emitted('update:open')?.[0]).toEqual([true])
    await wrapper.setProps({ open: true })
    await flushPromises()
    document.body.dispatchEvent(new Event('pointerdown', { bubbles: true }))
    expect(wrapper.emitted('update:open')?.slice(-1)[0]).toEqual([false])
  })
  it('shows loading and explicit retry without dismissing the panel', async () => {
    let reject: (reason: Error) => void = () => {}
    fetchDetails.mockReturnValueOnce(
      new Promise((_, fail) => {
        reject = fail
      }),
    )
    render(true)
    await flushPromises()
    expect(dialog()?.textContent).toContain('Loading current check results')
    reject(new Error('Unavailable'))
    await flushPromises()
    expect(dialog()?.querySelector('[role="alert"]')?.textContent).toContain('could not be loaded')
    const retry = dialog()?.querySelector<HTMLButtonElement>('[role="alert"] button')
    retry?.focus()
    retry?.click()
    await flushPromises()
    expect(document.activeElement).toBe(dialog())
    expect(dialog()?.querySelector('[role="alert"]')).toBeNull()
    expect(dialog()?.textContent).toContain('Completeness')
  })
  it('caches successful details for 30 seconds, then refreshes', async () => {
    const wrapper = render(true)
    await flushPromises()
    await wrapper.setProps({ open: false })
    await wrapper.setProps({ open: true })
    await flushPromises()
    expect(fetchDetails).toHaveBeenCalledTimes(1)
    await wrapper.setProps({ open: false })
    await vi.advanceTimersByTimeAsync(30_001)
    await wrapper.setProps({ open: true })
    await flushPromises()
    expect(fetchDetails).toHaveBeenCalledTimes(2)
  })
  it('reuses an in-flight request across rapid close and reopen and closes its navigation', async () => {
    let resolve: (value: ReturnType<typeof scoreDetails>) => void = () => {}
    fetchDetails.mockReturnValueOnce(
      new Promise((done) => {
        resolve = done
      }),
    )
    const wrapper = render(true)
    await wrapper.setProps({ open: false })
    await wrapper.setProps({ open: true })
    expect(fetchDetails).toHaveBeenCalledTimes(1)
    resolve(scoreDetails())
    await flushPromises()
    const link = dialog()?.querySelector('a')
    link?.addEventListener('click', (event) => event.preventDefault())
    link?.click()
    expect(wrapper.emitted('update:open')?.slice(-1)[0]).toEqual([false])
  })
  it('rejects late evidence for a replaced Asset and cleans pending hover timers on unmount', async () => {
    let resolve: (value: ReturnType<typeof scoreDetails>) => void = () => {}
    fetchDetails.mockReturnValueOnce(
      new Promise((done) => {
        resolve = done
      }),
    )
    const wrapper = render(true)
    await flushPromises()
    await wrapper.setProps({ item: scoreItem(6) })
    await flushPromises()
    resolve(scoreDetails({ checks: [{ ...scoreDetails().checks[0], name: 'Wrong Asset' }] }))
    await flushPromises()
    expect(dialog()?.textContent).not.toContain('Wrong Asset')
    expect(fetchDetails).toHaveBeenLastCalledWith(6)
    await wrapper.setProps({ open: false })
    await wrapper.get('button').trigger('pointerenter', { pointerType: 'mouse' })
    const count = wrapper.emitted('update:open')?.length ?? 0
    wrapper.unmount()
    wrappers.pop()
    await vi.advanceTimersByTimeAsync(250)
    expect(wrapper.emitted('update:open')?.length ?? 0).toBe(count)
  })
  it('reloads a refreshed inventory row even if its previous request is still in flight', async () => {
    fetchDetails.mockReturnValueOnce(new Promise(() => {}))
    const wrapper = render(true)
    await wrapper.setProps({ item: { ...scoreItem(), score: '50.00' } })
    await flushPromises()
    expect(fetchDetails).toHaveBeenCalledTimes(2)
    expect(dialog()?.textContent).toContain('Completeness')
  })
  it('renders actual priority order, metadata, maximum bounded evidence and more-check navigation', async () => {
    fetchDetails.mockResolvedValue(
      scoreDetails({
        total_checks: 12,
        checks: Array.from({ length: 5 }, (_, i) => ({
          ...scoreDetails().checks[0],
          id: i + 1,
          name: `Priority ${i}`,
        })),
      }),
    )
    render(true)
    await flushPromises()
    expect(dialog()?.querySelectorAll('li')).toHaveLength(5)
    expect(dialog()?.querySelector('li')?.textContent).toContain('Priority 0')
    expect(dialog()?.textContent).toContain('91.2%')
    expect(dialog()?.textContent).toContain('Minimum')
    expect(dialog()?.textContent).toContain('+ 7 more checks')
    expect(dialog()?.querySelector('a')?.getAttribute('href')).toBe('#assets/5?tab=data-quality')
  })
  it.each([0, 2])(
    'preserves unknown and no-check state with %i configured checks',
    async (total) => {
      fetchDetails.mockResolvedValue(
        scoreDetails({
          score: null,
          rag_status: 'unknown',
          total_checks: total,
          checks: [],
          coverage: '0',
        }),
      )
      render(true)
      await flushPromises()
      expect(dialog()?.querySelector('[role="progressbar"]')).toBeNull()
      expect(dialog()?.textContent).toContain(
        total
          ? 'No current Data Quality assessment available.'
          : 'No Data Quality Checks configured.',
      )
    },
  )
  it('prefers above, flips below near the top and clamps at the right viewport edge', async () => {
    render(true)
    await flushPromises()
    expect(dialog()?.dataset.placement).toBe('above')
    vi.mocked(HTMLElement.prototype.getBoundingClientRect).mockReturnValue(
      new DOMRect(980, 25, 30, 24),
    )
    window.dispatchEvent(new Event('resize'))
    await flushPromises()
    expect(dialog()?.dataset.placement).toBe('below')
    expect(
      parseFloat(dialog()?.style.left ?? '') + parseFloat(dialog()?.style.width ?? ''),
    ).toBeLessThanOrEqual(innerWidth - 16)
    expect(dialog()?.parentElement).toBe(document.body)
  })
})
