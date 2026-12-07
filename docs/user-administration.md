# User Administration

[Marketplace guide](README.md) → [Roles and Responsibilities](roles-and-responsibilities.md) → User Administration

User administration keeps the people directory, account access and domain responsibilities aligned with the work people perform. It is available to administrators through **Manage users** in the profile menu. The shared directory used to select owners is separate from this administration page.

User information is public in public-access deployments: visitors can read names, contact details, profiles and responsibilities without signing in. Owner links across the catalogue open these public profiles, and Data Product browsing supports owner-name searches. Asset ownership shows direct, inherited and conflicting owners without requiring authentication. If an assigning ancestor is not publicly visible, its name and link are withheld, not the owner's identity. Profile ownership collections still respect catalogue visibility; this does not publish private content. Private-access deployments retain their application-wide sign-in requirement. Account changes, ownership changes and user administration remain protected.

## Find and inspect a user

The Users landing page shares the full-width hero, integrated overlay breadcrumb
and standard leading icon used by other catalogue pages. Its original text-free
artwork depicts connected people, reusing the existing User icon and theme.
Individual profiles and account-editing forms retain their own layouts.

Open **Manage users** and search by the available name, username, email, role or domain wording. Use the role, domain and account-status filters to narrow the listing. The directory shows whether each account is Active or Disabled and when the user last signed in. Open a person's profile to review the same account details along with domain responsibilities and recorded ownership. A user who has never signed in is shown as **Never**.

The **Open issues** column counts Data Issues for which the user is the confirmed owner, across all stages except Closed. Suggested assignments, reported issues and action assignments do not count as Issue ownership. Users without assigned open Issues show **0**; disabled users retain their assigned counts.

Profiles can show Data Products, Use Cases, directly owned Data Assets, glossaries, Business Terms and Source Systems. Where a collection offers further results, open it and page through the records. A profile's ownership list is descriptive: it does not automatically grant access to every listed record or editing authority over it. Inherited Asset ownership is explained in [Data Assets](data-assets.md#review-data-ownership).

## Change your own password

Open your account menu at the top-right of the navigation bar and choose
**Change password**, directly below your username. The popup stays above your
current page. Enter your **Current password**, a **New password**, and the same
value in **Confirm new password**, then select **Update password**. The new
password and confirmation must match exactly. New passwords require 12–128
characters with uppercase and lowercase letters, a number, and a symbol.

The eye buttons reveal individual fields. **Cancel**, the close button, Escape,
or clicking outside dismisses the popup and clears its password drafts. A failed
update keeps the form available for correction or retry. A successful update
confirms the change and signs out other sessions while keeping this browser
signed in. The account menu omits **Change password** when local sign-in is
unavailable, including SSO-only deployments; SSO credentials remain managed by
the identity provider.

## Edit account details

1. Find the user in **Manage users** and open the editing action.
2. Review the first name, last name, username and email address.
3. Select **Guest** or **Administrator** as the platform role when a role change is required.
4. Select **Active** or **Disabled** under Account status. Disabled users cannot sign in to their account; their records and responsibilities remain intact. An administrator cannot disable their own account, and the final enabled administrator cannot be disabled or demoted.
5. Leave the new password fields blank to preserve the password, or enter a new password and matching confirmation. Enabled administrators can reset local account passwords with the two matching new password fields, without either existing password. Normal users must provide **their current password** when changing their own password. SSO passwords remain managed by the identity provider; operators can recover local accounts with the runbook's hidden-prompt command.
6. Review the domain responsibilities and save the changes.

A username must be unique. Resolve a duplicate-name error rather than creating an additional identity for the same person. Passwords are not displayed by the user directory.

Where local authentication is enabled, registration creates a Guest account and signs the new user in. Set the server's `REGISTRATION_ENABLED=false` to hide registration and reject direct registration requests while retaining sign-in for existing accounts. The setting defaults to `true`; administrator-created accounts remain available through the authenticated user API. The current management listing is primarily a browse, edit and delete interface. Do not assume it provides an invitation email or account-provisioning wizard. `last_login_at` records the UTC timestamp of the most recent successful local or provider sign-in; failed authentication does not update it. Account suspension blocks authenticated Marketplace access while retaining content and responsibilities; it also applies to provider sign-in. Public catalogue content remains available to anonymous visitors in public-access deployments. Use the supported administrator account-status workflow rather than deleting an identity merely to block access.

