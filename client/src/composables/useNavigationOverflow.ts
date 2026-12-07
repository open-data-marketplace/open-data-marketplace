import { nextTick, onMounted, onUnmounted, ref, watch, type Ref } from 'vue'

// Keep a contiguous prefix visible, reserving More only when the full catalogue cannot fit.
export function navigationVisibleCount(
  widths: readonly number[],
  available: number,
  more: number,
  gap: number,
  reserveMore = false,
): number {
  const budget = available - 2
  const total = widths.reduce((sum, width) => sum + width, 0) + Math.max(0, widths.length - 1) * gap
  if (total <= budget && !reserveMore) return widths.length
  let used = more
  let count = 0
  for (const width of widths) {
    if (used + gap + width > budget) break
    used += gap + width
    count++
  }
  return count
}

export function useNavigationOverflow(
  container: Ref<HTMLElement | null>,
  measurements: Ref<HTMLElement | null>,
  revision: () => unknown,
  reserveMore: () => boolean = () => false,
) {
  const visibleCount = ref(0)
  const ready = ref(false)
  const measuredWidth = ref(0)
  const hasMeasured = ref(false)
  let frame = 0
  let observer: ResizeObserver | undefined
  let disposed = false
  let lastFocused: HTMLElement | null = null

  function rememberFocus(event: FocusEvent) {
    lastFocused =
      event.target instanceof HTMLElement && container.value?.contains(event.target)
        ? event.target
        : null
  }

  async function measure() {
    frame = 0
    const nav = container.value
    const ruler = measurements.value
    if (!nav || !ruler) return
    const focused =
      document.activeElement instanceof HTMLElement && nav.contains(document.activeElement)
        ? document.activeElement
        : lastFocused
    const focusedId = focused?.dataset.navId
    const availableWidth = nav.getBoundingClientRect().width
    if (!availableWidth) {
      if (focused) document.querySelector<HTMLElement>('.mobile-toggle')?.focus()
      measuredWidth.value = 0
      ready.value = true
      return
    }
    const compact = getComputedStyle(nav).flexDirection === 'column'
    const widths = Array.from(
      ruler.querySelectorAll<HTMLElement>('[data-measure-item]'),
      (item) => item.getBoundingClientRect().width,
    )
    const more =
      ruler.querySelector<HTMLElement>('[data-measure-more]')?.getBoundingClientRect().width ?? 0
    const gap = Number.parseFloat(getComputedStyle(nav).columnGap) || 0
    visibleCount.value = compact
      ? 0
      : navigationVisibleCount(widths, availableWidth, more, gap, reserveMore())
    await nextTick()
    if (disposed) return

    // Validate the rendered edge as well as the ruler, including fractional browser geometry.
    const last =
      nav.querySelector<HTMLElement>('.more-navigation') ??
      nav.querySelector<HTMLElement>(':scope > a:last-of-type')
    if (
      !compact &&
      last &&
      last.getBoundingClientRect().right > nav.getBoundingClientRect().right &&
      visibleCount.value > 0
    ) {
      visibleCount.value--
      await nextTick()
    }
    if (focused && (!focused.isConnected || focused.getClientRects().length === 0)) {
      const replacement = focusedId
        ? Array.from(nav.querySelectorAll<HTMLElement>('[data-nav-id]')).find(
            (link) => link.dataset.navId === focusedId && link.getClientRects().length > 0,
          )
        : null
      ;(
        replacement ??
        nav.querySelector<HTMLElement>('.more-trigger') ??
        nav.querySelector<HTMLElement>(':scope > a') ??
        document.querySelector<HTMLElement>('.mobile-toggle')
      )?.focus()
    }
    hasMeasured.value = true
    measuredWidth.value = availableWidth
    ready.value = true
  }

  function schedule() {
    if (disposed) return
    ready.value = false
    if (!frame)
      frame = requestAnimationFrame(() => {
        void measure()
      })
  }

  watch(revision, schedule, { flush: 'post', deep: true })
  onMounted(() => {
    observer = new ResizeObserver(schedule)
    if (container.value) observer.observe(container.value)
    if (measurements.value) observer.observe(measurements.value)
    window.addEventListener('resize', schedule)
    document.addEventListener('focusin', rememberFocus)
    document.fonts?.addEventListener('loadingdone', schedule)
    void document.fonts?.ready.then(schedule)
    schedule()
  })
  onUnmounted(() => {
    disposed = true
    observer?.disconnect()
    cancelAnimationFrame(frame)
    window.removeEventListener('resize', schedule)
    document.removeEventListener('focusin', rememberFocus)
    document.fonts?.removeEventListener('loadingdone', schedule)
  })
  return { visibleCount, ready, hasMeasured, measuredWidth }
}
