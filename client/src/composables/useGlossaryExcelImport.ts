import { useContributionAccess } from './useContributionAccess'
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { getUserIdentities, type UserIdentity } from '../services/auth'
import {
  commitExcelImport,
  downloadGlossaryExcel,
  getExcelImport,
  getExcelImportOptions,
  GlossaryExcelError,
  patchExcelRow,
  stageGlossaryExcel,
  type CommitResult,
  type ExcelImportOptions,
  type ImportSnapshot,
  type RowPatch,
} from '../services/glossaryExcel'

export function useGlossaryExcelImport(
  glossaryId: number,
  completed: (result: CommitResult) => void,
) {
  // This dialog owns one reviewed session; closing it leaves only expiring server-side staging data.
  const step = ref(0)
  const file = ref<File | null>(null)
  const options = ref<ExcelImportOptions | null>(null)
  const current = ref<ImportSnapshot | null>(null)
  const result = ref<CommitResult | null>(null)
  const completedAt = ref<string | null>(null)
  const busy = ref(false)
  const downloading = ref(false)
  const error = ref('')
  const unavailable = ref(false)
  const owners = ref<UserIdentity[]>([])
  const controller = new AbortController()
  const session = computed(() => current.value?.session ?? null)
  // The staged workbook survives a restriction; only committing it becomes unavailable.
  const contributions = useContributionAccess(
    'glossary',
    () => ({ resourceId: glossaryId }),
    'edit',
  )
  const blocked = computed(
    () =>
      !contributions.allowed.value ||
      !session.value ||
      session.value.status !== 'ready' ||
      session.value.summary.invalid > 0 ||
      session.value.summary.conflict > 0 ||
      unavailable.value,
  )

  async function run(action: () => Promise<void>) {
    // Serialize writes and pagination so a late response cannot replace a newer reviewed session version.
    if (busy.value) return
    busy.value = true
    error.value = ''
    try {
      await action()
    } catch (failure) {
      if (!controller.signal.aborted) {
        error.value =
          failure instanceof Error ? failure.message : 'The import could not be completed.'
        if (failure instanceof GlossaryExcelError && [403, 404, 410].includes(failure.status))
          unavailable.value = true
      }
    } finally {
      busy.value = false
    }
  }

  async function accept(snapshot: ImportSnapshot) {
    // Resolve display names by persistent owner ID; matching and reassignment remain exclusively server-side.
    current.value = snapshot
    const ids = [
      ...new Set(snapshot.session.rows.flatMap((row) => (row.owner_id ? [row.owner_id] : []))),
    ]
    owners.value = await getUserIdentities(ids).catch(() => [])
  }

  async function loadOptions() {
    // Configuration failures are retryable and do not fall back to a guessed upload maximum.
    await run(async () => {
      options.value = await getExcelImportOptions(glossaryId, controller.signal)
      unavailable.value = false
    })
  }

  function chooseFile(selected: File | null) {
    // Browser checks provide immediate feedback; the backend still validates type, bytes, structure and every row.
    if (busy.value) return
    error.value = ''
    file.value = null
    if (!selected) return
    if (!selected.name.toLowerCase().endsWith('.xlsx')) {
      error.value = 'Choose an Excel .xlsx workbook.'
      return
    }
    if (!options.value) {
      error.value = 'Load the upload limits before selecting a workbook.'
      return
    }
    if (selected.size > options.value.max_upload_bytes) {
      error.value = 'This workbook exceeds the maximum upload size.'
      return
    }
    if (!selected.size) {
      error.value = 'This workbook is empty. Choose a valid .xlsx file.'
      return
    }
    file.value = selected
  }

  async function upload() {
    // Validation becomes the active step while the complete workbook uploads and stages without Term changes.
    if (!file.value || busy.value || !options.value || unavailable.value) return
    const selected = file.value
    step.value = 1
    await run(async () => {
      await accept(await stageGlossaryExcel(glossaryId, selected, controller.signal))
      unavailable.value = false
    })
    if (!session.value) step.value = 0
  }

  async function page(offset: number) {
    // Both validation and review browse the same complete staged proposal through server pagination.
    const item = session.value
    if (!item) return
    await run(async () => {
      await accept(await getExcelImport(glossaryId, item.id, offset, controller.signal))
    })
  }

  async function remediate(rowId: number, patch: RowPatch): Promise<boolean> {
    // A correction revalidates all dependent rows; stale previews must be refreshed before further edits.
    const item = current.value
    if (!item || unavailable.value || busy.value) return false
    let saved = false
    await run(async () => {
      try {
        await accept(
          await patchExcelRow(
            glossaryId,
            item.session.id,
            rowId,
            patch,
            item.etag,
            controller.signal,
          ),
        )
        saved = true
      } catch (failure) {
        if (failure instanceof GlossaryExcelError && failure.status === 412)
          await accept(await getExcelImport(glossaryId, item.session.id, 0, controller.signal))
        throw failure
      }
    })
    return saved
  }

  function finish(receipt: CommitResult, timestamp: string | null) {
    // Only a confirmed durable backend receipt can move the wizard to its success state.
    result.value = receipt
    completedAt.value = timestamp
    step.value = 3
    completed(receipt)
  }

  async function commit() {
    // The same server session makes retries safe after a lost response; never stage a replacement as a retry.
    const item = current.value
    if (!item || blocked.value || busy.value) return
    await run(async () => {
      try {
        if (!(await contributions.check())) {
          error.value = contributions.message.value
          return
        }
        const receipt = await commitExcelImport(
          glossaryId,
          item.session.id,
          item.etag,
          controller.signal,
        )
        const latest = await getExcelImport(
          glossaryId,
          item.session.id,
          0,
          controller.signal,
        ).catch(() => null)
        if (latest) await accept(latest)
        finish(receipt, latest?.session.committed_at ?? null)
      } catch (failure) {
        // A recovered committed result is success; otherwise force a fresh validation/review before retrying conflicts.
        const latest = await getExcelImport(
          glossaryId,
          item.session.id,
          0,
          controller.signal,
        ).catch(() => null)
        if (latest) {
          await accept(latest)
          if (latest.session.status === 'committed' && latest.session.commit_result) {
            finish(latest.session.commit_result, latest.session.committed_at)
            return
          }
          if (failure instanceof GlossaryExcelError && [409, 412].includes(failure.status))
            step.value = 1
        }
        throw failure
      }
    })
  }

  async function download(kind: 'template' | 'errors') {
    // Downloads have an independent guard and reuse the application's authenticated binary transport.
    if (downloading.value) return
    downloading.value = true
    error.value = ''
    try {
      await downloadGlossaryExcel(glossaryId, kind, session.value?.id)
    } catch (failure) {
      error.value = failure instanceof Error ? failure.message : 'Download failed. Please retry.'
    } finally {
      downloading.value = false
    }
  }

  function replace() {
    // A corrected workbook starts a separate review session; it never overwrites the previous uploaded evidence.
    if (busy.value) return
    current.value = null
    file.value = null
    step.value = 0
    unavailable.value = false
    error.value = ''
  }

  onMounted(loadOptions)
  onBeforeUnmount(() => controller.abort())
  return {
    step,
    file,
    options,
    session,
    result,
    completedAt,
    busy,
    downloading,
    error,
    unavailable,
    owners,
    blocked,
    loadOptions,
    chooseFile,
    upload,
    page,
    remediate,
    commit,
    download,
    replace,
  }
}
