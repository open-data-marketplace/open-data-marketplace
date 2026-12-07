import { afterEach, describe, expect, it, vi } from 'vitest'

describe('useTheme', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
    localStorage.removeItem('marketplace-appearance')
    delete document.documentElement.dataset.theme
    delete document.documentElement.dataset.themePreference
    document.documentElement.style.colorScheme = ''
    vi.resetModules()
  })

  it('loads a saved explicit preference regardless of the system theme', async () => {
    localStorage.setItem('marketplace-appearance', 'dark')
    vi.stubGlobal(
      'matchMedia',
      vi.fn(() => ({ matches: false, addEventListener: vi.fn() })),
    )
    vi.resetModules()
    const { useTheme } = await import('./useTheme')
    const { appearance, resolvedTheme } = useTheme()

    expect(appearance.value).toBe('dark')
    expect(resolvedTheme.value).toBe('dark')
    expect(document.documentElement.dataset.theme).toBe('dark')
  })

  it('persists appearance choices and follows system changes only in system mode', async () => {
    let systemChange: ((event: MediaQueryListEvent) => void) | undefined
    vi.stubGlobal(
      'matchMedia',
      vi.fn(() => ({
        matches: true,
        addEventListener: (_event: string, listener: (event: MediaQueryListEvent) => void) => {
          systemChange = listener
        },
      })),
    )
    vi.resetModules()
    const { useTheme } = await import('./useTheme')

    const { appearance, resolvedTheme, setAppearance } = useTheme()
    expect(appearance.value).toBe('system')
    expect(resolvedTheme.value).toBe('dark')
    expect(document.documentElement.dataset.theme).toBe('dark')

    setAppearance('dark')
    expect(localStorage.getItem('marketplace-appearance')).toBe('dark')
    expect(document.documentElement.dataset.theme).toBe('dark')
    systemChange?.({ matches: false } as MediaQueryListEvent)
    expect(document.documentElement.dataset.theme).toBe('dark')

    setAppearance('system')
    systemChange?.({ matches: false } as MediaQueryListEvent)
    expect(document.documentElement.dataset.theme).toBe('light')
  })
})
