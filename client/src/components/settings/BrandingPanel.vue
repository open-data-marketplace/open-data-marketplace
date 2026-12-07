<script setup lang="ts">
import '../../styles/branding-presets.css';
import { computed, nextTick, onMounted, ref, watch } from 'vue';
import BrandingAssetRow from './BrandingAssetRow.vue';
import MarketplacePageNavigation from '../shared/MarketplacePageNavigation.vue';
import { Palette } from '@lucide/vue';
import { useUnsavedChanges } from '../../composables/useUnsavedChanges';
import {
  applyBranding,
  assetUrl,
  discardUpload,
  heroStyle,
  readBranding,
  saveBranding,
  themePresets,
  uploadBranding,
  type AssetKind,
} from '../../services/branding';
import type { BrandingPublic } from '../../services/generated/branding_public';
import type { BrandingValues } from '../../services/generated/branding_values';

const emit = defineEmits<{ busy: [value: boolean] }>();
const draft = ref<BrandingPublic | null>(null);
const original = ref<BrandingPublic | null>(null);
const defaults = ref<BrandingValues | null>(null);
const loading = ref(true);
const busy = ref(false);
const error = ref('');
const message = ref('');
const tab = ref('Identity');
// All sections edit the same draft; switching tabs never discards pending branding changes.
const brandingTabs = [
  { id: 'branding-identity-tab', label: 'Identity', panelId: 'branding-identity-panel' },
  { id: 'branding-theme-tab', label: 'Theme', panelId: 'branding-theme-panel' },
  { id: 'branding-landing-tab', label: 'Landing page', panelId: 'branding-landing-panel' },
];
const activeBrandingTab = computed(
  () => brandingTabs.find((item) => item.label === tab.value) ?? brandingTabs[0],
);
function selectBrandingTab(id: string) {
  // Keep the established editor sections and shared draft behind standard navigation controls.
  const item = brandingTabs.find((item) => item.id === id);
  if (item) tab.value = item.label;
}
const editor = ref<HTMLFieldSetElement | null>(null);
watch(tab, async () => {
  // Each tab opens at its heading rather than retaining a previous form's scroll position.
  await nextTick();
  if (editor.value) editor.value.scrollTop = 0;
});
const mobile = ref(false);
const staged = new Set<string>();
const guard = useUnsavedChanges(() => draft.value, {
  ready: () => !loading.value,
  busy: () => busy.value,
});
watch(busy, (value) => emit('busy', value));
// Group the editable name fields separately from uploaded brand assets.
const identityFields = [
  ['organization_name', 'Organization full name'],
  ['organization_short_name', 'Organization short name'],
  ['application_name', 'Application name'],
  ['browser_title', 'Browser title'],
] as const;
const identityAssets = [
  ['logo', 'Main application logo'],
  ['favicon', 'Favicon'],
] as const;
// Image placement uses two focal coordinates and a bounded contrast overlay.
const imageControls = [
  ['focal_x', 'Horizontal focal position', 100],
  ['focal_y', 'Vertical focal position', 100],
  ['overlay', 'Overlay strength', 80],
] as const;

async function load() {
  // Read the current revision and deployment baseline together before allowing edits.
  loading.value = true;
  error.value = '';
  try {
    const result = await readBranding();
    defaults.value = result.defaults;
    draft.value = structuredClone(result.current);
    original.value = structuredClone(result.current);
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : 'Branding could not be loaded.';
  } finally {
    loading.value = false;
    guard.markSaved();
  }
}
onMounted(() => void load());
async function cleanup() {
  // Remove only uploads created by this editor; server-side expiry covers abandoned browser sessions.
  await Promise.all([...staged].map((id) => discardUpload(id).catch(() => undefined)));
  staged.clear();
}
function discard() {
  // Discard restores the loaded revision and never writes global configuration.
  draft.value = original.value
    ? (JSON.parse(JSON.stringify(original.value)) as BrandingPublic)
    : null;
  error.value = '';
  message.value = '';
  guard.markSaved();
  void cleanup();
}
function runLeave(action: () => void) {
  // Existing Settings navigation and Escape share the application's accessible discard decision.
  void guard.run(() => {
    void cleanup();
    action();
  });
}
defineExpose({ runLeave });
function restore(key: keyof BrandingValues) {
  // Restoring any original value remains a draft until the administrator saves.
  if (draft.value && defaults.value) Object.assign(draft.value, { [key]: defaults.value[key] });
}
function reset() {
  if (draft.value && defaults.value) {
    // Revision belongs to the edit session even when all values return to the deployment baseline.
    draft.value = { ...defaults.value, revision: draft.value.revision };
  }
}
async function upload(kind: AssetKind, event: Event) {
  // Vetted uploads are staged and previewed without activating the installation identity.
  const input = event.target as HTMLInputElement;
  const file = input.files?.[0];
  if (!file || !draft.value) return;
  busy.value = true;
  error.value = '';
  try {
    const result = await uploadBranding(kind, file);
    staged.add(result.id);
    draft.value[kind] = result.id;
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : 'Upload failed.';
  } finally {
    busy.value = false;
    input.value = '';
  }
}
async function save() {
  if (!draft.value || busy.value) return;
  busy.value = true;
  error.value = '';
  message.value = '';
  try {
    // The server compares revisions before activating the entire profile atomically.
    const result = await saveBranding({ ...draft.value, revision: draft.value.revision ?? 0 });
    applyBranding(result);
    draft.value = structuredClone(result);
    original.value = structuredClone(result);
    guard.markSaved();
    message.value = 'Branding saved for everyone.';
    for (const kind of ['logo', 'hero', 'favicon'] as const)
      if (result[kind]) staged.delete(result[kind]);
    await cleanup();
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : 'Branding could not be saved.';
  } finally {
    busy.value = false;
  }
}
</script>

