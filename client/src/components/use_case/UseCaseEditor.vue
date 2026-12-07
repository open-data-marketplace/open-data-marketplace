<script setup lang="ts">
import { useContributionAccess } from '../../composables/useContributionAccess';
import ContributionNotice from '../shared/ContributionNotice.vue';
import EntityIcon from '../shared/EntityIcon.vue';
import { useUnsavedChanges } from '../../composables/useUnsavedChanges';
import { computed, ref, watch } from 'vue';
import { ApiError, getUserIdentities, type User, type UserIdentity } from '../../services/auth';
import type { Domain } from '../../services/domains';
import { listDomains } from '../../services/domains';
import {
  getEffectiveCapabilities,
  getEffectiveCapabilitiesForDomains,
} from '../../services/authorization';
import { createUseCase, getUseCase, updateUseCase } from '../../services/useCases';
import type { UseCase, UseCaseWrite } from '../../services/useCases';
import GlossaryEditorShell from '../business_glossary/GlossaryEditorShell.vue';
import GlossaryGuidanceCard from '../business_glossary/GlossaryGuidanceCard.vue';
import MarketplaceIcon from '../shared/MarketplaceIcon.vue';
import UseCaseForm from './UseCaseForm.vue';

const props = defineProps<{ currentUser: User; useCaseId?: number }>();
const emit = defineEmits<{ created: [id: number]; saved: []; cancel: [] }>();
const useCase = ref<UseCase | null>(null);
const emptyForm = (): UseCaseWrite => ({
  name: '',
  description: '',
  business_objective: '',
  type: 'offensive',
  use_case_owner_id: props.currentUser.id,
  domain_id: 0,
  status: 'proposed',
  strategic_importance: null,
  strategic_drivers: [],
  strategic_justification: null,
});
const form = ref<UseCaseWrite>(emptyForm());
const domains = ref<Domain[]>([]);
const editableDomainIds = ref(new Set<number>());
const users = ref<UserIdentity[]>([]);
const loading = ref(false);
const saving = ref(false);
const loadError = ref('');
const saveError = ref('');
const isEdit = computed(() => props.useCaseId !== undefined);
const editableDomains = computed(() =>
  domains.value.filter((domain) => editableDomainIds.value.has(domain.id)),
);
const canManage = ref(false);
const canEditOwner = ref(false);
const breadcrumbItems = computed(() => [
  { label: 'Home', href: '#discover' },
  { label: 'Use cases', href: '#use-cases' },
  ...(useCase.value ? [{ label: useCase.value.name, href: `#use-cases/${useCase.value.id}` }] : []),
  { label: isEdit.value ? 'Edit' : 'Create use case' },
]);

function formatDate(value: string) {
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? value
    : new Intl.DateTimeFormat('en-GB', { day: '2-digit', month: 'short', year: 'numeric' }).format(
        date,
      );
}

async function load() {
  useCase.value = null;
  saveError.value = '';
  loadError.value = '';
  loading.value = true;
  canManage.value = false;
  canEditOwner.value = false;
  editableDomainIds.value = new Set();
  try {
    const [record, loadedDomains, loadedUsers] = await Promise.all([
      props.useCaseId === undefined ? null : getUseCase(props.useCaseId),
      listDomains(),
      getUserIdentities([props.currentUser.id]),
    ]);
    domains.value = loadedDomains;
    users.value = loadedUsers;
    if (record?.use_case_owner_id && record?.use_case_owner_id !== props.currentUser.id) {
      users.value.push(...(await getUserIdentities([record?.use_case_owner_id])));
    }
    // Index domain metadata once while permissions arrive in bounded batches.
    const loadedDomainsById = new Map(loadedDomains.map((domain) => [domain.id, domain]));
    const domainCapabilities = await getEffectiveCapabilitiesForDomains(
      'use_case',
      loadedDomains.map((domain) => domain.id),
    ).then((result) =>
      result.items.map((item) => ({
        id: item.resource_id,
        domain: loadedDomainsById.get(item.resource_id)!,
        capabilities: item.capabilities,
      })),
    );
    editableDomainIds.value = new Set(
      domainCapabilities
        .filter(({ capabilities }) => capabilities.create === true)
        .map(({ id }) => id),
    );
    canEditOwner.value = domainCapabilities.some(
      ({ capabilities }) => capabilities.manage_ownership === true,
    );
    if (record) {
      useCase.value = record;
      const capabilities = await getEffectiveCapabilities('use_case', {
        resourceId: record.id,
      });
      canManage.value = capabilities.edit === true;
      canEditOwner.value = capabilities.manage_ownership === true;
      form.value = {
        name: record.name,
        description: record.description,
        business_objective: record.business_objective,
        type: record.type,
        use_case_owner_id: record.use_case_owner_id,
        domain_id: record.domain_id,
        status: record.status,
        strategic_importance: record.strategic_importance ?? null,
        strategic_drivers: [...(record.strategic_drivers ?? [])],
        strategic_justification: record.strategic_justification ?? null,
      };
    } else {
      form.value = emptyForm();
      canManage.value = editableDomainIds.value.size > 0;
    }
  } catch {
    loadError.value = 'Use case could not be loaded. Please try again.';
  } finally {
    loading.value = false;
  }
}

