<script setup lang="ts">
import { useContributionAccess } from '../../composables/useContributionAccess';
import { computed, ref, watch } from 'vue';
import type { User } from '../../services/auth';
import type { BusinessTerm } from '../../services/businessTerms';
import { getEffectiveCapabilitiesForResources } from '../../services/authorization';
import type { EffectiveCapabilities } from '../../services/generated/effective_capabilities';
import {
  linkDataProductBusinessTerm,
  listAvailableDataProductBusinessTerms,
  listDataProductBusinessTerms,
  restoreDataProductBusinessTerm,
  unlinkDataProductBusinessTerm,
  type DataProductBusinessTerm,
} from '../../services/dataProductBusinessTerms';

const props = defineProps<{ productId: number; currentUser?: User }>();
const links = ref<DataProductBusinessTerm[]>([]);
const businessTerms = ref<BusinessTerm[]>([]);
const termCapabilities = ref(new Map<number, EffectiveCapabilities>());
const selectedTermId = ref('');
const loading = ref(true);
const pending = ref(false);
const error = ref('');
const visibleTerms = computed(() =>
  businessTerms.value.filter(
    (term) =>
      term.published_revision_id !== null &&
      termCapabilities.value.get(term.id)?.manage_relationships === true,
  ),
);
const availableTerms = computed(() =>
  visibleTerms.value.filter(
    (term) => !links.value.some((link) => link.business_term_id === term.id),
  ),
);

async function load() {
  loading.value = true;
  error.value = '';
  try {
    const [loadedLinks, loadedTerms] = await Promise.all([
      listDataProductBusinessTerms(props.productId, true),
      // The server derives the eligible Term domain from this saved Product.
      props.currentUser
        ? listAvailableDataProductBusinessTerms(props.productId)
        : Promise.resolve([]),
    ]);
    const capabilities = await getEffectiveCapabilitiesForResources(
      'business_term',
      loadedTerms.map((term) => term.id),
    );
    links.value = loadedLinks;
    businessTerms.value = loadedTerms;
    termCapabilities.value = new Map(
      capabilities.items.map((item) => [item.resource_id, item.capabilities]),
    );
    if (!availableTerms.value.some((term) => String(term.id) === selectedTermId.value)) {
      selectedTermId.value = '';
    }
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : 'Business terms could not be loaded.';
  } finally {
    loading.value = false;
  }
}

async function proposeLink(termId: number) {
  if (!(await contributions.check())) return;
  if (pending.value) return;
  pending.value = true;
  error.value = '';
  try {
    await linkDataProductBusinessTerm(props.productId, termId);
    selectedTermId.value = '';
    await load();
  } catch (caught) {
    error.value =
      caught instanceof Error ? caught.message : 'The Business Term link could not be saved.';
  } finally {
    pending.value = false;
  }
}

async function removeLink(link: DataProductBusinessTerm) {
  if (!(await contributions.check())) return;
  if (pending.value) return;
  pending.value = true;
  error.value = '';
  try {
    await unlinkDataProductBusinessTerm(props.productId, link);
    await load();
  } catch (caught) {
    error.value =
      caught instanceof Error ? caught.message : 'The Business Term link could not be removed.';
  } finally {
    pending.value = false;
  }
}

async function restoreLink(link: DataProductBusinessTerm) {
  if (!(await contributions.check())) return;
  if (pending.value) return;
  pending.value = true;
  error.value = '';
  try {
    await restoreDataProductBusinessTerm(props.productId, link);
    await load();
  } catch (caught) {
    error.value =
      caught instanceof Error ? caught.message : 'The Business Term link could not be restored.';
  } finally {
    pending.value = false;
  }
}

watch(() => props.productId, load, { immediate: true });
const contributions = useContributionAccess(
  'data_product',
  () => ({ resourceId: props.productId }),
  'contribute',
);
</script>

