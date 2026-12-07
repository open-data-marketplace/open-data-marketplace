<script setup lang="ts">
import { ref, shallowRef } from 'vue';
import { ApiError } from '../../services/auth';
import {
  getAssetBusinessTermDomain,
  linkAssetBusinessTerm,
  listAssetBusinessTermGlossaries,
  listAssetBusinessTermLinks,
  searchAssetBusinessTerms,
  unlinkAssetBusinessTerm,
} from '../../services/assetBusinessTerms';
import type { AssetBusinessTermLink } from '../../services/generated/asset_business_term_link';
import type { Glossary } from '../../services/glossaries';
import AppSelect, { type AppSelectOption } from '../shared/AppSelect.vue';
import MarketplaceInformationCard from '../shared/MarketplaceInformationCard.vue';
import '../shared/editor-form.css';

const props = defineProps<{ assetId: number; disabled: boolean }>();
const glossaryId = ref<number | null>(null);
const termId = ref<number | null>(null);
const glossaries = shallowRef<Glossary[]>([]);
const ready = ref(false);
const loading = ref(false);
const saving = ref(false);
const unavailable = ref(false);
const loadError = ref('');
const saveError = ref('');
const notice = ref('');
const links = shallowRef<AssetBusinessTermLink[]>([]);
const linksLoading = ref(false);
const linksError = ref('');

// Load the current links even when the Asset is no longer eligible for new mappings.
async function loadLinks() {
  linksLoading.value = true;
  linksError.value = '';
  try {
    links.value = await listAssetBusinessTermLinks(props.assetId);
  } catch {
    linksError.value = 'Linked business terms could not be loaded.';
  } finally {
    linksLoading.value = false;
  }
}
void loadLinks();

// Resolve the Asset's domain before offering Glossaries, independently of the rest of the form.
async function loadGlossaries() {
  loading.value = true;
  loadError.value = '';
  try {
    const domainId = await getAssetBusinessTermDomain(props.assetId);
    unavailable.value = domainId === null;
    if (domainId !== null) glossaries.value = await listAssetBusinessTermGlossaries(domainId);
    ready.value = true;
  } catch {
    loadError.value = 'Glossaries could not be loaded. Please try again.';
  } finally {
    loading.value = false;
  }
}
void loadGlossaries();

// Changing the Glossary clears the previous Term so it cannot be submitted in the new scope.
function chooseGlossary(id: number | null) {
  glossaryId.value = id;
  termId.value = null;
  saveError.value = '';
}

// Only show terms in the selected Glossary, excluding links just created in this editor.
async function findTerms(query: string, signal?: AbortSignal): Promise<AppSelectOption<number>[]> {
  if (glossaryId.value === null) return [];
  const terms = await searchAssetBusinessTerms(glossaryId.value, query, signal);
  return terms
    .filter((term) => !links.value.some((link) => link.business_term_id === term.id))
    .map((term) => ({ value: term.id, label: term.name, description: term.definition_preview }));
}

// Each link is committed immediately and leaves the Asset's unsaved edits alone.
async function linkTerm() {
  if (props.disabled || saving.value || termId.value === null) return;
  const selectedId = termId.value;
  saving.value = true;
  saveError.value = '';
  notice.value = '';
  try {
    await linkAssetBusinessTerm(props.assetId, selectedId);
    termId.value = null;
    notice.value = 'Business term linked.';
    await loadLinks();
  } catch (error) {
    saveError.value =
      error instanceof ApiError && [403, 404, 409, 422].includes(error.status)
        ? error.message
        : 'Business term could not be linked. Please try again.';
  } finally {
    saving.value = false;
  }
}
// Unlinking commits immediately and preserves any pending Asset detail edits.
async function removeLink(link: AssetBusinessTermLink) {
  if (props.disabled || saving.value || !link.can_remove) return;
  saving.value = true;
  saveError.value = '';
  notice.value = '';
  try {
    await unlinkAssetBusinessTerm(props.assetId, link.business_term_id);
    links.value = links.value.filter((item) => item.business_term_id !== link.business_term_id);
    notice.value = 'Business term link removed.';
  } catch (error) {
    saveError.value =
      error instanceof ApiError && [403, 404, 409, 422].includes(error.status)
        ? error.message
        : 'Business term link could not be removed. Please try again.';
  } finally {
    saving.value = false;
  }
}
</script>