async function save() {
  if (!(await contributions.check())) return;
  if (saving.value || !canManage.value) return;
  const payload: UseCaseWrite = {
    ...form.value,
    name: form.value.name.trim(),
    description: form.value.description.trim(),
    business_objective: form.value.business_objective.trim(),
  };
  saving.value = true;
  saveError.value = '';
  try {
    if (props.useCaseId === undefined) {
      const created = await createUseCase(payload);
      draftGuard.markSaved();
      emit('created', created.id);
    } else {
      await updateUseCase(props.useCaseId, payload);
      draftGuard.markSaved();
      emit('saved');
    }
  } catch (caught) {
    // Preserve the complete draft and show actionable server validation without replacing existing retry copy.
    saveError.value =
      caught instanceof ApiError && caught.status === 422
        ? caught.message
        : isEdit.value
          ? 'Use case could not be saved. Please try again.'
          : 'Use case could not be created. Please try again.';
  } finally {
    saving.value = false;
  }
}

watch(() => props.useCaseId, load, { immediate: true });
// Only confirmed saves or explicit discards advance the clean baseline.
const draftGuard = useUnsavedChanges(() => form.value, {
  ready: () => !loading.value,
  busy: () => saving.value,
});
// Refresh contribution rights independently so open authoring values remain intact.
const contributions = useContributionAccess('use_case', () => ({
  resourceId: props.useCaseId,
  domainId: form.value.domain_id || undefined,
}));
</script>

