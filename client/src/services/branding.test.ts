import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  applicationIdentityName,
  applyBranding,
  assetUrl,
  branding,
  heroStyle,
  refreshBranding,
} from './branding'
import defaults from './generated/branding_defaults.json'
import type { BrandingPublic } from './generated/branding_public'

afterEach(() => {
  // Every test restores the bundled installation identity and network behavior.
  applyBranding({ ...defaults, revision: 0 } as BrandingPublic)
  vi.unstubAllGlobals()
})
describe('installation branding', () => {
  it('preserves the deployment baseline and scopes previews without changing the active profile', () => {
    expect(defaults.preset).toBe('blue')
    expect(defaults.organization_name).toBe('Your organization')
    expect(defaults.headline).toBe('Discover trusted data')
    expect(
      heroStyle({ ...defaults, focal_x: 20, focal_y: 70 } as BrandingPublic).backgroundPosition,
    ).toBe('20% 70%')
    // The configurable veil uses the hero's light surface to keep its dark headline readable.
    expect(heroStyle({ ...defaults, overlay: 80 } as BrandingPublic)['--branding-overlay']).toBe(
      'color-mix(in srgb, var(--neutral-000) 80%, transparent)',
    )
    expect(branding.value.preset).toBe('blue')
    expect(assetUrl('a'.repeat(32), 'logo', true)).toContain('/admin/branding/assets/')
  })
  it('uses the configured organization in the default application identity', () => {
    // The bundled identity stays neutral until an administrator selects an organization name.
    expect(applicationIdentityName.value).toBe('Open Data Marketplace')
    expect(assetUrl(null, 'logo')).toBe('/favicon.svg')
    expect(assetUrl(null, 'logo', true)).toBe('/favicon.svg')
    expect(assetUrl('a'.repeat(32), 'logo')).toBe(`/api/branding/assets/${'a'.repeat(32)}`)
    applyBranding({ ...defaults, organization_short_name: 'Acme', revision: 1 } as BrandingPublic)
    expect(applicationIdentityName.value).toBe('Acme Open Data Marketplace')
  })
  it('applies saved branding to the root, browser title and versioned favicon', () => {
    // Uploaded branding can use a different image format from the bundled SVG.
    applyBranding({ ...defaults, favicon: null, revision: 0 } as BrandingPublic)
    document.querySelector<HTMLLinkElement>('link[rel="icon"]')!.type = 'image/png'
    applyBranding({
      ...defaults,
      revision: 3,
      preset: 'teal',
      browser_title: 'Acme',
      favicon: 'a'.repeat(32),
    } as BrandingPublic)
    expect(document.documentElement.dataset.brand).toBe('teal')
    expect(document.title).toBe('Acme')
    expect(document.querySelector<HTMLLinkElement>('link[rel="icon"]')?.href).toContain(
      'a'.repeat(32),
    )
    expect(document.querySelector('link[rel="icon"]')?.hasAttribute('type')).toBe(false)
  })
  it('uses the ODM favicon by default and restores it when custom branding is cleared', () => {
    // Default installations and cleared uploads retain a recognizable ODM tab.
    applyBranding({ ...defaults, favicon: null, revision: 0 } as BrandingPublic)
    expect(assetUrl(null, 'favicon')).toBe('/favicon.svg')
    expect(document.querySelector('link[rel="icon"]')?.getAttribute('href')).toBe('/favicon.svg')
    applyBranding({ ...defaults, favicon: 'a'.repeat(32), revision: 1 } as BrandingPublic)
    applyBranding({ ...defaults, favicon: null, revision: 2 } as BrandingPublic)
    expect(document.querySelectorAll('link[rel="icon"]')).toHaveLength(1)
    expect(document.querySelector('link[rel="icon"]')?.getAttribute('href')).toBe('/favicon.svg')
  })
  it('does not replace a just-saved profile with an older in-flight bootstrap response', async () => {
    // Window focus revalidation can overlap Save; only the newest revision should reach the application.
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue({ ok: true, json: async () => ({ ...defaults, revision: 1 }) }),
    )
    applyBranding({ ...defaults, preset: 'teal', revision: 2 } as BrandingPublic)
    await refreshBranding()
    expect(branding.value.preset).toBe('teal')
    expect(branding.value.revision).toBe(2)
  })
  it('retains the last usable profile when revalidation fails', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new Error('offline')))
    applyBranding({ ...defaults, preset: 'blue', revision: 2 } as BrandingPublic)
    await refreshBranding()
    expect(branding.value.preset).toBe('blue')
  })
})
