<script setup lang="ts">
import { useProductReviewProgress } from '../../composables/useProductReviewProgress';
import { useContributionAccess } from '../../composables/useContributionAccess';
import ContributionNotice from '../shared/ContributionNotice.vue';
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue';
import MarketplaceDialog from '../shared/MarketplaceDialog.vue';
import DataProductAssetsManager from './DataProductAssetsManager.vue';
import type { DataProduct } from '../../services/dataProducts';
import {
  getProductTableTypeId,
  listDataProductAssets,
  type AvailableDataProductAsset,
} from '../../services/dataProductAssets';
import { ApiError } from '../../services/auth';
import {
  createUiMajorProposal,
  publishUiPublication,
  validateUiPublication,
  type ProductPublicationDetail,
  type PublicationValidation,
  type UiPublicationRequest,
} from '../../services/dataProductPublications';

const reviewProgress = useProductReviewProgress();
const props = defineProps<{
  product: DataProduct;
  details: ProductPublicationDetail;
  newMajor?: boolean;
  initialName?: string;
  initialPurpose?: string;
  initialAssetId?: number;
  initialAssetIds?: number[];
  initialMotivation?: string;
  initialAssets?: AvailableDataProductAsset[];
}>();
const emit = defineEmits<{ close: []; published: []; proposed: [id: number] }>();
function nextRevision(): string {
  // Metadata corrections use a patch; an additional output requires the next minor release.
  const current = props.details.current_release?.version;
  if (!current) return `${props.product.major_version}.0.0`;
  const [major, minor, patch] = current.split('.').map(Number);
  return props.initialAssetId || props.initialAssetIds?.length
    ? `${major}.${minor + 1}.0`
    : `${major}.${minor}.${patch + 1}`;
}
const form = reactive({
  version: props.newMajor ? props.details.next_major.version : nextRevision(),
  name: props.initialName ?? props.product.name,
  purpose: props.initialPurpose ?? props.product.definition,
  assets: [] as number[],
  motivation: props.initialMotivation ?? '',
});
const preview = ref<PublicationValidation | null>(null);
const loading = ref(true);
const assetsLoaded = ref(false);
const busy = ref(false);
const error = ref('');
const confirmed = ref(false);
let generation = 0;
const canApply = computed(
  () =>
    !!preview.value?.valid &&
    !!preview.value.expected_revision &&
    !busy.value &&
    confirmed.value &&
    (props.newMajor || preview.value.ready_to_publish),
);

async function loadAssets() {
  const current = ++generation;
  loading.value = true;
  assetsLoaded.value = false;
  error.value = '';
  try {
    const tableTypeId = props.newMajor ? await getProductTableTypeId() : undefined;
    const selected: number[] = [];
    let offset = 0;
    while (true) {
      const page = await listDataProductAssets(props.product.id, { offset, limit: 100 });
      if (current !== generation) return;
      // A new major can reuse tables. Other existing outputs stay with the predecessor.
      selected.push(
        ...page.items
          .filter((item) => !props.newMajor || item.asset.asset_type_id === tableTypeId)
          .map((item) => item.asset.id),
      );
      offset += page.items.length;
      if (offset >= page.total || !page.items.length) break;
    }
    // Carry the chosen addition into this proposal without mutating current live membership.
    if (props.initialAssetId && !selected.includes(props.initialAssetId))
      selected.push(props.initialAssetId);
    for (const id of props.initialAssetIds ?? []) {
      if (!selected.includes(id)) selected.push(id);
    }
    form.assets = selected;
    assetsLoaded.value = true;
  } catch {
    if (current === generation)
      error.value = 'Current output membership could not be loaded. Please retry.';
  } finally {
    if (current === generation) loading.value = false;
  }
}

function body(): UiPublicationRequest {
  return {
    version: form.version,
    name: form.name,
    purpose: form.purpose,
    ...(form.motivation.trim() ? { motivation: form.motivation.trim() } : {}),
    new_major: props.newMajor ?? false,
    exposed_asset_ids: form.assets,
    expected_current_version: props.details.current_release?.version ?? null,
  };
}