<template>
  <section class="branding-panel" aria-labelledby="branding-title" :aria-busy="loading || busy">
    <div class="branding-heading">
      <Palette aria-hidden="true" />
      <div>
        <h3 id="branding-title">Branding &amp; appearance</h3>
        <p>Customize your organization's identity and application theme.</p>
      </div>
    </div>
    <p v-if="loading" role="status">Loading branding…</p>
    <p v-if="error" class="settings-error" role="alert">
      {{ error }}
      <button type="button" class="text-link" @click="runLeave(() => void load())">
        Reload settings
      </button>
    </p>
    <p v-if="message" role="status">{{ message }}</p>
    <template v-if="draft">
      <MarketplacePageNavigation
        scope="section"
        mode="tabs"
        :items="brandingTabs"
        :active-id="activeBrandingTab.id"
        aria-label="Branding sections"
        @select="selectBrandingTab"
      />
      <form @submit.prevent="save">
        <fieldset ref="editor" :disabled="busy" class="branding-scroll">
          <div
            :id="activeBrandingTab.panelId"
            role="tabpanel"
            :aria-labelledby="activeBrandingTab.id"
          >
            <!-- Identity previews the browser tab alongside its editable names and assets. -->
            <div v-if="tab === 'Identity'" class="branding-columns">
              <section class="branding-group" aria-labelledby="branding-names-title">
                <h4 id="branding-names-title">Names</h4>
                <div v-for="[key, label] in identityFields" :key="key" class="branding-field">
                  <div class="branding-field-label">
                    <label :for="'branding-' + key">{{ label }}</label>
                    <button
                      type="button"
                      class="text-link"
                      :aria-label="'Restore original ' + label.toLowerCase()"
                      @click="restore(key)"
                    >
                      Restore
                    </button>
                  </div>
                  <input :id="'branding-' + key" v-model="draft[key]" required maxlength="160" />
                </div>
              </section>
              <section
                class="branding-group branding-column-end"
                aria-labelledby="branding-assets-title"
              >
                <div>
                  <h4 id="branding-assets-title">Brand assets</h4>
                  <p class="branding-hint">PNG, JPEG or WebP · up to 8 MiB per file.</p>
                  <BrandingAssetRow
                    v-for="[kind, label] in identityAssets"
                    :key="kind"
                    :kind="kind"
                    :label="label"
                    :asset-id="draft[kind]"
                    @upload="upload(kind, $event)"
                    @restore="restore(kind)"
                  />
                </div>
                <div class="branding-field">
                  <div class="branding-field-label">
                    <label for="branding-logo-alt">Logo alternative text</label>
                    <button
                      type="button"
                      class="text-link"
                      aria-label="Restore original logo alternative text"
                      @click="restore('logo_alt')"
                    >
                      Restore
                    </button>
                  </div>
                  <input id="branding-logo-alt" v-model="draft.logo_alt" required maxlength="160" />
                </div>
                <div class="branding-browser-preview">
                  <p class="branding-hint">Browser tab preview</p>
                  <div class="branding-browser-tab">
                    <img :src="assetUrl(draft.favicon, 'favicon', true)" alt="" />
                    <span>{{ draft.browser_title }}</span>
                  </div>
                </div>
              </section>
            </div>

            <!-- Preview the selected palette on controls while the saved app theme stays active. -->
            <div v-else-if="tab === 'Theme'" class="branding-group">
              <section class="branding-group" aria-labelledby="branding-theme-title">
                <div>
                  <h4 id="branding-theme-title">Application theme</h4>
                  <p class="branding-hint">Choose the primary color for your Marketplace.</p>
                </div>
                <div class="branding-themes">
                  <button
                    v-for="preset in themePresets"
                    :key="preset"
                    type="button"
                    :data-brand="preset"
                    :aria-pressed="draft.preset === preset"
                    @click="draft.preset = preset"
                  >
                    <span class="branding-swatch" aria-hidden="true" />{{ preset }}
                    <span v-if="draft.preset === preset" aria-hidden="true">✓</span>
                  </button>
                </div>
              </section>
              <section
                class="branding-component-preview branding-group"
                :data-brand="draft.preset"
                aria-labelledby="branding-components-title"
              >
                <h4 id="branding-components-title">Component preview</h4>
                <div class="branding-controls">
                  <button type="button" class="button button-primary">Primary action</button>
                  <button type="button" class="button button-secondary">Secondary</button>
                  <a href="#" @click.prevent>View details</a>
                  <label><input type="checkbox" checked /> Selected</label>
                  <label class="branding-preview-switch">
                    <input type="checkbox" role="switch" checked />
                    Enabled
                  </label>
                  <button type="button" class="button button-secondary branding-focus">
                    Focus state
                  </button>
                </div>
              </section>
            </div>

            <!-- Keep the hero text, image and placement controls beside the live page. -->
            <div v-else class="branding-columns">
              <section
                class="branding-group branding-hero-editor"
                aria-labelledby="branding-hero-title"
              >
                <h4 id="branding-hero-title">Hero content</h4>
                <div class="branding-field">
                  <div class="branding-field-label">
                    <label for="branding-headline">Hero headline</label>
                    <button
                      type="button"
                      class="text-link"
                      aria-label="Restore original headline"
                      @click="restore('headline')"
                    >
                      Restore
                    </button>
                  </div>
                  <input id="branding-headline" v-model="draft.headline" required maxlength="160" />
                </div>
                <div class="branding-field">
                  <div class="branding-field-label">
                    <label for="branding-introduction">Hero introduction</label>
                    <button
                      type="button"
                      class="text-link"
                      aria-label="Restore original introduction"
                      @click="restore('introduction')"
                    >
                      Restore
                    </button>
                  </div>
                  <textarea
                    id="branding-introduction"
                    v-model="draft.introduction"
                    rows="2"
                    maxlength="1000"
                  />
                </div>
                <div>
                  <BrandingAssetRow
                    kind="hero"
                    label="Hero image"
                    :asset-id="draft.hero"
                    @upload="upload('hero', $event)"
                    @restore="restore('hero')"
                  />
                  <p class="branding-hint">PNG, JPEG or WebP · up to 8 MiB.</p>
                </div>
                <div class="branding-ranges">
                  <div v-for="[key, label, max] in imageControls" :key="key" class="branding-range">
                    <label :for="'branding-' + key">{{ label }}</label>
                    <input
                      :id="'branding-' + key"
                      v-model.number="draft[key]"
                      type="range"
                      min="0"
                      :max="max"
                    />
                    <span aria-hidden="true">{{ draft[key] }}%</span>
                    <button
                      type="button"
                      class="text-link"
                      :aria-label="'Restore original ' + label.toLowerCase()"
                      @click="restore(key)"
                    >
                      Restore
                    </button>
                  </div>
                </div>
              </section>
              <aside
                class="branding-preview branding-column-end"
                aria-labelledby="branding-preview-title"
              >
                <div class="branding-preview-toolbar">
                  <h4 id="branding-preview-title">Live preview</h4>
                  <div class="branding-preview-modes" role="group" aria-label="Preview viewport">
                    <button
                      type="button"
                      class="button button-secondary"
                      :aria-pressed="!mobile"
                      @click="mobile = false"
                    >
                      Desktop
                    </button>
                    <button
                      type="button"
                      class="button button-secondary"
                      :aria-pressed="mobile"
                      @click="mobile = true"
                    >
                      Mobile
                    </button>
                  </div>
                </div>
                <div
                  class="branding-preview-page"
                  :class="{ 'branding-preview-page--mobile': mobile }"
                  :data-brand="draft.preset"
                >
                  <header>
                    <img :src="assetUrl(draft.logo, 'logo', true)" :alt="draft.logo_alt" />
                    <div>
                      <strong>{{ draft.application_name }}</strong>
                      <p>{{ draft.organization_name }}</p>
                    </div>
                  </header>
                  <section class="branding-preview-hero" :style="heroStyle(draft, true)">
                    <h5>{{ draft.headline }}</h5>
                    <p>{{ draft.introduction }}</p>
                    <button type="button" class="button button-primary">
                      Explore data products
                    </button>
                  </section>
                </div>
              </aside>
            </div>
          </div>
        </fieldset>
        <footer class="branding-footer">
          <button type="button" class="text-link" :disabled="busy" @click="reset">
            Reset to defaults</button
          ><span /><button
            type="button"
            class="button button-secondary"
            :disabled="busy || !guard.dirty.value"
            @click="discard"
          >
            Discard changes</button
          ><button
            type="submit"
            class="button button-primary"
            :disabled="busy || !guard.dirty.value"
          >
            {{ busy ? 'Saving…' : 'Save changes' }}
          </button>
        </footer>
      </form>
    </template>
  </section>
