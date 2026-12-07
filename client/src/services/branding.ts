import { computed, readonly, ref } from 'vue'
import { apiFetch, request } from './auth'
import type { BrandingAdmin } from './generated/branding_admin'
import type { BrandingPublic } from './generated/branding_public'
import type { BrandingUpdate } from './generated/branding_update'
import type { BrandingUpload } from './generated/branding_upload'
import type { BrandingValues } from './generated/branding_values'
import hero from '../assets/branding/heroes/hero-home-acme.webp'
import defaults from './generated/branding_defaults.json'

// Generated from the server profile; this snapshot is only an offline bootstrap fallback.
const active = ref<BrandingPublic>({ ...defaults, revision: 0 } as BrandingPublic)
export const branding = readonly(active)
// Keep the full Marketplace name in the sign-in masthead.
export const applicationDisplayName = computed(() =>
  active.value.application_name === defaults.application_name
    ? defaults.browser_title
    : active.value.application_name,
)
// A configured organization can qualify the default application name at sign-in.
export const applicationIdentityName = computed(() =>
  active.value.application_name === defaults.application_name &&
  active.value.organization_short_name !== defaults.organization_short_name
    ? `${active.value.organization_short_name} ${applicationDisplayName.value}`
    : applicationDisplayName.value,
)
// The default assistant can appear in any deployment without a named organization.
export const assistantDisplayName = computed(() =>
  active.value.organization_short_name === defaults.organization_short_name
    ? 'AI Assistant'
    : `${active.value.organization_short_name} AI Assistant`,
)
// Use the bundled ODM mark wherever the installation has no uploaded mark.
export const fallbackLogo = '/favicon.svg'
export type AssetKind = 'logo' | 'hero' | 'favicon'
export const themePresets = ['orange', 'blue', 'teal', 'purple', 'slate'] as const

export function assetUrl(id: string | null | undefined, kind: AssetKind, preview = false): string {
  // Every upload has an immutable opaque URL; previews remain administrator-only.
  if (id) return preview ? `/api/admin/branding/assets/${id}/preview` : `/api/branding/assets/${id}`
  if (kind === 'hero') return hero
  return fallbackLogo
}
export function applyBranding(value: BrandingPublic) {
  // Root attributes cover native dialogs and teleported menus as well as the application tree.
  active.value = value
  document.documentElement.dataset.brand = value.preset
  document.title = value.browser_title ?? ''
  let icon = document.querySelector<HTMLLinkElement>('link[rel="icon"]')
  if (!icon) {
    icon = document.createElement('link')
    icon.rel = 'icon'
    document.head.append(icon)
  }
  // Drop the bundled image type so uploaded favicons can use their own raster format.
  icon.removeAttribute('type')
  icon.href = assetUrl(value.favicon, 'favicon')
}
export async function refreshBranding() {
  // Branding outages preserve the last usable profile; localStorage never owns deployment configuration.
  try {
    const response = await fetch('/api/branding/public', {
      cache: 'no-store',
      signal: AbortSignal.timeout(5000),
    })
    if (response.ok) {
      const value: unknown = await response.json()
      // An unexpected proxy response must not erase the last usable installation identity.
      if (
        value &&
        typeof value === 'object' &&
        'schema_version' in value &&
        value.schema_version === 1 &&
        'preset' in value &&
        themePresets.includes(value.preset as (typeof themePresets)[number]) &&
        'browser_title' in value &&
        typeof value.browser_title === 'string' &&
        'revision' in value &&
        typeof value.revision === 'number' &&
        value.revision >= (active.value.revision ?? 0)
      ) {
        applyBranding(value as BrandingPublic)
      }
    }
  } catch {
    /* Keep the bundled profile or last successful configuration usable. */
  }
}
export const readBranding = () => request<BrandingAdmin>('/admin/branding', 'GET')
export const saveBranding = (value: BrandingUpdate) =>
  request<BrandingPublic>('/admin/branding', 'PUT', value)
export const discardUpload = (id: string) => request<void>(`/admin/branding/assets/${id}`, 'DELETE')
export async function uploadBranding(kind: AssetKind, file: File): Promise<BrandingUpload> {
  // Multipart transport reuses session and CSRF handling without trusting filename or MIME hints.
  const body = new FormData()
  body.append('file', file)
  const response = await apiFetch(`/admin/branding/assets/${kind}`, { method: 'POST', body })
  if (!response.ok) {
    const error = (await response.json()) as { detail?: unknown }
    throw new Error(
      typeof error.detail === 'string'
        ? error.detail
        : 'Image upload failed. Use PNG, JPEG or WebP up to 8 MiB.',
    )
  }
  return response.json() as Promise<BrandingUpload>
}
export function heroStyle(value: BrandingValues, preview = false) {
  // Uploaded artwork takes precedence over the shared bundled photograph.
  return {
    '--landing-hero-image': value.hero
      ? `url("${assetUrl(value.hero, 'hero', preview)}"), url("${hero}")`
      : `url("${hero}")`,
    backgroundPosition: `${value.focal_x}% ${value.focal_y}%`,
    '--branding-overlay': `color-mix(in srgb, var(--neutral-000) ${value.overlay ?? 0}%, transparent)`,
  }
}
