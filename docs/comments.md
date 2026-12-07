# Comments and conversations

[Marketplace guide](README.md) → Comments and conversations

Use Comments to ask a question about a catalogue record, clarify its meaning or
record a discussion with the people responsible for it. Conversations are
available on Data Products, Data Assets, Business Terms, Use Cases and Critical
Data Elements (CDEs).

Open the record's **Overview** and scroll to **Comments** in the main content
column. There is no separate Comments tab. Glossaries and Tags do not have a
Comments section.

## Read a conversation

Each comment identifies its author and when it was posted. Hover over the relative
timestamp for the full date and time. An **edited** marker indicates that the
author changed the message.

New root conversations appear first; replies within a thread appear oldest
first. Select **View replies** to open a thread, **Load more replies** for another
reply page, or **Load more comments** for more root conversations. Replies load
on demand rather than expanding every conversation at once.

![Data Product conversation with an edited question and a deleted parent whose reply remains readable.](screenshots/comments-conversation.png)

_The running demo shows a deleted-parent placeholder with its preserved reply.
The header count includes active comments across all reply levels; deleted
placeholders are excluded from that count._

Threads can be nested. Visual indentation stops increasing after the first few
levels so deeper replies remain readable. The discussion stays attached to the
specific record; a CDE's conversation is separate from its Business Term's.

## Start a conversation

1. Select **Add comment** in the Comments card.
2. Enter a question or observation in the inline text area.
3. Check the character counter. New comments and replies may contain up to **5,000 characters**.
4. Select **Post comment** to save, or **Cancel** to discard the unsent text.

![Expanded new-comment composer with its character counter and disabled Post comment action while empty.](screenshots/comments-new.png)

The post action stays disabled for an empty or invalid body and while a request
is saving. Comments are plain text, with line breaks preserved.

## Reply to a specific comment

Select **Reply** beneath the message you are answering. The inline composer
identifies the person you are replying to. Enter your response and select
**Post reply**. The response appears in that thread without a page reload.

![Reply composer directly below a question, with the recipient context and Post reply action.](screenshots/comments-reply.png)

_This screenshot contains an unsent reply draft. Cancel leaves the saved
conversation unchanged._

A deleted comment cannot receive new direct replies. Its existing replies remain
readable and eligible for their own reply actions where allowed.

## Edit your own message

1. Select **Edit** beneath one of your active comments.
2. Change the text in the inline editor.
3. Select **Save changes**, or **Cancel** to keep the original message.

Only the original author can edit a comment. Administrators and moderators cannot
rewrite another person's words. Successful edits retain revision history and
display the edited marker.

If the saved version changed while your editor was open, the application reports
a conflict and retains your draft. Review it before choosing **Discard draft and
reload saved version**, which explicitly replaces the draft with the saved text.
Other submission failures also keep the entered text so you can correct or retry
without retyping it. Unsent drafts are not persisted when you leave the page.

## Moderate a discussion

Authorized moderators have a three-dot action menu beside active comments.

1. Open the comment's action menu and select **Delete comment**.
2. Review the confirmation explaining that the message will be removed from public view.
3. Optionally enter a moderation reason.
4. Select **Delete comment** to confirm, or **Cancel** to leave it unchanged.

![Delete comment confirmation explaining that the conversation and replies will be preserved, with an optional moderation reason.](screenshots/comments-moderation.png)

Deletion replaces the body with **This comment was deleted.** It preserves the
parent-child structure, existing replies and conversation order. Deleted bodies
and moderation reasons are not exposed in ordinary discussion responses.

## Understand participation and moderation permissions

Any enabled, signed-in user who can read the record may post and reply. Private
Business Term and CDE visibility still applies. Authorship grants editing rights
over your own active messages, but it does not by itself grant deletion rights.

| Authority                                            | Moderation scope                                                                                                                                                 |
| ---------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Administrator                                        | Existing global administrative scope                                                                                                                             |
| Data Domain Owner, Lead Data Steward or Data Steward | Entities within the exact authorized Data Domain; Terms resolve through their Glossary, Assets through their Source System, CDEs through their designation scope |
| Data Custodian                                       | Data Assets within the applicable Application Domain hierarchy                                                                                                   |
| Ordinary reader or author alone                      | No moderation authority                                                                                                                                          |

Enterprise CDE discussions require administrator authority for moderation.
Custody of a related Asset does not grant CDE moderation rights. Retired CDE
discussions retain scoped moderation even though the designation's ordinary
metadata may be read-only. See [Roles and Responsibilities](roles-and-responsibilities.md).

## When a conversation does not load or save

| Situation                | What to do                                                                                            |
| ------------------------ | ----------------------------------------------------------------------------------------------------- |
| No comments yet          | Select Add comment to start the first conversation if you can read and post on the record.            |
| Comments fail to load    | Use Retry comments. A loading failure does not mean the discussion is empty.                          |
| A post or edit fails     | Read the validation or permission message; the composer keeps your draft.                             |
| An edit conflicts        | Review your draft and explicitly reload the saved version before retrying.                            |
| Edit or Delete is absent | Check whether you are the author or have scoped moderation rights; deleted comments cannot be edited. |

Comments do not approve a Data Use Contract, publish a Business Term or change a
CDE's lifecycle. Use the relevant dedicated workflow for those decisions.

For storage, revision, API and audit details, see the
[Comments implementation reference](comments-reference.md). For the deterministic
example conversations, see [Comment demo seeds](demo-comment-seeds.md).