<template>
  <section
    class="business-term-links"
    aria-labelledby="data-product-business-terms-heading"
    :aria-busy="loading"
  >
    <header class="business-term-links__header">
      <div>
        <h2 id="data-product-business-terms-heading">Business terms</h2>
        <p>Terms linked to this data product.</p>
      </div>
      <form
        v-if="visibleTerms.length"
        class="business-term-links__form"
        @submit.prevent="selectedTermId && proposeLink(Number(selectedTermId))"
      >
        <label for="business-term-choice">Link a business term</label>
        <div>
          <select id="business-term-choice" v-model="selectedTermId" :disabled="pending || loading">
            <option value="">Choose a term</option>
            <option v-for="term in availableTerms" :key="term.id" :value="String(term.id)">
              {{ term.name }}
            </option>
            <option
              v-for="link in links.filter(
                (item) =>
                  item.state === 'retired' &&
                  visibleTerms.some((term) => term.id === item.business_term_id),
              )"
              :key="`retired-${link.id}`"
              :value="String(link.business_term_id)"
            >
              {{ link.business_term_name }} (retired)
            </option>
          </select>
          <button
            class="button button-secondary"
            type="submit"
            :disabled="!selectedTermId || pending || loading"
          >
            Propose link
          </button>
        </div>
      </form>
    </header>

    <p v-if="error" class="business-term-links__error" role="alert">
      {{ error }}
    </p>
    <p v-else-if="loading" role="status">Loading business terms…</p>
    <p v-else-if="!links.length" class="business-term-links__empty">
      No business terms are linked yet.
    </p>
    <ul v-else class="business-term-links__list">
      <li v-for="link in links" :key="link.id">
        <div>
          <a :href="`#business-terms/${link.business_term_id}`">{{ link.business_term_name }}</a>
          <p>{{ link.business_term_definition }}</p>
          <span v-if="link.state === 'draft'" class="business-term-links__status">
            Proposed — publish the Business Term’s working revision to make this link visible.
          </span>
          <span v-else-if="link.state === 'retired'" class="business-term-links__status"
            >Retired</span
          >
          <span v-else-if="link.pending_retirement" class="business-term-links__status">
            Removal proposed — publish the Business Term’s working revision to remove this link.
          </span>
        </div>
        <button
          v-if="contributions.allowed.value && link.state === 'retired'"
          class="button button-secondary"
          type="button"
          :disabled="pending"
          @click="proposeLink(link.business_term_id)"
        >
          Propose link again
        </button>
        <button
          v-else-if="
            contributions.allowed.value && link.state === 'published' && link.pending_retirement
          "
          class="button button-secondary"
          type="button"
          :disabled="pending"
          @click="restoreLink(link)"
        >
          Cancel removal
        </button>
        <button
          v-else-if="contributions.allowed.value"
          class="button button-secondary"
          type="button"
          :disabled="pending"
          @click="removeLink(link)"
        >
          {{ link.state === 'draft' ? 'Remove proposal' : 'Propose removal' }}
        </button>
      </li>
    </ul>
    <p
      v-if="
        visibleTerms.length &&
        !availableTerms.length &&
        !links.some((link) => link.state === 'retired')
      "
      class="business-term-links__empty"
    >
      All business terms you manage are already linked to this data product.
    </p>
  </section>
</template>

<style scoped>
.business-term-links {
  display: grid;
  gap: var(--space-3);
}
.business-term-links__header {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  align-items: end;
  gap: var(--space-3);
}
.business-term-links h2 {
  margin: 0;
  color: var(--fg-heading);
  font-size: var(--font-size-card-title);
}
.business-term-links__header p,
.business-term-links__empty,
.business-term-links__list p {
  margin: var(--space-1) 0 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.business-term-links__form {
  display: grid;
  gap: var(--space-1);
}
.business-term-links__form label {
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.business-term-links__form > div {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
}
.business-term-links__form select {
  min-width: 14rem;
  min-height: 42px;
  padding-inline: var(--space-2);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-sm);
  background: var(--bg-surface);
  color: var(--fg-primary);
}
.business-term-links__list {
  display: grid;
  gap: var(--space-2);
  margin: 0;
  padding: 0;
  list-style: none;
}
.business-term-links__list li {
  display: flex;
  justify-content: space-between;
  align-items: start;
  gap: var(--space-3);
  padding: var(--space-3);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-sm);
}
.business-term-links__list a {
  color: var(--link-color);
  font-weight: 600;
  text-decoration: none;
}
.business-term-links__list a:hover {
  text-decoration: underline;
}
.business-term-links__status {
  display: block;
  margin-top: var(--space-1);
  color: var(--fg-muted);
  font-size: var(--font-size-caption);
}
.business-term-links__error {
  margin: 0;
  color: var(--status-danger);
  font-size: var(--font-size-small);
}
@media (max-width: 40rem) {
  .business-term-links__list li {
    flex-direction: column;
  }
  .business-term-links__form,
  .business-term-links__form > div,
  .business-term-links__form select {
    width: 100%;
  }
}
</style>
