<script setup lang="ts">
import { parseUtcTimestamp } from '../../utils/relativeDateTime';
import UserSelect from '../shared/UserSelect.vue';
import { computed, ref, watch } from 'vue';
import { ApiError, getUserIdentities, type UserIdentity } from '../../services/auth';
import { getAsset, updateAsset, type AssetDetail } from '../../services/assets';
import { type AppSelectOption } from '../shared/AppSelect.vue';
import UserLink from '../shared/UserLink.vue';

const props = defineProps<{ asset: AssetDetail; canManage: boolean }>();
const emit = defineEmits<{ saved: [asset: AssetDetail] }>();
const users = ref<UserIdentity[]>([]);
const loading = ref(false);
const saving = ref(false);
const loadError = ref('');
const saveError = ref('');
const success = ref('');
const ownerId = ref<number | null>(props.asset.data_owner_id ?? null);
const effective = computed(() => props.asset.ownership?.effective);
const conflicts = computed(() => props.asset.ownership?.conflicts ?? []);
const options = computed<AppSelectOption<number | null>[]>(() => {
  const result: AppSelectOption<number | null>[] = [
    { value: null, label: 'None — inherit from parent' },
    ...users.value.map((user) => ({
      value: user.id,
      label: [user.firstname, user.lastname].filter(Boolean).join(' ') || user.username,
      description: user.username,
      avatarName: [user.firstname, user.lastname].filter(Boolean).join(' ') || user.username,
    })),
  ];
  if (ownerId.value !== null && !users.value.some((user) => user.id === ownerId.value))
    result.push({ value: ownerId.value, label: `User ${ownerId.value}` });
  return result;
});

function ownerDate(value: string): string {
  return new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeZone: 'UTC' }).format(
    parseUtcTimestamp(value),
  );
}

async function loadOwners() {
  const assetId = props.asset.id;
  loading.value = true;
  loadError.value = '';
  try {
    const result = await getUserIdentities([ownerId.value]);
    if (assetId === props.asset.id) users.value = result;
  } catch {
    if (assetId === props.asset.id)
      loadError.value = 'Data owners could not be loaded. Please retry.';
  } finally {
    if (assetId === props.asset.id) loading.value = false;
  }
}

async function save() {
  const assetId = props.asset.id;
  saving.value = true;
  saveError.value = '';
  success.value = '';
  let persisted = false;
  try {
    await updateAsset(assetId, { data_owner_id: ownerId.value });
    persisted = true;
    // Read the effective assignment again: clearing restores current inheritance.
    const updated = await getAsset(assetId);
    if (assetId !== props.asset.id) return;
    emit('saved', updated);
    success.value = 'Data ownership saved.';
  } catch (error) {
    if (assetId === props.asset.id)
      saveError.value = persisted
        ? 'Ownership was saved, but the updated details could not be loaded. Save again to retry.'
        : error instanceof ApiError
          ? error.message
          : 'Data ownership could not be saved. Please try again.';
  } finally {
    if (assetId === props.asset.id) saving.value = false;
  }
}

watch(
  [() => props.asset.id, () => props.canManage],
  () => {
    ownerId.value = props.asset.data_owner_id ?? null;
    saveError.value = '';
    success.value = '';
    if (props.canManage) void loadOwners();
  },
  { immediate: true },
);
</script>

<template>
  <div class="asset-ownership">
    <header>
      <h2>Data Owner</h2>
      <p>
        Accountable for the quality, definition, security, and compliant use of this data asset.
      </p>
    </header>
    <template v-if="effective">
      <dl class="asset-ownership__details">
        <div>
          <dt>Data Owner</dt>
          <dd>
            <UserLink
              :user-id="effective.owner.id"
              :display-name="
                [effective.owner.firstname, effective.owner.lastname].filter(Boolean).join(' ') ||
                effective.owner.username
              "
            />
          </dd>
        </div>
        <div>
          <dt>Owner since</dt>
          <dd>{{ ownerDate(effective.owner_since) }}</dd>
        </div>
      </dl>
      <p v-if="effective.asset_id !== asset.id">
        Inherited from
        <a v-if="effective.asset_id" :href="`#assets/${effective.asset_id}`">{{
          effective.asset_name
        }}</a>
        <span v-else>another asset</span>.
      </p>
      <p v-else>Assigned directly to this data asset.</p>
    </template>
    <div v-else-if="conflicts.length" role="alert">
      <p>
        Ownership conflict: equally near ancestors have different Data Owners. Assign an owner to
        this asset or update the ancestors.
      </p>
      <ul>
        <li
          v-for="(assignment, index) in conflicts"
          :key="`${assignment.asset_id ?? 'private'}-${index}`"
        >
          <a v-if="assignment.asset_id" :href="`#assets/${assignment.asset_id}`">{{
            assignment.asset_name
          }}</a>
          <span v-else>Another asset</span>:
          <UserLink
            :user-id="assignment.owner.id"
            :display-name="
              [assignment.owner.firstname, assignment.owner.lastname].filter(Boolean).join(' ') ||
              assignment.owner.username
            "
          />
        </li>
      </ul>
    </div>
    <p v-else>No Data Owner is assigned to this asset or its ancestors.</p>
    <form v-if="canManage" class="asset-ownership__form" @submit.prevent="save">
      <UserSelect
        id="asset-data-owner"
        v-model="ownerId"
        label="Data Owner (optional)"
        :options="options"
        searchable
        :disabled="loading || saving || !!loadError"
        helper-text="Choose an existing user. None removes the direct assignment and restores inheritance. Descendants keep their own overrides."
      />
      <p v-if="loading" role="status">Loading data owners…</p>
      <p v-if="loadError" class="glossary-edit-error" role="alert">
        {{ loadError }} <button type="button" @click="loadOwners">Retry</button>
      </p>
      <p v-if="saveError" class="glossary-edit-error" role="alert">{{ saveError }}</p>
      <p v-if="success" role="status">{{ success }}</p>
      <div class="glossary-form-actions">
        <button class="save-button" type="submit" :disabled="loading || saving || !!loadError">
          {{ saving ? 'Saving…' : 'Save ownership' }}
        </button>
      </div>
    </form>
  </div>
</template>

<style scoped src="../shared/editor-form.css"></style>
<style scoped>
.asset-ownership {
  display: grid;
  gap: var(--space-4);
}
.asset-ownership h2,
.asset-ownership p {
  margin: 0;
}
.asset-ownership p,
.asset-ownership dt {
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
}
.asset-ownership header p {
  margin-top: var(--space-2);
}
.asset-ownership__details {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-4) var(--space-6);
  margin: 0;
}
.asset-ownership dd {
  margin: var(--space-1) 0 0;
  overflow-wrap: anywhere;
}
.asset-ownership__form {
  padding-top: var(--space-4);
  border-top: var(--border-width) solid var(--border-default);
}
.asset-ownership .glossary-edit-error {
  color: var(--status-danger);
}
</style>
