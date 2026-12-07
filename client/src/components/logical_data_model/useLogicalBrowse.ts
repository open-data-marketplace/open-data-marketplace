import { onBeforeUnmount, ref, shallowRef, watch, type Ref } from 'vue'
import {
  usePersistentViewState,
  type ViewValue,
  type ViewFieldRule,
} from '../../composables/usePersistentViewState'
import { ApiError } from '../../services/auth'
import type { LogicalEntityListOptions } from '../../services/logicalDataModels'

export function useLogicalBrowse<Page extends { total: number }>(
  route: string,
  fetchPage: (options: LogicalEntityListOptions, signal: AbortSignal) => Promise<Page>,
  settings: {
    pageSize?: number
    filters?: Record<string, Ref<ViewValue>>
    rules?: Record<string, ViewFieldRule>
  } = {},
) {
  const pageSize = settings.pageSize ?? 25
  const page = shallowRef<Page | null>(null)
  const searchText = ref('')
  const offset = ref(0)
  const loading = ref(true)
  const error = ref('')
  let generation = 0
  let controller: AbortController | undefined
  let timer: ReturnType<typeof setTimeout> | undefined
  let resetting = false
  const filters = settings.filters ?? {}
  const defaults = Object.fromEntries(
    Object.entries(filters).map(([key, field]) => [key, field.value]),
  )
  usePersistentViewState(
    route,
    { q: searchText, offset, ...filters },
    { offset: { step: pageSize }, ...settings.rules },
  )

  function invalidate() {
    // Typing invalidates an older response immediately, before the debounce expires.
    generation++
    controller?.abort()
    clearTimeout(timer)
    loading.value = true
    error.value = ''
  }
  async function load() {
    invalidate()
    const request = generation
    controller = new AbortController()
    try {
      const result = await fetchPage(
        { search: searchText.value.trim() || undefined, offset: offset.value, limit: pageSize },
        controller.signal,
      )
      if (request !== generation) return
      if (offset.value > 0 && offset.value >= result.total) {
        offset.value = Math.max(0, Math.floor((result.total - 1) / pageSize) * pageSize)
        void load()
        return
      }
      page.value = result
    } catch (caught) {
      if (request !== generation) return
      error.value =
        caught instanceof ApiError && caught.status === 401
          ? 'Sign in to browse this Logical Data Model.'
          : caught instanceof ApiError && caught.status === 403
            ? 'You do not have permission to browse this Logical Data Model.'
            : caught instanceof ApiError && caught.status === 404
              ? 'This Logical Data Model or Entity is not available for browsing.'
              : caught instanceof ApiError && caught.status === 422
                ? 'The selected filters are invalid. Reset the filters and try again.'
                : 'The results could not be loaded. Please try again.'
    } finally {
      if (request === generation) loading.value = false
    }
  }
  function clearSearch() {
    resetting = true
    searchText.value = ''
    for (const [key, field] of Object.entries(filters)) field.value = defaults[key]
    offset.value = 0
    resetting = false
    void load()
  }
  function changePage(next: number) {
    offset.value = (next - 1) * pageSize
    void load()
  }
  watch(
    searchText,
    () => {
      if (resetting) return
      invalidate()
      offset.value = 0
      timer = setTimeout(() => void load(), 250)
    },
    { flush: 'sync' },
  )
  watch(
    Object.values(filters),
    () => {
      if (resetting) return
      offset.value = 0
      void load()
    },
    { flush: 'sync' },
  )
  void load()
  onBeforeUnmount(() => {
    invalidate()
  })
  return { page, pageSize, searchText, offset, loading, error, load, clearSearch, changePage }
}
