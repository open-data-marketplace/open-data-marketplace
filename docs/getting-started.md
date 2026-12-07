# Getting Started

[Marketplace guide](README.md) · [Install locally](installation.md)

Use this guide if you already have a Marketplace address. You will sign in,
find a Data Product and see how to request it for a business purpose.
[Complete business walkthrough](governed-data-use.md)

## Sign in or create an account

Open the marketplace address supplied by your organisation. Depending on the configured sign-in methods, enter your marketplace **Username** and **Password**, or select **Sign in with Microsoft** or **Sign in with Google**. Complete provider verification in the provider page and return to the marketplace. See [OpenID Connect and Single Sign-On](oidc-authentication.md) for modes, first sign-in and session behaviour.

In Local or Hybrid mode, if local registration is available to you, select the account-creation option and provide your first name, last name, username, email address, password and matching confirmation. A successful registration signs you in. New accounts receive the **Guest** platform role, which still allows signed-in catalogue discovery and contract requests.

New local passwords must contain 12 to 128 characters, including at least one uppercase letter, one lowercase letter, one digit and one symbol; spaces do not count as symbols. Registration shows these requirements and displays validation feedback when an entry is rejected. Your entries remain available so you can correct them and retry. Existing accounts can still sign in with their current passwords.

In OpenID-only mode, local sign-in and registration are disabled. First provider sign-in creates a Guest account only when automatic provisioning is enabled. A local account is not automatically linked to an SSO account with the same email. Use the sign-in method associated with your account; the marketplace has no password-recovery workflow for local accounts.

A new account does not automatically receive a domain responsibility. Ask the responsible administrator or domain governance contact to arrange the assignments your work requires. [Roles and Responsibilities](roles-and-responsibilities.md) explains the difference between platform access, domain responsibilities and named ownership.

Successful sign-in or registration opens the marketplace home. Reloading a page while an existing session remains valid preserves its current location. If the session expires, sign in again before retrying an action; check whether a previous submission was saved before submitting it again.

![Marketplace sign-in page with username and password fields.](screenshots/sign-in.png)

_Local sign-in in the running application. Available methods depend on the deployment; the [OpenID guide](oidc-authentication.md#choose-an-available-sign-in-method) shows the live hybrid sign-in page._

## Find your way around

| Destination                   | Use it to                                                                     |
| ----------------------------- | ----------------------------------------------------------------------------- |
| Home and search               | Describe what you need and follow relevant catalogue results.                 |
| Data Products                 | Assess a product's definition, owner, lifecycle, business context and assets. |
| Data Domains                  | Find the accountable business area, owner and Stewards.                       |
| Business Glossaries and Terms | Understand definitions and recorded relationships between concepts.           |
| Use Cases                     | Review the business scenarios for which data is needed.                       |
| Ask the Agent                 | Explore a need conversationally and inspect its supporting sources.           |
| My requests                   | Follow contracts you submitted.                                               |
| My tasks                      | Review pending product approvals assigned to you.                             |

The profile menu also provides appearance settings and sign-out. Administrator accounts receive additional management destinations. Controls depend on your account, the exact domain and the record's state.

## Complete your first discovery

1. Search for a business concept, such as customer retention. See [Search and Discovery](search-and-discovery.md).
2. Open a relevant [Data Product](data-products.md) and read its definition before relying on its name.
3. Follow the Business Terms to check meaning and the Assets to understand technical coverage.
4. Identify the product owner and the Use Case that describes your intended outcome.
5. Submit a [Data Use Contract](data-use-contracts.md) if you want to request the product for that use.

A searchable record describes what is available in the catalogue. It does not establish that you have technical access to the underlying data. Certification, approval for a stated use and source-platform access each answer a different question.

## Explore labels and conversations

Select a [Tag](tags.md) on a record to find related content across the catalogue.
Use [Comments](comments.md) on its Overview to ask a question or reply in an
existing thread. Read the [Classification card](classifications.md) to understand
the effective confidentiality level and where it comes from. These features
provide context; they do not replace the access-request or publication workflows.

## Personal details and appearance

User records contain a username, names and email address. For SSO accounts, available names and email can be refreshed from the provider at sign-in; marketplace password changes do not change a provider password. The API permits users to update their own basic details and password, while administrators can edit other users. The current profile menu does not expose a dedicated self-service account editor. Ask an administrator for changes if you cannot reach an appropriate editing control; see [User Administration](user-administration.md).

Use **Appearance** in the profile menu to select Light, Dark or System appearance. The preference is stored in the browser. It can differ between devices or disappear when local browser storage is cleared.

Use the application's labelled controls and links to navigate. Keyboard focus identifies the current control; dialogs can contain additional choices that must be completed before saving. Unsaved Asset edits can trigger a confirmation when leaving the page.

## Finish a session

Choose **Sign out** in the profile menu when finished, especially on a shared device. If sign-out reports an error, retry it and confirm the sign-in page appears. Closing a tab alone is not the application's sign-out action. Sign-out revokes the account's marketplace sessions across browsers; it leaves Microsoft or Google sessions active, so provider sign-in may succeed again without another password prompt.

See [Personal Workspace](personal-workspace.md) for browser-local favourites and personal activity, or [Troubleshooting](troubleshooting.md) when something does not behave as expected.
