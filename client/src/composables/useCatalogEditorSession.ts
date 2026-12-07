import { computed, onBeforeUnmount, ref, watch, type Ref } from 'vue'
import { getCatalogEditor, saveCatalogEditor } from '../services/catalogReview'
import type { CatalogEditorContent } from '../services/generated/catalog_editor_content'
import type { CatalogEditorRead } from '../services/generated/catalog_editor_read'

export type CatalogEditorState = Required<Omit<CatalogEditorContent, 'key'>> & { key?: string }
export function blankCatalogEditor(): CatalogEditorState {
  // No domain selection is different from an explicit Unassigned outcome.
  return {
    key: undefined,
    name: '',
    action: 'include',
    match: 'glob',
    expression: '',
    ids: [],
    names: [],
    domain: '',
  }
}
export function useCatalogEditorSession(
  source: () => number,
  policy: () => number,
  editor: Ref<CatalogEditorState>,
  baseRevision: Ref<number>,
) {
  // Only database acknowledgements establish a clean navigation baseline; localStorage never owns this content.
  const ready = ref(false),
    revision = ref(0),
    error = ref(''),
    saving = ref(false),
    acknowledged = ref(0)
  // Expression whitespace is meaningful: preserve exact keystrokes rather than rich-text normalization.
  const serialize = (value: CatalogEditorState) =>
    JSON.stringify([
      value.key ?? null,
      value.name,
      value.action,
      value.match,
      value.expression,
      value.ids,
      value.names,
      value.domain,
    ])
  const blank = serialize(blankCatalogEditor())
  const snapshot = () => JSON.stringify([serialize(editor.value), baseRevision.value])
  const saved = ref('')
  const pending = computed(() => ready.value && snapshot() !== saved.value)
  const hasContent = computed(() => serialize(editor.value) !== blank)
  const status = computed(() =>
    error.value
      ? ready.value
        ? 'Save failed'
        : 'Unable to load saved editor'
      : !ready.value
        ? 'Loading saved editor…'
        : saving.value
          ? 'Saving…'
          : pending.value
            ? 'Unsaved changes'
            : !hasContent.value && revision.value === 0
              ? 'No unfinished editor work'
              : 'Saved',
  )
  let timer: ReturnType<typeof setTimeout> | undefined
  let flight: Promise<boolean> | undefined
  let disposed = false
  const failedDiscard = ref(false)
  let restoring = false
  let generation = 0
  onBeforeUnmount(() => {
    disposed = true
    generation++
    clearTimeout(timer)
  })
  function accept(data: CatalogEditorRead, replace: boolean) {
    // Autosave acknowledgements update concurrency state, never replace text typed while a request was in flight.
    if (data.revision < revision.value) return
    revision.value = data.revision
    if (replace) {
      restoring = true
      editor.value = data.content
        ? { ...blankCatalogEditor(), ...data.content, key: data.content.key ?? undefined }
        : blankCatalogEditor()
      baseRevision.value = data.base_policy_revision
      saved.value = snapshot()
      restoring = false
      error.value = ''
      failedDiscard.value = false
      acknowledged.value++
    }
  }
  async function restore(): Promise<boolean> {
    // Revisiting a policy restores this user's non-executable buffer after the shared rule draft loads.
    clearTimeout(timer)
    ready.value = false
    error.value = ''
    const requestGeneration = generation
    try {
      const data = await getCatalogEditor(source(), policy())
      if (disposed || requestGeneration !== generation) return false
      accept(data, true)
      ready.value = true
      return true
    } catch (caught) {
      error.value =
        caught instanceof Error ? caught.message : 'Unable to load saved editor work. Retry.'
      return false
    }
  }
  async function flush(): Promise<boolean> {
    // Serialize autosaves in this tab, then send the latest text with the last acknowledged server revision.
    clearTimeout(timer)
    if (flight) {
      if (!(await flight)) return false
      return flush()
    }
    if (!ready.value) return false
    if (failedDiscard.value) return discard()
    if (!pending.value) return true
    const requestGeneration = generation
    const sent = snapshot()
    const payload = {
      revision: revision.value,
      base_policy_revision: baseRevision.value,
      content: hasContent.value ? { ...editor.value } : null,
    }
    saving.value = true
    error.value = ''
    flight = (async () => {
      try {
        const data = await saveCatalogEditor(source(), policy(), payload)
        if (disposed || requestGeneration !== generation || data.revision < revision.value)
          return true
        revision.value = data.revision
        saved.value = sent
        if (!pending.value) acknowledged.value++
        return true
      } catch (caught) {
        if (!disposed && requestGeneration === generation)
          error.value = caught instanceof Error ? caught.message : 'Editor save failed. Retry.'
        return false
      } finally {
        if (requestGeneration === generation) {
          saving.value = false
          flight = undefined
        }
      }
    })()
    return flight
  }
  async function discard(): Promise<boolean> {
    // Discard is explicit and concurrency guarded; a stale tab cannot erase newer private work.
    if (flight && !(await flight)) return false
    clearTimeout(timer)
    saving.value = true
    const requestGeneration = generation
    try {
      const data = await saveCatalogEditor(source(), policy(), {
        revision: revision.value,
        base_policy_revision: baseRevision.value,
        content: null,
      })
      if (disposed || requestGeneration !== generation) return false
      accept(data, true)
      return true
    } catch (caught) {
      if (disposed || requestGeneration !== generation) return false
      failedDiscard.value = true
      error.value =
        caught instanceof Error ? caught.message : 'Unable to discard editor work. Retry.'
      return false
    } finally {
      if (requestGeneration === generation) saving.value = false
    }
  }
  async function keepLocal(): Promise<boolean> {
    // The user explicitly chooses to replace their other tab's buffer; another concurrent write can still reject it.
    try {
      failedDiscard.value = false
      const data = await getCatalogEditor(source(), policy())
      revision.value = data.revision
      ready.value = true
      saved.value = ''
      return flush()
    } catch (caught) {
      error.value = caught instanceof Error ? caught.message : 'Unable to retry editor work.'
      return false
    }
  }
  watch([source, policy], () => {
    // Context changes restore the new private buffer without adopting acknowledgements from the previous one.
    generation++
    clearTimeout(timer)
    flight = undefined
    saving.value = false
    revision.value = 0
    ready.value = false
    saved.value = ''
    void restore()
  })
  watch(
    snapshot,
    () => {
      if (!ready.value || restoring || disposed) return
      clearTimeout(timer)
      error.value = ''
      failedDiscard.value = false
      timer = setTimeout(() => void flush(), 700)
    },
    { flush: 'sync' },
  )
  return {
    ready,
    revision,
    error,
    saving,
    pending,
    hasContent,
    acknowledged,
    status,
    restore,
    flush,
    discard,
    keepLocal,
    accept,
  }
}
