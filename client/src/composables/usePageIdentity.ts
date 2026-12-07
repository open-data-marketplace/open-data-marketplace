import { onBeforeUnmount, onMounted, watch, type Ref } from 'vue'
import { branding } from '../services/branding'

export function usePageIdentity(main: Ref<HTMLElement | null>) {
  // Keep the browser title in sync when a destination or its loaded content changes.
  const update = () => {
    const title = main.value?.querySelector('h1')?.textContent?.trim()
    if (!title || /^loading\b/i.test(title)) return
    const productTitle = branding.value.browser_title?.trim()
    const identity = productTitle ? `${title} | ${productTitle}` : title
    if (document.title !== identity) document.title = identity
  }
  // Preserve the page context when Branding & appearance changes the installation title.
  watch(branding, update)
  const observer = new MutationObserver(update)
  onMounted(() => {
    if (main.value)
      observer.observe(main.value, {
        childList: true,
        subtree: true,
        characterData: true,
      })
    update()
  })
  onBeforeUnmount(() => observer.disconnect())
}