function failure(caught: unknown): string {
  if (!(caught instanceof ApiError)) return 'Publication could not be completed. Please retry.';
  const details = caught.detail;
  if (
    details &&
    typeof details === 'object' &&
    'issues' in details &&
    Array.isArray(details.issues)
  )
    return details.issues
      .map((issue: unknown) => {
        if (
          issue &&
          typeof issue === 'object' &&
          'message' in issue &&
          typeof issue.message === 'string'
        )
          return `${'path' in issue && typeof issue.path === 'string' ? `${issue.path}: ` : ''}${issue.message}`;
        return 'The declaration was rejected.';
      })
      .join(' ');
  return caught.message;
}

async function validate() {
  if (busy.value || loading.value) return;
  busy.value = true;
  preview.value = null;
  confirmed.value = false;
  error.value = '';
  try {
    preview.value = await validateUiPublication(props.product.id, body());
  } catch (caught) {
    error.value = failure(caught);
  } finally {
    busy.value = false;
  }
}

async function apply() {
  if (!(await contributions.check())) return;
  if (!canApply.value || !preview.value) return;
  busy.value = true;
  error.value = '';
  const request: UiPublicationRequest = {
    ...body(),
    expected_revision: preview.value.expected_revision,
    confirmed: true,
  };
  try {
    if (props.newMajor) {
      const proposal = await createUiMajorProposal(props.product.id, request);
      reviewProgress.trackProduct(proposal);
      emit('proposed', proposal.id);
    } else {
      const release = await publishUiPublication(props.product.id, request);
      reviewProgress.trackRelease(release);
      emit('published');
    }
  } catch (caught) {
    error.value = failure(caught);
    preview.value = null;
    confirmed.value = false;
  } finally {
    busy.value = false;
  }
}

watch(
  form,
  () => {
    preview.value = null;
    confirmed.value = false;
  },
  { deep: true },
);
onMounted(loadAssets);
onBeforeUnmount(() => {
  ++generation;
});
// Refresh contribution rights independently so open authoring values remain intact.
const contributions = useContributionAccess(
  'data_product',
  () => ({ resourceId: props.product.id }),
  'edit',
);
</script>

