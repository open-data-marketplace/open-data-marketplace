import { computed, ref } from 'vue'

export type ThemePreference = 'light' | 'dark' | 'system'
export type ResolvedTheme = Exclude<ThemePreference, 'system'>

const appearance = ref<ThemePreference>('system')
const systemPrefersDark = ref(false)
const resolvedTheme = computed<ResolvedTheme>(() =>
  appearance.value === 'system' ? (systemPrefersDark.value ? 'dark' : 'light') : appearance.value,
)

let initialized = false
let mediaQuery: MediaQueryList | undefined

function applyTheme() {
  const root = document.documentElement
  root.dataset.theme = resolvedTheme.value
  root.dataset.themePreference = appearance.value
  root.style.colorScheme = resolvedTheme.value
}

export function initializeTheme() {
  if (initialized || typeof window === 'undefined') return
  initialized = true

  try {
    const savedAppearance = window.localStorage.getItem('marketplace-appearance')
    if (savedAppearance === 'light' || savedAppearance === 'dark' || savedAppearance === 'system') {
      appearance.value = savedAppearance
    }
  } catch {
    // Keep the in-memory preference when browser storage is unavailable.
  }

  if (typeof window.matchMedia === 'function') {
    mediaQuery = window.matchMedia('(prefers-color-scheme: dark)')
    systemPrefersDark.value = mediaQuery.matches
    mediaQuery.addEventListener('change', handleSystemThemeChange)
  }

  applyTheme()
}

function handleSystemThemeChange(event: MediaQueryListEvent) {
  systemPrefersDark.value = event.matches
  if (appearance.value === 'system') applyTheme()
}

function setAppearance(value: ThemePreference) {
  initializeTheme()
  appearance.value = value
  try {
    window.localStorage.setItem('marketplace-appearance', value)
  } catch {
    // Keep the in-memory preference when browser storage is unavailable.
  }
  applyTheme()
}

export function useTheme() {
  initializeTheme()
  return { appearance, resolvedTheme, setAppearance }
}