<template>
  <GlossaryEditorShell
    hero-family="use-case"
    composition-pattern="collection"
    :eyebrow="isEdit ? 'Edit use case' : 'Use case'"
    :title="isEdit ? (useCase?.name ?? 'Use case') : 'Create a use case'"
    :description="
      isEdit
        ? 'Update the details, ownership and relationships of this use case.'
        : 'Describe how data is used to solve a business challenge and create value.'
    "
    title-id="use-case-editor-title"
    :breadcrumb-items="breadcrumbItems"
    sidebar-label="Use case information and guidance"
  >
    <template #leading>
      <EntityIcon class="use-case-icon" entity-type="use_case" size="lg" variant="soft" />
    </template>

    <ContributionNotice :message="contributions.message.value" />
    <div v-if="loading" class="use-case-state" role="status">Loading use case...</div>
    <div v-else-if="loadError" class="use-case-state use-case-state--error">
      <p role="alert">
        {{ loadError }}
      </p>
      <button class="secondary-button" type="button" @click="load">Retry</button>
    </div>
    <div v-else-if="!canManage" class="use-case-state use-case-state--error">
      <p role="alert">
        An administrator or a user with a responsibility in this domain can
        {{ isEdit ? 'edit' : 'create' }} use cases.
      </p>
      <button class="secondary-button" type="button" @click="draftGuard.run(() => emit('cancel'))">
        Back to use cases
      </button>
    </div>
    <UseCaseForm
      v-else
      v-model="form"
      :domains="editableDomains"
      :users="users"
      :can-edit-owner="canEditOwner"
      :mode="isEdit ? 'edit' : 'create'"
      :saving="saving"
      :submission-disabled="!contributions.allowed.value"
      :error="saveError"
      @submit="save"
      @cancel="draftGuard.run(() => emit('cancel'))"
    />

    <template v-if="!loading && !loadError && canManage" #sidebar>
      <section
        v-if="useCase"
        class="use-case-card use-case-information"
        aria-labelledby="use-case-information-title"
      >
        <h2 id="use-case-information-title">Use case information</h2>
        <ul>
          <li>
            <MarketplaceIcon name="calendar" /><span>Created on</span
            ><strong>{{ formatDate(useCase.created_at) }}</strong>
          </li>
          <li>
            <MarketplaceIcon name="calendar" /><span>Last updated</span
            ><strong>{{ formatDate(useCase.updated_at) }}</strong>
          </li>
        </ul>
      </section>

      <GlossaryGuidanceCard
        title="From data to business value"
        description="Use cases show how data and data products are applied to solve business challenges and create measurable outcomes."
        link-label="Browse use cases"
        href="#use-cases"
      />

      <section
        v-if="!useCase"
        class="use-case-card use-case-tips"
        aria-labelledby="use-case-tips-title"
      >
        <h2 id="use-case-tips-title">A good use case</h2>
        <ul>
          <li><MarketplaceIcon name="check" />Starts with a clear business challenge</li>
          <li><MarketplaceIcon name="check" />Identifies the data being used</li>
          <li><MarketplaceIcon name="check" />Makes the intended business value clear</li>
        </ul>
      </section>
    </template>
  </GlossaryEditorShell>
</template>

<style scoped>
.use-case-icon {
  display: inline-grid;
  width: 92px;
  height: 92px;
  flex: 0 0 92px;
  place-items: center;
  border-radius: 15px;
  background: var(--bg-subtle);
  color: var(--link-color);
}
.use-case-icon :deep(.icon) {
  width: 38px;
  height: 38px;
}
.use-case-state {
  display: flex;
  min-height: 12rem;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: var(--space-3);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
  color: var(--fg-secondary);
  text-align: center;
}
.use-case-state p {
  margin: 0;
}
.use-case-state--error [role='alert'] {
  color: var(--status-danger);
}
.use-case-card {
  min-width: 0;
  padding: var(--space-5);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-card);
  background: var(--bg-surface);
}
.use-case-card h2 {
  margin: 0 0 var(--space-3);
  color: var(--fg-primary);
  font-size: var(--font-size-card-title);
  line-height: var(--line-height-heading);
  font-weight: var(--font-weight-card-title);
}
.use-case-card ul {
  display: grid;
  gap: var(--space-2);
  padding: 0;
  margin: 0;
  list-style: none;
}
.use-case-tips li {
  display: flex;
  min-height: 30px;
  align-items: center;
  gap: var(--space-2);
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.use-case-tips li :deep(.icon) {
  width: 17px;
  height: 17px;
  flex: 0 0 17px;
  color: var(--link-color);
}
.use-case-information li {
  display: grid;
  min-height: 36px;
  grid-template-columns: 36px minmax(0, 1fr) auto;
  align-items: center;
  gap: var(--space-2);
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.use-case-information li > :deep(.icon) {
  width: 18px;
  height: 18px;
  justify-self: center;
  color: var(--link-color);
}
.use-case-information li strong {
  color: var(--fg-primary);
  font-size: var(--font-size-caption);
  font-weight: var(--font-weight-semibold);
  text-align: right;
  white-space: nowrap;
}

@media (max-width: 700px) {
  .use-case-icon {
    width: 64px;
    height: 64px;
    flex-basis: 64px;
    border-radius: var(--radius-md);
  }
  .use-case-icon :deep(.icon) {
    width: 30px;
    height: 30px;
  }
  .use-case-card {
    padding: var(--space-4);
  }
}
</style>