<template>
  <MarketplaceInformationCard class="asset-business-term-editor" title="Business term links">
    <p v-if="loading" role="status">Loading glossaries…</p>
    <template v-else-if="loadError">
      <p role="alert">{{ loadError }}</p>
      <button class="secondary-button" type="button" @click="loadGlossaries">
        Retry glossaries
      </button>
    </template>
    <p v-else-if="unavailable">
      This asset needs a Source system and a Data Domain to link business terms.
    </p>
    <form
      v-else-if="ready"
      aria-label="Link business term"
      :aria-busy="saving"
      @submit.prevent="linkTerm"
    >
      <p class="asset-business-term-editor__intro">
        Choose a glossary and a business term to link to this asset. The link is saved separately.
      </p>
      <div class="glossary-form-grid">
        <AppSelect
          id="asset-business-term-glossary"
          label="Glossary"
          :model-value="glossaryId"
          :options="glossaries.map((glossary) => ({ value: glossary.id, label: glossary.name }))"
          searchable
          placeholder="Choose a glossary"
          search-placeholder="Search glossaries…"
          empty-text="No matching glossaries in this Data Domain."
          :disabled="disabled || saving"
          @update:model-value="chooseGlossary"
        />
        <AppSelect
          id="asset-business-term"
          :key="glossaryId ?? undefined"
          v-model="termId"
          label="Business term"
          :options="[]"
          :remote-search="findTerms"
          searchable
          placeholder="Choose a business term"
          search-placeholder="Search business terms…"
          empty-text="No matching business terms you can link."
          :disabled="disabled || saving || glossaryId === null"
          @update:model-value="saveError = ''"
        />
      </div>
      <div class="asset-business-term-editor__actions">
        <button class="save-button" type="submit" :disabled="disabled || saving || termId === null">
          {{ saving ? 'Linking…' : 'Link business term' }}
        </button>
      </div>
    </form>

    <section class="asset-business-term-editor__links" aria-label="Linked business terms">
      <p v-if="linksLoading" role="status">Loading linked business terms…</p>
      <template v-else-if="linksError">
        <p role="alert">{{ linksError }}</p>
        <button class="secondary-button" type="button" @click="loadLinks">Retry links</button>
      </template>
      <ul v-else-if="links.length">
        <li v-for="link in links" :key="link.business_term_id">
          <a :href="`#business-terms/${link.business_term_id}`">{{ link.name }}</a>
          <button
            v-if="link.can_remove"
            class="secondary-button"
            type="button"
            :aria-label="`Remove link to ${link.name}`"
            :disabled="disabled || saving"
            @click="removeLink(link)"
          >
            Remove link
          </button>
        </li>
      </ul>
      <p v-else>No business terms linked.</p>
      <p v-if="saveError" class="glossary-form-message--error" role="alert">{{ saveError }}</p>
      <p v-else-if="notice" class="glossary-form-message" role="status">{{ notice }}</p>
    </section>
  </MarketplaceInformationCard>
</template>

<style scoped>
/* Match the compact spacing of the adjacent Logical representation card. */
.asset-business-term-editor__intro {
  margin: 0 0 var(--space-2);
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.asset-business-term-editor__actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-2);
  margin-top: var(--space-3);
}
.asset-business-term-editor__actions button {
  margin-inline-start: auto;
}
.asset-business-term-editor__links {
  margin-top: var(--space-3);
  padding-top: var(--space-3);
  border-top: var(--border-width) solid var(--border-subtle);
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.asset-business-term-editor__links ul {
  display: grid;
  gap: var(--space-2);
  margin: 0;
  padding: 0;
  list-style: none;
}
.asset-business-term-editor__links li {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
}
.asset-business-term-editor__links a {
  overflow-wrap: anywhere;
}
</style>