</template>

<style scoped>
/* Draft layout follows the existing Settings shell at desktop and stacked narrow widths. */
.branding-panel.settings-content {
  display: flex;
  flex-direction: column;
  min-width: 0;
  min-height: 0;
  overflow: hidden;
  gap: var(--space-2);
}
.branding-panel form {
  display: flex;
  flex-direction: column;
  flex: 1;
  min-height: 0;
  container-type: inline-size;
}
.branding-scroll {
  overflow-y: auto;
  flex: 1;
  min-width: 0;
  margin: 0;
  padding: var(--space-1);
  border: 0;
}
.branding-heading,
.branding-preview-toolbar,
.branding-preview-page header,
.branding-controls,
.branding-footer {
  display: flex;
  align-items: center;
  gap: var(--space-3);
}
.branding-heading h3,
.branding-heading p,
.branding-group h4,
.branding-preview h4 {
  margin: 0;
}
.branding-columns {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  align-items: start;
  gap: var(--space-4);
}
.branding-group,
.branding-preview {
  display: grid;
  min-width: 0;
  gap: var(--space-3);
}
.branding-column-end {
  padding-inline-start: var(--space-4);
  border-inline-start: var(--border-width) solid var(--border-default);
}
.branding-hint {
  margin: var(--space-1) 0 0;
  color: var(--fg-muted);
  font-size: var(--font-size-caption);
}
.branding-field {
  display: grid;
  gap: var(--space-1);
}
.branding-field-label {
  display: flex;
  gap: var(--space-2);
  align-items: baseline;
  justify-content: space-between;
  flex-wrap: wrap;
}
.branding-field-label label,
.branding-range label {
  font-size: var(--font-size-small);
  font-weight: var(--font-weight-medium);
}
.branding-field-label .text-link,
.branding-range .text-link {
  font-size: var(--font-size-caption);
}

