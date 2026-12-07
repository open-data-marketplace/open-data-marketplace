import { readonly, ref } from 'vue'
import { request } from './auth'
import { anonymousVisitor, requestSignIn } from './accessState'

// Saved and detail controls share server-owned IDs; no browser-global favorite is claimed by an account.
const ids = ref<number[]>([])
const loading = ref(false)
const readError = ref('')
const pending = ref(new Set<number>())
let account: number | null = null
let generation = 0
let mutation = 0
let refresh: Promise<void> | undefined
const writes = new Map<number, Promise<boolean>>()
export const favoriteIds = readonly(ids)
export const favoritesLoading = readonly(loading)
export const favoritesReadError = readonly(readError)
export const favoritePending = readonly(pending)

export function setFavoritesAccount(userId: number | null) {
  // Logout and account switching invalidate data and delayed responses before another page renders.
  if (account === userId) return
  account = userId
  generation++
  ids.value = []
  pending.value = new Set()
  loading.value = false
  readError.value = ''
  refresh = undefined
  writes.clear()
}

export async function refreshFavorites() {
  // A failed read remains distinguishable from an empty collection and can be retried explicitly.
  if (!account || anonymousVisitor.value) return
  if (refresh) return refresh
  const current = generation,
    version = mutation
  loading.value = true
  readError.value = ''
  const operation = (async () => {
    try {
      const result = await request<number[]>('/me/favorites/data-products', 'GET')
      if (current === generation && version === mutation) ids.value = [...new Set(result)]
    } catch (error) {
      if (current === generation)
        readError.value = 'Saved products could not be loaded. Please retry.'
      throw error
    } finally {
      if (current === generation) {
        loading.value = false
        refresh = undefined
      }
    }
  })()
  refresh = operation
  return operation
}

export async function setDataProductFavorite(productId: number, favorite: boolean) {
  // Idempotent server writes are serialized per Product; UI changes only after successful persistence.
  if (anonymousVisitor.value || !account) {
    requestSignIn()
    return false
  }
  const existing = writes.get(productId)
  if (existing) return existing
  const current = generation
  const operation = (async () => {
    pending.value = new Set([...pending.value, productId])
    try {
      await request<void>(`/me/favorites/data-products/${productId}`, favorite ? 'PUT' : 'DELETE')
      if (current !== generation) return false
      mutation++
      ids.value = favorite
        ? [...new Set([...ids.value, productId])]
        : ids.value.filter((id) => id !== productId)
      return favorite
    } finally {
      if (current === generation) {
        pending.value = new Set([...pending.value].filter((id) => id !== productId))
        writes.delete(productId)
      }
    }
  })()
  writes.set(productId, operation)
  return operation
}
