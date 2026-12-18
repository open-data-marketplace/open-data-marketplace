<script setup lang="ts">
import { computed, inject, nextTick, ref } from 'vue';
import { Ellipsis, Reply } from '@lucide/vue';
import { commentsKey } from '../../composables/useComments';
import type { Comment } from '../../services/commentsApi';
import InitialsAvatar from '../shared/InitialsAvatar.vue';
import MarketplaceDialog from '../shared/MarketplaceDialog.vue';
import CommentComposer from './CommentComposer.vue';
const props = withDefaults(defineProps<{ comment: Comment; depth?: number }>(), { depth: 0 });
const context = inject(commentsKey);
if (!context) throw new Error('Comments must be rendered within their section');
const discussion = context;
const mode = ref<'reply' | 'edit' | null>(null);
const menu = ref<HTMLDetailsElement | null>(null);
const editAction = ref<HTMLButtonElement | null>(null);
const replyAction = ref<HTMLButtonElement | null>(null);
const deleting = ref(false);
const busy = ref(false);
const deletionError = ref('');
const reason = ref('');
const expanded = ref(false);
const article = ref<HTMLElement | null>(null);
const children = discussion.pageFor(props.comment.id);
// Normalize both principals without treating overlapping numeric IDs as shared ownership.
const authorName = computed(() => props.comment.author?.display_name ?? props.comment.author_name);
const isAgent = computed(
  () => props.comment.author?.type === 'agent' || props.comment.author_agent_id != null,
);
const fullDate = computed(() =>
  new Date(
    props.comment.created_at.endsWith('Z')
      ? props.comment.created_at
      : `${props.comment.created_at}Z`,
  ).toLocaleString(),
);
const relativeDate = computed(() => {
  // Relative labels stay compact while the semantic timestamp retains its full accessible date.
  const time = Date.parse(
    props.comment.created_at.endsWith('Z')
      ? props.comment.created_at
      : `${props.comment.created_at}Z`,
  );
  const minutes = Math.max(0, Math.floor((Date.now() - time) / 60000));
  if (minutes < 1) return 'Just now';
  if (minutes < 60) return `${minutes} ${minutes === 1 ? 'minute' : 'minutes'} ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours} ${hours === 1 ? 'hour' : 'hours'} ago`;
  const days = Math.floor(hours / 24);
  return `${days} ${days === 1 ? 'day' : 'days'} ago`;
});
async function closeComposer() {
  // Restore the keyboard position after cancelling or saving an inline editor.
  const previous = mode.value;
  mode.value = null;
  await nextTick();
  (previous === 'edit' ? editAction.value : replyAction.value)?.focus();
}
async function submit(body: string) {
  // The shared store preserves the surrounding thread when only this comment changes.
  if (mode.value === 'edit') await discussion.edit(props.comment, body);
  else {
    await discussion.post(body, props.comment);
    expanded.value = true;
  }
}
async function showReplies() {
  // Fetch only the next child page and keep already-expanded descendants mounted.
  expanded.value = true;
  await discussion.load(props.comment);
}
function closeMenu() {
  // Escape returns keyboard users to the visible disclosure rather than a hidden menu action.
  if (menu.value) menu.value.open = false;
  menu.value?.querySelector('summary')?.focus();
}
function requestDeletion() {
  // Close the action disclosure before opening the existing native confirmation shell.
  if (menu.value) menu.value.open = false;
  deletionError.value = '';
  reason.value = '';
  deleting.value = true;
}
async function cancelDeletion() {
  // Restore focus to the visible disclosure because its hidden Delete button cannot receive focus.
  deleting.value = false;
  await nextTick();
  menu.value?.querySelector('summary')?.focus();
}
async function confirmDeletion() {
  // Server moderation authority is checked again at save time, including revoked domain access.
  if (busy.value) return;
  busy.value = true;
  try {
    await discussion.moderate(props.comment, reason.value);
    deleting.value = false;
    mode.value = null;
    await nextTick();
    article.value?.focus();
  } catch (caught) {
    deletionError.value = caught instanceof Error ? caught.message : 'Unable to delete comment.';
  } finally {
    busy.value = false;
  }
}
</script>
<template>
  <article
    ref="article"
    tabindex="-1"
    class="comment-thread"
    :class="{ 'comment-thread--nested': depth > 0 && depth <= 3 }"
    :data-comment-id="comment.id"
    :aria-label="`Comment by ${authorName}`"
  >
    <div class="comment-item">
      <InitialsAvatar :name="authorName" size="small" />
      <div class="comment-item__content">
        <header class="comment-item__header">
          <strong>{{ authorName }}</strong>
          <span
            v-if="isAgent"
            class="comment-author-badge"
            title="Authored by an external AI agent; this does not verify the content."
            >AI Agent</span
          >
          <time
            :datetime="`${comment.created_at}${comment.created_at.endsWith('Z') ? '' : 'Z'}`"
            :title="fullDate"
            :aria-label="fullDate"
            >{{ relativeDate }}</time
          >
          <span v-if="comment.edited && !comment.deleted_at" class="comment-edited">(edited)</span>
          <details
            v-if="comment.can_delete && !comment.deleted_at && mode === null"
            ref="menu"
            class="comment-menu"
            @keydown.esc.prevent="closeMenu"
          >
            <summary :aria-label="`Actions for comment by ${authorName}`">
              <Ellipsis aria-hidden="true" />
            </summary>
            <button type="button" class="comment-menu__delete" @click="requestDeletion">
              Delete comment
            </button>
          </details>
        </header>
        <CommentComposer
          v-if="mode === 'edit' && !comment.deleted_at"
          mode="edit"
          :viewer-name="discussion.viewer.name"
          :initial-body="comment.body ?? ''"
          :submit="submit"
          :reload="() => discussion.reload(comment)"
          @cancel="closeComposer"
          @saved="closeComposer"
        />
        <template v-else>
          <p v-if="comment.deleted_at" class="comment-deleted">This comment was deleted.</p>
          <p v-else class="comment-body">{{ comment.body }}</p>
          <div v-if="!comment.deleted_at" class="comment-item__actions">
            <button
              v-if="comment.can_reply"
              ref="replyAction"
              :disabled="mode !== null"
              type="button"
              class="comment-link"
              @click="mode = 'reply'"
            >
              <Reply aria-hidden="true" /> Reply
            </button>
            <button
              v-if="comment.can_edit && !isAgent && comment.author_id === discussion.viewer.id"
              ref="editAction"
              :disabled="mode !== null"
              type="button"
              class="comment-link"
              @click="mode = 'edit'"
            >
              Edit
            </button>
          </div>
        </template>
      </div>
    </div>
    <CommentComposer
      v-if="mode === 'reply' && comment.can_reply"
      mode="reply"
      :viewer-name="discussion.viewer.name"
      :reply-to="authorName"
      :submit="submit"
      @cancel="closeComposer"
      @saved="closeComposer"
    />
    <div v-if="expanded" class="comment-children" :aria-label="`Replies to ${authorName}`">
      <CommentThread
        v-for="child in children.items"
        :key="child.id"
        :comment="child"
        :depth="depth + 1"
      />
    </div>
    <p v-if="children.error" class="comment-error" role="alert">
      {{ children.error }} <button class="comment-link" @click="showReplies">Retry replies</button>
    </p>
    <button
      v-if="
        comment.reply_count > 0 &&
        (children.loading || !expanded || children.loaded < children.total)
      "
      type="button"
      class="comment-link comment-view-replies"
      :disabled="children.loading"
      @click="showReplies"
    >
      {{
        children.loading
          ? 'Loading replies…'
          : expanded
            ? 'Load more replies'
            : `View ${comment.reply_count} ${comment.reply_count === 1 ? 'reply' : 'replies'}`
      }}
    </button>
    <MarketplaceDialog v-if="deleting" title="Delete comment" :busy="busy" @close="cancelDeletion">
      <p>
        Remove this comment from public view? Its place in the conversation and all existing replies
        will be preserved.
      </p>
      <label class="comment-reason"
        >Moderation reason (optional)<textarea
          v-model="reason"
          rows="2"
          maxlength="255"
          :disabled="busy"
        />
      </label>
      <p v-if="deletionError" class="comment-error" role="alert">{{ deletionError }}</p>
      <template #footer
        ><button
          type="button"
          class="comment-button"
          autofocus
          :disabled="busy"
          @click="cancelDeletion"
        >
          Cancel</button
        ><button
          type="button"
          class="comment-button comment-button--danger"
          :disabled="busy"
          @click="confirmDeletion"
        >
          {{ busy ? 'Deleting…' : 'Delete comment' }}
        </button></template
      >
    </MarketplaceDialog>
  </article>
</template>
