<script setup lang="ts">
import { useUnsavedChanges } from '../../composables/useUnsavedChanges';
import { computed, nextTick, onMounted, ref, useId } from 'vue';
import { ApiError } from '../../services/auth';
import { MAX_COMMENT_LENGTH, validCommentBody } from '../../services/commentsApi';
import InitialsAvatar from '../shared/InitialsAvatar.vue';
const props = defineProps<{
  mode: 'create' | 'reply' | 'edit';
  viewerName: string;
  replyTo?: string;
  initialBody?: string;
  placeholder?: string;
  submit: (body: string) => Promise<void>;
  reload?: () => Promise<void>;
}>();
const emit = defineEmits<{ cancel: []; saved: [] }>();
const body = ref(props.initialBody ?? '');
const busy = ref(false);
const error = ref('');
const conflict = ref(false);
const textarea = ref<HTMLTextAreaElement | null>(null);
const id = useId();
const length = computed(() => Array.from(body.value).length);
const valid = computed(() => validCommentBody(body.value));
const label = computed(() =>
  props.mode === 'reply'
    ? `Reply to ${props.replyTo}`
    : props.mode === 'edit'
      ? 'Edit comment'
      : 'Add a new comment',
);
const action = computed(() =>
  props.mode === 'create' ? 'Post comment' : props.mode === 'reply' ? 'Post reply' : 'Save changes',
);
async function save() {
  // Keep the draft intact through validation, permission changes, conflicts and network errors.
  if (busy.value || !valid.value) return;
  busy.value = true;
  error.value = '';
  conflict.value = false;
  try {
    await props.submit(body.value.trim());
    draftGuard.markSaved();
    emit('saved');
  } catch (caught) {
    conflict.value = caught instanceof ApiError && [409, 412].includes(caught.status);
    error.value = `${caught instanceof Error ? caught.message : 'Unable to save this comment.'} Your draft is kept.`;
  } finally {
    busy.value = false;
  }
}
async function reloadSaved() {
  // Choosing this recovery discards the draft only after the saved version loads successfully.
  if (!props.reload || busy.value) return;
  busy.value = true;
  try {
    await props.reload();
    draftGuard.markSaved();
    emit('cancel');
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : 'Unable to reload comment.';
  } finally {
    busy.value = false;
  }
}
onMounted(async () => {
  // Inline composers receive keyboard focus without moving readers into a modal.
  await nextTick();
  textarea.value?.focus();
});
// Comments remain local until a successful post, explicit discard or reviewed recovery.
const draftGuard = useUnsavedChanges(() => body.value, { busy: () => busy.value });
</script>
<template>
  <form class="comment-composer" :aria-busy="busy" @submit.prevent="save">
    <InitialsAvatar :name="viewerName" size="small" />
    <div class="comment-composer__fields">
      <label :for="id">{{ label }}</label>
      <textarea
        :id="id"
        ref="textarea"
        v-model="body"
        rows="3"
        :disabled="busy"
        :aria-describedby="`${id}-count`"
        :aria-invalid="(body.length > 0 && !valid) || undefined"
        :placeholder="placeholder ?? 'Share a question or observation...'"
      />
      <small
        :id="`${id}-count`"
        class="comment-character-count"
        :class="{ 'comment-character-count--invalid': length > MAX_COMMENT_LENGTH }"
        >{{ length }} / {{ MAX_COMMENT_LENGTH }}</small
      >
      <p v-if="body && !valid" class="comment-error" role="alert">
        Enter visible text of up to 5,000 characters without unsupported control characters.
      </p>
      <div v-if="error" class="comment-error" role="alert">
        {{ error }}
        <button
          v-if="conflict && reload"
          type="button"
          class="comment-link"
          :disabled="busy"
          @click="reloadSaved"
        >
          Discard draft and reload saved version
        </button>
      </div>
      <div class="comment-composer__actions">
        <button
          type="button"
          class="comment-button"
          :disabled="busy"
          @click="draftGuard.run(() => emit('cancel'))"
        >
          Cancel
        </button>
        <button
          type="submit"
          class="comment-button comment-button--primary"
          :disabled="busy || !valid"
        >
          {{ busy ? 'Saving…' : action }}
        </button>
      </div>
    </div>
  </form>
</template>