<template>
  <Teleport to="body">
    <MarketplaceDialog
      :title="newMajor ? 'Create new major version' : 'Publish a Data Product release'"
      :description="
        newMajor
          ? `Prepare an unpublished proposal in the existing family, with ${product.name} v${product.major_version} as its explicit predecessor.`
          : 'Validate changes against the current immutable release before publishing.'
      "
      wide
      :busy="busy"
      @close="$emit('close')"
    >
      <ContributionNotice :message="contributions.message.value" />
      <p v-if="newMajor">
        Predecessor:
        <a :href="`#products/${product.id}`">{{ product.name }} · v{{ product.major_version }}</a
        >. Existing consumers, contracts and sibling membership stay unchanged. Approval and
        certification are not copied.
      </p>
      <p v-else-if="!details.current_release">
        Publishing creates the formal ODPS declaration and an immutable release after validation.
      </p>
      <p v-else>
        Metadata-only changes require a patch; compatible additions require a minor; breaking
        changes require a separate major entry. The server enforces progression and compatibility.
      </p>
      <p v-if="loading" role="status">Loading explicit output membership…</p>
      <p v-if="error" role="alert">
        {{ error }}
        <button
          v-if="!loading && !assetsLoaded"
          class="text-link"
          type="button"
          @click="loadAssets"
        >
          Retry outputs
        </button>
      </p>
      <fieldset :disabled="busy || loading || !assetsLoaded" class="publication-form">
        <label
          >Semantic version<input
            v-model="form.version"
            required
            pattern="(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)"
            :readonly="newMajor"
            placeholder="MAJOR.MINOR.PATCH"
        /></label>
        <label>Product name<input v-model="form.name" required maxlength="255" /></label>
        <label>Purpose / description<textarea v-model="form.purpose" required rows="6" /></label>
        <label
          >Asset change motivation<textarea v-model="form.motivation" rows="3" maxlength="500" />
        </label>
        <DataProductAssetsManager
          v-if="assetsLoaded"
          :product-id="product.id"
          :domain-id="product.domain_id"
          v-model:selection="form.assets"
          :new-major="newMajor"
          :pending-assets="initialAssets"
          :motivation="form.motivation"
          @stage="(_assets, motivation) => (form.motivation = motivation)"
        />
        <button
          type="button"
          class="button button-secondary"
          :disabled="!form.version || !form.name || !form.purpose || !form.assets.length"
          @click="validate"
        >
          {{ busy ? 'Validating…' : 'Validate publication' }}
        </button>
      </fieldset>
      <section
        v-if="preview"
        class="publication-preview"
        aria-labelledby="publication-preview-heading"
      >
        <h3 id="publication-preview-heading">Publication preview</h3>
        <p>
          Requested v{{ preview.version }} · minimum change category:
          {{ preview.comparison?.minimum_version_category || 'No structural change recorded' }}
        </p>
        <dl>
          <div>
            <dt>Claim</dt>
            <dd>{{ preview.membership_changes.claim?.length ?? 0 }}</dd>
          </div>
          <div>
            <dt>Share within family</dt>
            <dd>{{ preview.membership_changes.share?.length ?? 0 }}</dd>
          </div>
          <div>
            <dt>Retain</dt>
            <dd>{{ preview.membership_changes.retain?.length ?? 0 }}</dd>
          </div>
          <div>
            <dt>Unlink from this major</dt>
            <dd>{{ preview.membership_changes.unlink?.length ?? 0 }}</dd>
          </div>
        </dl>
        <p v-if="preview.approval_requirements.owner_acknowledgement_required">
          The nominated owner must acknowledge ownership before publication.
        </p>
        <p v-if="newMajor">
          This action prepares a proposal only. The owner must accept ownership before its first
          publication.
        </p>
        <ul v-if="preview.warnings.length">
          <li v-for="(warning, index) in preview.warnings" :key="index">
            {{ warning.path }}: {{ warning.message }}
          </li>
        </ul>
        <ul v-if="preview.limitations.length">
          <li v-for="(limitation, index) in preview.limitations" :key="index">{{ limitation }}</li>
        </ul>
        <label class="publication-confirm"
          ><input v-model="confirmed" type="checkbox" :disabled="busy" />{{
            newMajor
              ? 'I confirm the family and explicit predecessor, and want to prepare an unpublished major proposal.'
              : 'I confirm this validated release and the changes to this major’s exposed outputs.'
          }}</label
        >
      </section>
      <template #footer
        ><button
          type="button"
          class="button button-secondary"
          :disabled="busy"
          @click="$emit('close')"
        >
          Cancel</button
        ><button
          type="button"
          class="button button-primary"
          :disabled="!canApply || !contributions.allowed.value"
          @click="apply"
        >
          {{
            busy ? 'Applying…' : newMajor ? 'Prepare major proposal' : 'Publish validated release'
          }}
        </button></template
      >
    </MarketplaceDialog>
  </Teleport>
</template>

<style scoped>
.publication-form {
  display: grid;
  gap: var(--space-3);
  margin: 0;
  padding: 0;
  border: 0;
}
.publication-form > label {
  display: grid;
  gap: var(--space-1);
  color: var(--fg-primary);
  font-size: var(--font-size-caption);
}
.publication-form input,
.publication-form textarea {
  min-width: 0;
  padding: var(--space-2);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  color: var(--fg-primary);
  font: inherit;
}
.publication-preview {
  padding: var(--space-3);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
}
.publication-preview h3 {
  margin: 0;
  color: var(--fg-heading);
  font-size: var(--font-size-card-title);
}
.publication-preview dl {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-4);
}
.publication-preview dt {
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.publication-preview dd {
  margin: var(--space-1) 0 0;
  font-weight: var(--font-weight-semibold);
}
.publication-confirm {
  display: flex;
  align-items: start;
  gap: var(--space-2);
}
</style>
