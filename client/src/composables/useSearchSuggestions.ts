import { computed, watch, type Ref } from 'vue'
import { searchSuggestions, type SearchEntityType } from '../services/search'
import { useRetryableSearch } from './useRetryableSearch'

export function useSearchSuggestions(
  query: Ref<string>,
  type: Ref<SearchEntityType | undefined>,
  enabled: Ref<boolean>,
  fetchSuggestions: typeof searchSuggestions = searchSuggestions,
) {
  // Reuse the existing request generation, cancellation, timeout and debounce owner.
  const lookup = useRetryableSearch((input: { query: string; type?: SearchEntityType }, signal) =>
    fetchSuggestions(input.query, input.type, signal),
  )
  const eligible = computed(
    () => enabled.value && Array.from(query.value.replace(/\s/g, '')).length >= 2,
  )
  function refresh() {
    // A criteria snapshot prevents later typing or category changes from changing an in-flight request.
    if (eligible.value) lookup.run({ query: query.value.trim(), type: type.value }, 250)
    else lookup.reset()
  }
  watch([query, type, enabled], refresh, { flush: 'sync' })
  return {
    ...lookup,
    eligible,
    refresh,
    items: computed(() => lookup.result.value?.slice(0, 4) ?? []),
  }
}