The browser session is resolved against the user account on protected requests. Disabling an account advances its session generation, immediately rejecting previously issued Marketplace cookies. Re-enabling the account does not restore those cookies; the user must sign in again. The existing `0052_user_suspension` and `0053_oidc_identity` migrations already add the status and nullable last-login columns.

## Populate demo account activity

After running `scripts.seed_reference_data`, apply the optional activity overlay
from `server/` against the local development database:

```bash
uv run python -m scripts.seed_demo_user_activity --database-name marketplace --confirm
```

Replace `marketplace` with the exact configured `DB_NAME` when different. The
script refuses production mode, a mismatched database name, or an invocation
without `--confirm`. It updates only the 60 canonical reference demo identities;
missing users or conflicting names, emails, roles or external identities abort
the whole transaction. Your administrator account and other users are untouched.
No new users, schema changes, passwords, ownership or responsibility changes are
introduced.

Each domain has four enabled users with recent logins (40 total, between two
hours and 27 days ago), one enabled user with an inactive login (10 total,
31–94 days ago), and one disabled steward (10 total, last seen 45–126 days ago).
Owners and lead stewards remain enabled. Here **inactive** means last login more
than 30 days before the run, not an additional account status: an inactive user
still has Active access and can sign in. All demo last-login fields are populated.

The script captures the current UTC time on each run, so the same relative
distribution works next year without editing dates. Rerunning intentionally
refreshes demo login history and restores the planned statuses, including manual
changes to these demo accounts. Real sign-ins subsequently update login history
normally. Actual status transitions advance the session generation; unchanged
statuses do not revoke sessions again.

## Manage OpenID accounts

[OpenID Connect](oidc-authentication.md) verifies identity through the configured Microsoft Entra ID or Google provider. Authentication does not replace marketplace authorisation: new automatically provisioned accounts receive Guest and no domain responsibilities.

Before assigning a responsibility, check that you selected the identity the colleague actually uses. A local and an SSO account with matching email addresses remain separate. There is no automatic email-based linking or transfer of ownership, and the current user editor does not provide a provider-identity linking control.

Profile synchronisation can update names and email on later provider sign-ins. Discuss corrections with the identity-provider administrator if a local edit is repeatedly replaced. Provider password recovery belongs to that provider; setting a marketplace password does not enable local login for an externally authenticated account.

A disabled marketplace account cannot regain access by signing in through its provider. Suspension preserves existing content and assignments and revokes sessions. Provider sign-in never grants a platform role, removes suspension or reassigns historical approvals. See [the first-sign-in rules](oidc-authentication.md#first-sign-in-identity-and-permissions).

## Assign domain responsibilities

In the user editor's **Roles and responsibilities** section:

1. Choose **Add role and responsibility**.
2. Select Data Steward, Lead Data Steward or Data Domain Owner.
3. Choose the exact Data Domain.
4. Add the assignment and review the list.
5. Save the user to persist the changes.

Adding or removing a row in the editor does not persist it until the user is saved. Duplicate person/domain/role combinations are rejected. Domain-owner assignments are kept consistent with the domain's Functional owner; the editor can require an ownership transfer before removing that assignment.

Responsibilities in a parent domain do not automatically cover child domains. Check the domain of the actual glossary, product or Use Case. [Data Domains](data-domains.md) explains local steward-roster management by authorised Leads and owners.

## Transfer ownership deliberately

Changing a domain responsibility is different from changing named ownership. When a colleague changes responsibilities, review their products, Use Cases, glossary content, technical Assets, Source Systems and contract approvals separately.

Use the supported editor or administration API for the relevant subject to transfer its named owner. A domain-role change does not automatically transfer those records. Existing contract approvals retain the product owner captured at submission, even after the product's current owner changes. Follow [My Tasks](my-tasks.md) for the implications.

## Delete an account

Use the listing's delete action only after reviewing retained responsibilities and ownership. Administrators cannot delete their own account. References from domains, glossaries and other retained records can block deletion; the application reports the conflict rather than silently transferring content.

Resolve required ownership or retained-reference dependencies through the appropriate workflows, then retry if deletion is still appropriate. Do not remove historical approval information simply to make deletion succeed. Where retained records still require the identity, keep it and resolve the matter with the application owner.

Removing one domain responsibility, transferring ownership and deleting the account are separate operations. See the [authorisation guide](../server/app/authorization/README.md) for policy details and [Troubleshooting](troubleshooting.md#permissions-and-account-changes) for common access issues.