/* Compact form fields retain the shared Settings focus treatment. */
.branding-field input:not([type='range']),
.branding-field textarea {
  width: 100%;
  min-height: var(--space-7);
  padding: var(--space-2) var(--space-3);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  color: var(--fg-primary);
  font-size: var(--font-size-control);
  transition: border-color var(--motion);
}
.branding-field input:not([type='range']):hover:not(:disabled),
.branding-field textarea:hover:not(:disabled) {
  border-color: var(--border-hover);
}
.branding-field input:not([type='range']):focus-visible,
.branding-field textarea:focus-visible {
  border-color: var(--focus-ring);
  outline: var(--border-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
.branding-field textarea {
  line-height: var(--line-height-body);
  resize: vertical;
}

/* Show browser-facing changes without updating the browser before Save. */
.branding-browser-preview {
  display: grid;
  justify-items: start;
  gap: var(--space-1);
}
.branding-browser-tab {
  display: flex;
  align-items: center;
  min-width: 0;
  max-width: 100%;
  gap: var(--space-2);
  padding: var(--space-2) var(--space-3);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-subtle);
  font-size: var(--font-size-small);
}
.branding-browser-tab img {
  flex: none;
  width: var(--space-4);
  height: var(--space-4);
  object-fit: contain;
}
.branding-browser-tab span {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

/* Presets expose selection independently of keyboard focus. */
.branding-themes {
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  gap: var(--space-2);
}
.branding-themes button {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  align-items: center;
  gap: var(--space-2);
  min-height: var(--space-8);
  padding: var(--space-2);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  color: var(--fg-primary);
  text-transform: capitalize;
}
.branding-themes button:hover:enabled {
  border-color: var(--border-hover);
}
.branding-themes button[aria-pressed='true'] {
  border-color: var(--action-bg);
  background: var(--bg-subtle);
}
.branding-themes button:focus-visible,
.branding-preview-modes button:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
.branding-swatch {
  width: var(--space-5);
  height: var(--space-5);
  background: var(--brand-orange);
  border-radius: var(--radius-pill);
}
.branding-component-preview {
  padding: var(--space-4);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
}
.branding-controls {
  flex-wrap: wrap;
}
.branding-controls a {
  color: var(--link-color);
}
.branding-controls input {
  accent-color: var(--action-bg);
}
.branding-preview-switch {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
}
.branding-preview-switch input {
  display: flex;
  align-items: center;
  width: var(--space-6);
  height: var(--space-4);
  margin: 0;
  padding: var(--space-1);
  appearance: none;
  border: var(--border-width) solid var(--border-hover);
  border-radius: var(--radius-pill);
  background: var(--bg-surface);
}
.branding-preview-switch input::before {
  width: var(--space-2);
  height: var(--space-2);
  border-radius: var(--radius-pill);
  background: var(--fg-muted);
  content: '';
}
.branding-preview-switch input:checked {
  justify-content: flex-end;
  border-color: var(--action-bg);
  background: var(--action-bg);
}
.branding-preview-switch input:checked::before {
  background: var(--action-text);
}
.branding-preview-switch input:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
.branding-focus {
  outline: var(--focus-width) solid var(--link-color);
  outline-offset: var(--focus-offset);
}

/* Align image adjustment values while keeping the controls reachable on narrow screens. */
.branding-hero-editor {
  gap: var(--space-2);
}
.branding-ranges {
  display: grid;
  gap: var(--space-1);
}
.branding-range {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(var(--space-7), 1fr) 4ch auto;
  align-items: center;
  gap: var(--space-1) var(--space-2);
}
.branding-range input {
  width: 100%;
  min-width: 0;
  margin: 0;
  accent-color: var(--action-bg);
}
.branding-range input:focus-visible {
  outline: var(--focus-width) solid var(--focus-ring);
  outline-offset: var(--focus-offset);
}
.branding-range span {
  text-align: end;
  font-size: var(--font-size-caption);
  font-variant-numeric: tabular-nums;
}
.branding-preview-toolbar {
  justify-content: space-between;
  flex-wrap: wrap;
}
.branding-preview-modes {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
}
.branding-preview-modes button {
  min-height: var(--space-6);
  padding: var(--space-1) var(--space-3);
}
.branding-preview-modes button[aria-pressed='true'] {
  background: var(--bg-subtle);
  border-color: var(--focus-ring);
}
.branding-preview-page {
  overflow: hidden;
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  width: 100%;
  margin-inline: auto;
}
.branding-preview-page--mobile {
  max-width: min(80%, var(--branding-mobile-preview-width));
}
.branding-preview-page header {
  padding: var(--space-3);
}
.branding-preview-page header img {
  width: var(--space-8);
  height: var(--space-8);
  object-fit: contain;
}
.branding-preview-page header div {
  min-width: 0;
  overflow-wrap: anywhere;
}
.branding-preview-page header p {
  margin: 0;
}
.branding-preview-hero {
  background-image:
    linear-gradient(var(--branding-overlay, transparent), var(--branding-overlay, transparent)),
    var(--landing-hero-overlay), var(--landing-hero-image);
  background-size: cover;
  min-height: var(--branding-preview-hero-height);
  padding: var(--space-5);
  color: var(--landing-hero-ink);
}
.branding-preview-hero h5 {
  margin: 0;
  color: inherit;
  font-size: var(--font-size-section-title);
  overflow-wrap: anywhere;
}
.branding-preview-hero p {
  margin: var(--space-2) 0 var(--space-3);
  color: inherit;
  overflow-wrap: anywhere;
}
.branding-footer {
  border-top: var(--border-width) solid var(--border-default);
  margin-top: var(--space-3);
  padding-top: var(--space-3);
  flex-wrap: wrap;
}
.branding-footer span {
  flex: 1;
}
/* Base the layout on the space remaining beside the Settings navigation. */
@container (width < 43rem) {
  .branding-columns {
    grid-template-columns: minmax(0, 1fr);
  }
  .branding-column-end {
    padding-block-start: var(--space-4);
    padding-inline-start: 0;
    border-block-start: var(--border-width) solid var(--border-default);
    border-inline-start: 0;
  }
}
@container (width < 30rem) {
  .branding-themes {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
  .branding-range {
    grid-template-columns: minmax(0, 1fr) 4ch auto;
  }
  .branding-range label {
    grid-column: 1 / -1;
  }
  .branding-footer span {
    display: none;
  }
  .branding-footer .text-link {
    flex-basis: 100%;
  }
  .branding-footer .button {
    flex: 1;
  }
}
</style>
