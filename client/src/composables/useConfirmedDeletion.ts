import { confirmAction } from './useActionConfirmation'
import { computed, ref, shallowRef, type Ref } from 'vue'

export function useConfirmedDeletion<RecordType extends { id: number }>(
  records: Ref<RecordType[]>,
  deleteRecord: (id: number) => Promise<void>,
  label: (record: RecordType) => string,
  confirmation?: (record: RecordType) => string,
) {
  const deletingId = ref<number | null>(null)
  const deleteError = ref('')
  const deleteSuccess = ref('')
  const pendingRecord = shallowRef<RecordType | null>(null)
  const confirmationMessage = computed(() =>
    pendingRecord.value
      ? (confirmation?.(pendingRecord.value) ??
        `Delete ${label(pendingRecord.value)}? This cannot be undone.`)
      : '',
  )

  function request(record: RecordType) {
    if (deletingId.value !== null || pendingRecord.value) return
    deleteError.value = ''
    deleteSuccess.value = ''
    pendingRecord.value = record
  }

  function cancel() {
    if (deletingId.value !== null) return
    pendingRecord.value = null
    deleteError.value = ''
  }

  async function confirm() {
    const record = pendingRecord.value
    if (!record || deletingId.value !== null) return false

    deletingId.value = record.id
    deleteError.value = ''
    try {
      await deleteRecord(record.id)
      records.value = records.value.filter((existing) => existing.id !== record.id)
      deleteSuccess.value = `Deleted ${label(record)}.`
      return true
    } catch (caught) {
      deleteError.value = caught instanceof Error ? caught.message : 'Unable to delete this record.'
      return false
    } finally {
      deletingId.value = null
    }
  }

  async function remove(record: RecordType) {
    if (deletingId.value !== null || pendingRecord.value) return
    // Reserve the record before awaiting confirmation so a second click cannot create another decision.
    request(record)
    if (!(await confirmAction(confirmationMessage.value, 'Delete'))) {
      cancel()
      return
    }
    await confirm()
    pendingRecord.value = null
  }

  return {
    deletingId,
    deleteError,
    deleteSuccess,
    pendingRecord,
    confirmationMessage,
    remove,
    request,
    cancel,
    confirm,
  }
}
