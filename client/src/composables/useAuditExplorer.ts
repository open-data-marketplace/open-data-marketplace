import { computed, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import {
  exportAudit,
  getAuditSubjects,
  getAuditDomainOptions,
  searchAudit,
} from '../services/auditExplorer'
import type { AuditSearch } from '../services/generated/audit_search'
import type { AuditExplorerPage } from '../services/generated/audit_explorer_page'
import type { AuditSubjectOption } from '../services/generated/audit_subject_option'

export function useAuditExplorer() {
  // Draft controls and submitted criteria are separate so typing cannot relabel old results.
  const draft = reactive<AuditSearch>({ q: '', outcome: 'success' })
  const now = ref(Date.now())
  let clock: ReturnType<typeof setInterval> | undefined
  const period = ref('30')
  const customFrom = ref('')
  const customTo = ref('')
  const subjects = ref<AuditSubjectOption[]>([])
  const domainOptions = ref<{ value: number; label: string; parentValue?: number | null }[]>([])
  const applicationDomainOptions = ref<{ value: number; label: string }[]>([])
  const page = ref<AuditExplorerPage | null>(null)
  const submitted = ref<AuditSearch>({})
  const loading = ref(false)
  const error = ref('')
  const exporting = ref(false)
  const exportError = ref('')
  const notice = ref('')
  const view = ref<'table' | 'timeline'>('table')
  const expanded = ref<number | null>(null)
  const cursors = ref<(string | undefined)[]>([undefined])
  const index = ref(0)
  let generation = 0
  let controller: AbortController | undefined
  const discovery = new AbortController()
  const canPrevious = computed(() => index.value > 0)

  async function load(cursor?: string) {
    // Cancel and ignore stale responses, including errors from superseded filter requests.
    controller?.abort()
    controller = new AbortController()
    const request = ++generation
    loading.value = true
    error.value = ''
    page.value = null
    expanded.value = null
    exportError.value = ''
    try {
      const result = await searchAudit(submitted.value, cursor, controller.signal)
      if (request === generation) {
        page.value = result
        cursors.value[0] ??= result.snapshot
      }
    } catch (caught) {
      if (request === generation)
        error.value = caught instanceof Error ? caught.message : 'Audit events could not be loaded.'
    } finally {
      if (request === generation) loading.value = false
    }
  }
  function apply() {
    // All controls combine in one request and start again at the newest matching event.
    notice.value = ''
    const end = new Date()
    const start = new Date(end.getTime() - Number(period.value) * 86400000)
    const dates =
      period.value === 'custom'
        ? {
            date_from: customFrom.value ? new Date(customFrom.value).toISOString() : undefined,
            date_to: customTo.value ? new Date(customTo.value).toISOString() : undefined,
          }
        : { date_from: start.toISOString(), date_to: end.toISOString() }
    if (
      period.value === 'custom' &&
      (!dates.date_from || !dates.date_to || dates.date_from >= dates.date_to)
    ) {
      error.value = 'Choose a custom start and end, with the start before the end.'
      return
    }
    submitted.value = { ...draft, q: draft.q?.trim(), ...dates }
    index.value = 0
    cursors.value = [undefined]
    void load()
  }
  function clear() {
    // Clear every identity and domain filter together; keep the documented 30-day window.
    for (const key of Object.keys(draft)) delete draft[key as keyof AuditSearch]
    draft.q = ''
    period.value = '30'
    customFrom.value = ''
    customTo.value = ''
    apply()
  }
  function navigate(direction: 'next' | 'previous') {
    // Previous pages reuse stored cursors from the same immutable insertion ceiling.
    if (loading.value || !page.value) return
    if (direction === 'next' && page.value.next_cursor) {
      index.value++
      cursors.value[index.value] = page.value.next_cursor
    } else if (direction === 'previous' && index.value > 0) index.value--
    else return
    void load(index.value === 0 ? page.value.snapshot : cursors.value[index.value])
  }
  async function download(format: 'csv' | 'json') {
    // Export only the active submitted search, including its server snapshot.
    if (!page.value || loading.value || exporting.value) return
    exporting.value = true
    exportError.value = ''
    notice.value = ''
    try {
      await exportAudit(submitted.value, page.value.snapshot, format)
      notice.value = 'Audit export downloaded.'
    } catch (caught) {
      exportError.value = caught instanceof Error ? caught.message : 'Audit export failed.'
    } finally {
      exporting.value = false
    }
  }
  onMounted(() => {
    // Relative freshness advances without changing the signed investigation snapshot.
    clock = setInterval(() => {
      now.value = Date.now()
    }, 60000)
    // Discovery failure is recoverable and never prevents querying retained events.
    void getAuditSubjects(discovery.signal)
      .then((values) => {
        subjects.value = values
      })
      .catch(() => {
        notice.value = 'Subject options could not be loaded. Reopen the explorer to retry.'
      })
    void getAuditDomainOptions(discovery.signal)
      .then((values) => {
        if (discovery.signal.aborted) return
        const domainIds = new Set(values.domains.map((domain) => domain.id))
        domainOptions.value = values.domains.map((domain) => ({
          value: domain.id,
          label: `${domain.name} (#${domain.id})`,
          // Bounded suggestions do not imply that an omitted ancestor has been deleted.
          parentValue: domainIds.has(domain.parent_domain_id ?? -1)
            ? domain.parent_domain_id
            : null,
        }))
        applicationDomainOptions.value = values.applications.map((domain) => ({
          value: domain.id,
          label: `${domain.name} (#${domain.id})`,
        }))
      })
      .catch(() => {
        notice.value = 'Domain suggestions could not be loaded. Use exact IDs under More filters.'
      })
    apply()
  })
  onBeforeUnmount(() => {
    // Leaving Settings prevents late requests from reviving a private investigation.
    generation++
    clearInterval(clock)
    controller?.abort()
    discovery.abort()
  })
  return {
    draft,
    now,
    period,
    customFrom,
    customTo,
    subjects,
    domainOptions,
    applicationDomainOptions,
    page,
    submitted,
    loading,
    error,
    exporting,
    exportError,
    notice,
    view,
    expanded,
    index,
    canPrevious,
    apply,
    clear,
    navigate,
    download,
    retry: () => load(cursors.value[index.value]),
  }
}
