# OpenID Connect and Single Sign-On

[Marketplace guide](README.md) · [Local installation](installation.md)

Marketplace supports Microsoft Entra ID and Google for OpenID Connect (OIDC)
sign-in. Configure one external provider per deployment. Marketplace roles,
domain responsibilities and ownership determine access after sign-in.

## Supported providers

| Provider | Required issuer configuration | Account identity | Profile rules | Qualification |
| --- | --- | --- | --- | --- |
| Microsoft Entra ID | `https://login.microsoftonline.com/<tenant-uuid>/v2.0`, using the canonical UUID for one tenant | `tid` and `oid`. The token tenant must match the configured tenant. | First-time provisioning uses a valid signed `email` or `preferred_username`. | Supported and tested |
| Google | Exactly `https://accounts.google.com` | `sub` in the Google issuer namespace | An email populates the profile only when `email_verified` is true. | Supported and tested |

Marketplace enforces the issuer values in the table. Other OIDC providers are unsupported.
Entra's tenant aliases, including `common` and `organizations`, are rejected.
Deployments that use another identity provider can use
[local accounts](#choose-an-available-sign-in-method).

Both providers use the Authorization Code flow with S256 PKCE. Identity is
stable across profile changes. An email match never links two accounts.

## Choose an available sign-in method

The sign-in page obtains the permitted methods from the backend. Depending on deployment settings, you will see the local account form, **Sign in with Microsoft**, **Sign in with Google**, or a local form alongside one provider button.

Microsoft sign-in buttons show the four-color Microsoft logo, both on initial sign-in and during expired-session recovery.

| Authentication mode | What users see                                     | Local registration                                              |
| ------------------- | -------------------------------------------------- | --------------------------------------------------------------- |
| Local               | Marketplace username and password.                 | Available through the local registration flow.                  |
| OpenID-only         | The configured Microsoft or Google sign-in button. | Disabled, including through the password and registration APIs. |
| Hybrid              | Local sign-in plus the configured provider button. | Available for local accounts.                                   |

An externally authenticated account must continue using its provider. Hybrid mode does not let that account use a marketplace password as an alternative.

![Open Data Marketplace sign-in page with local account fields.](screenshots/sign-in.png)

_Local sign-in at 1536 × 1024 in the light theme. Hybrid deployments add the configured provider button. OpenID-only deployments show the provider button and omit the local form._

## Sign in with Microsoft or Google

1. Open the marketplace using the address supplied by your organisation.
2. Select the configured provider's sign-in button.
3. Complete account selection, sign-in, consent or additional verification on the provider's own page as requested.
4. The browser returns through the marketplace callback and opens the configured marketplace home after successful verification.
5. Check the signed-in account before submitting a request or performing governance work.

An existing provider session may complete this process without asking for a password again. A provider password belongs on the provider's page, not in the marketplace's local password field. If a sign-in attempt expires or is cancelled, start again from the marketplace page; old callback links cannot be reused.

When the application cannot load its available sign-in methods, use the page's retry control. A missing local form can be intentional in OpenID-only mode. A generic single sign-on error should be investigated using the checks below rather than repeatedly opening a previous callback URL.

## First sign-in, identity and permissions

First sign-in can create a marketplace account only when automatic provisioning is enabled. Its default is **disabled**. If your provider identity has no existing marketplace account and provisioning is off, an operator must arrange the supported onboarding configuration before sign-in can succeed.

Newly provisioned accounts receive **Guest** and no domain responsibilities. Provider groups, job titles or administrator status do not automatically grant marketplace administration or stewardship. Ask the appropriate marketplace administrator to assign responsibilities after onboarding.

Identity is based on the provider and its stable subject: tenant and object identifiers for Entra, or issuer and subject for Google. **Matching email addresses do not merge accounts.** A local account and an SSO account can remain separate even when they display the same email. There is no self-service account-linking or automatic migration of existing ownership to an SSO identity.

A valid first-login email is required for automatic creation; Google additionally requires it to be verified. With profile synchronisation enabled, subsequent logins update available names and email. Missing claims preserve existing profile values. User IDs, marketplace roles, responsibilities and ownership remain in place. Profile synchronisation does not reactivate a disabled marketplace account.

See [User Administration](user-administration.md#manage-openid-accounts) before assigning responsibilities to a newly created identity or changing a colleague's sign-in method.

## Sessions and signing out

Successful provider verification creates the same marketplace browser session used by local accounts. Provider tokens remain on the backend and are not browser API credentials. The marketplace session has a one-day (24-hour) absolute expiry without silent renewal; it can end sooner through revocation or suspension.

The 24-hour lifetime is an accepted mitigation for delayed upstream identity
revocation, rather than a complete solution. Disabling an account or removing its
access at the identity provider does not automatically revoke an existing
Marketplace session; it may remain usable until its absolute expiry, for up to
24 hours after sign-in. Organisation-managed laptop and device offboarding is
considered a complementary control, but does not revoke a copied Marketplace
cookie. This remaining risk is accepted as proportionate to the deployment;
automatic identity-lifecycle synchronisation and background SSO revalidation are
not implemented. Suspend the Marketplace account when immediate revocation is
needed.

Deploying the one-day policy invalidates previously issued seven-day cookies.
Users must sign in again once; subsequent browser sessions, whether local or SSO,
expire after 24 hours without sliding renewal.

**Sign out** revokes the account's marketplace sessions, including other browser sessions for that account. It does not sign you out of Microsoft, Google or other applications. Your provider session can therefore permit immediate sign-in again. On a shared device, also follow your organisation's provider and browser sign-out procedures.

Suspending the marketplace account blocks provider sign-in as well as ordinary catalogue access and revokes existing sessions. Restoring access is a deliberate administrator action; a later provider login does not remove the suspension.

## How authentication works

Marketplace uses Authlib's Starlette client with FastAPI for Microsoft Entra ID
and Google Authorization Code Flow with S256 PKCE. Authlib performs discovery, code exchange,
state/nonce checks, JWKS signature validation, issuer/audience and token lifetime
validation. The Entra adapter additionally requires the configured tenant and valid
`tid`/`oid` UUID claims. Google uses the stable `sub` claim scoped to its issuer;
only verified email claims populate Google profiles. Neither provider grants
Marketplace privileges.

The callback requires an ID token as well as Authlib's verified claims; profile
data included in an OAuth token response alone cannot establish a session. The
adapter uses the supported
[Authlib Starlette integration](https://docs.authlib.org/en/latest/oauth2/client/web/starlette.html)
so protocol validation stays within the authentication library.

## Configuration and development

Backend-only variables are documented in `server/.env.example`. Never put these
values into Vite variables, source, tests, logs or screenshots. `.env` is ignored.

| Setting                                | Meaning                                                                    |
| -------------------------------------- | -------------------------------------------------------------------------- |
| `AUTH_MODE`                            | `local` (default), `oidc`, or `hybrid`                                     |
| `OIDC_ENABLED`                         | Must be true for oidc/hybrid, false for local                              |
| `OIDC_ISSUER_URL`                      | Tenant-specific Entra v2.0 issuer or exactly `https://accounts.google.com` |
| `OIDC_CLIENT_ID`, `OIDC_CLIENT_SECRET` | Confidential backend application credentials                               |
| `OIDC_REDIRECT_URI`                    | Exact registered Marketplace callback                                      |
| `OIDC_FRONTEND_URL`                    | Fixed frontend root, same scheme/hostname as callback                      |
| `OIDC_SCOPES`                          | Defaults to `openid profile email`; must include `openid`                  |
| `OIDC_AUTO_PROVISION`                  | Permit first-login account creation; default false                         |
| `OIDC_SYNC_USER_PROFILE`               | Refresh available profile claims on later sign-ins; default false           |
| `OIDC_DEFAULT_ROLE`                    | Only `guest` is accepted; no automatic administrator grants                |
| `SESSION_COOKIE_SECURE`                | Accepts case-insensitive `true`/`false` or `1`/`0`, optionally quoted; empty defaults to false. Must be enabled for HTTPS OIDC deployments. |
| `ENCRYPTION_KEY`                       | Existing shared application encryption/signing key                         |

Local mode requires no OIDC configuration. OIDC-only mode disables password login,
self-registration, administrator creation of password-backed accounts (`POST /users`),
and local password changes or administrator resets (`PUT /users/{user_id}` with a
non-null `password`). These valid requests return HTTP 403 with
`Local authentication is disabled`, including through their `/api` aliases.
The operator `scripts.reset_password` command also refuses password resets in this mode.
Profile edits with an omitted or null password, role and responsibility administration,
and account suspension remain available under their existing authorization rules.
The profile editor hides password controls using `GET /auth/providers`'s `local` flag;
the API enforces the same policy independently of the browser.
Hybrid retains local authentication, but external accounts
cannot sign in through the password endpoint. Configuration is validated at API
startup; failures report no credential values.

### Switching an existing deployment to OIDC-only

Changing `AUTH_MODE` to `oidc` with `OIDC_ENABLED=true` does not delete accounts,
clear password hashes, link identities, or advance session generations. Existing
password-backed accounts keep their Marketplace profiles, ownership and responsibilities,
but cannot start a new password session or set/change a local password. Existing
valid sessions remain usable until the usual expiry or explicit revocation (logout,
suspension, or another existing revocation action). Switching mode is not a session
revocation operation; plan any required access cutoff separately.

Verify provider sign-in and administrator access before switching, and apply the
same policy configuration to every API process. OIDC provisioning still creates
Marketplace Guest profiles when `OIDC_AUTO_PROVISION=true` and resolves returning
users by stable provider identity. A matching email never links an existing local
account or transfers its permissions; arrange administrator access for the intended
OIDC profile through existing authorized administration. With auto-provisioning
disabled, the existing provider-identity provisioning requirements still apply.
Returning to local or hybrid mode makes retained local hashes eligible again under
the existing account and password rules. No database migration is needed for this policy.

Run the normal Vite development server (port 8080) and FastAPI development server
(port 8000). The frontend calls `/api`; Vite proxies to the backend. The backend
also mounts API routes under `/api` for a shared-origin deployment. The local
callback is **`http://localhost:8000/api/auth/oidc/callback`**, and the final frontend
is `http://localhost:8080/`. Use `localhost` consistently for cookie continuity.
The backend's direct `/auth/oidc/callback` alias is also supported when explicitly
registered/configured. There are no `/api/v1` routes.

Apply the current Alembic migrations before enabling OIDC. The PostgreSQL
baseline includes the provider identity fields and encrypted login-flow
storage. Existing users retain their IDs, ownership and responsibilities.
[Database migration workflow](installation.md#database-migrations-and-demo-data)

## Register the callback with your provider

Use a dedicated confidential web client for Marketplace. Register the exact
`OIDC_REDIRECT_URI` in the provider and keep its client secret in backend
configuration. Use HTTPS and secure cookies for hosted sign-in. For local
development, use the same loopback hostname for API and frontend. If you
change the API port, update both the registered callback and
`OIDC_REDIRECT_URI` to match.

- **Google.** Create an OAuth client of type **Web application**, register the
  redirect URI and configure the consent settings and intended users in your
  Google project. Use `https://accounts.google.com` in Marketplace. Google
  discovery must match that exact HTTPS issuer. The legacy
  `accounts.google.com` spelling is accepted only as a signed token claim.
  [Google OIDC guide](https://developers.google.com/identity/openid-connect/openid-connect)
- **Microsoft Entra ID.** Register a **Web** application in the intended
  tenant, add the callback, then configure the application client ID, the tenant
  UUID in the v2.0 issuer, and the secret **value**. Check tenant assignment and
  consent policies. Marketplace uses standard sign-in scopes and does not
  require Microsoft Graph application permissions or group-to-role mapping.
  [Microsoft Entra OIDC guide](https://learn.microsoft.com/en-us/entra/identity-platform/v2-protocols-oidc)

## User identity and provisioning

The existing `users` table gains nullable `identity_provider`,
`external_tenant_id`, `external_subject_id`, `display_name`, and `last_login_at`.
A unique provider, issuer namespace and subject key prevents duplicate SSO identities. This simple
extension fits the current one-login-identity-per-User model; multiple providers
per User would warrant a separate identity association and an explicit linking flow.

First login uses verified Google email or signed Entra email/`preferred_username` to initialize
email and its prefix as username. Available first name, last name and display name claims are
also saved during provisioning. Missing or invalid email denies first provisioning.
Collisions use a deterministic identity-derived suffix. An email match never
links a local account. Unique-constraint conflicts roll back and retry a bounded
number of times so simultaneous first logins resolve the same User.

New accounts receive Guest and no domain responsibilities. Subsequent logins look
up the stable identity, reject disabled users, synchronize available names/email
when `OIDC_SYNC_USER_PROFILE=true` and record the latest successful login. Missing claims preserve
existing values. Roles, responsibilities, ownership, preferences and User IDs
remain unchanged. Marketplace policy and capability services enforce authorization
on every existing protected endpoint; UI capabilities are only presentation.

## Sessions, CSRF and endpoints

The least disruptive session design retains Marketplace's existing HMAC-signed,
HttpOnly, SameSite=Lax application cookie, with a one-day (24-hour) absolute expiry and
no silent renewal. Every authenticated request reads the User and checks the
saved session generation and disabled flag. Logout advances that generation,
revoking copied cookies as well as the browser cookie. Suspending a User also
revokes sessions through the existing suspension workflow. These signed cookies
are not opaque per-device sessions; logout intentionally revokes all of that
account's sessions. This matches existing Marketplace behavior.

The `oidc_flow` table holds ten-minute encrypted Authlib transactions. The
browser receives only a random HttpOnly transaction cookie. The database stores
its SHA-256 digest. The callback consumes the flow under a PostgreSQL row lock
before code exchange, preventing replay across processes. Expired flows are
removed on subsequent login initialization. Tokens are transient server-side
objects and never returned to JavaScript or retained after login.

State-changing browser requests validate Origin/Referer and Fetch Metadata.
Cookie requests lacking Origin must provide `X-Marketplace-CSRF: 1`, which a
cross-origin page cannot send without an allowed CORS preflight. The shared API
client sends this header. Foreign origins are rejected even with that header.
Non-browser cookie clients must also supply it. Cross-origin CORS is deliberately
not enabled. Callback state validation protects the GET authentication transition.
Browser origins contain only the scheme, host and optional port, including when
the reverse proxy serves Marketplace under a path prefix. Authentication
responses that issue or clear a cookie, along with successful session and
current-user reads, use `Cache-Control: no-store`.

| Endpoint (also under `/api`)              | Behavior                                                          |
| ----------------------------------------- | ----------------------------------------------------------------- |
| `GET /auth/providers`                     | Safe local/Microsoft/Google booleans describing available methods |
| `POST /auth/login`, `POST /auth/register` | Existing local flows, gated by mode                               |
| `GET /auth/oidc/login`                    | Authlib authorization redirect, state/nonce/PKCE                  |
| `GET /auth/oidc/callback`                 | Validate, provision/sync, create session, fixed redirect          |
| `GET /auth/me`                            | Existing local User response without tokens or external IDs       |
| `POST /auth/logout`                       | Existing account-wide revocation and cookie removal               |

The Vue login page loads provider metadata, displays the configured Google or Microsoft button and/or
local form, and uses the existing current-user/bootstrap, protected application,
session recovery and logout behavior. Callback errors use a fixed safe message;
provider error descriptions are never reflected. User-controlled `next` or return
URLs are not accepted. Callback responses use no-store and no-referrer headers.

After issuing the session cookie, the callback redirects to the configured frontend
root with `?auth_success=sso`. Keep `OIDC_FRONTEND_URL` set to the root without
a query. The client removes the marker from the address and verifies the session
before restoring a validated link from that tab. The marker grants no access.
A failed callback uses `?auth_error=sso`. An ordinary root visit ignores leftover
links and opens the account's start page or Marketplace Home.

Logout ends Marketplace access only. It does not sign the user out of Microsoft, Google
or other applications; an existing corporate session may allow another
SSO login without a new prompt. Provider-wide logout is deliberately not automatic.
Set `ENV=PRODUCTION` to enforce callback suppression in Uvicorn access logs;
the default `ENV=DEVELOPMENT` retains development access logging. Sanitized
application failure categories remain available in both modes. Configure the
reverse proxy and external request collectors separately to omit callback query
strings so temporary authorization codes do not enter their logs. Use HTTPS in production.

## Testing and troubleshooting

Point the backend at a disposable PostgreSQL database ending in `_test`.
Run the compatibility tests from `server/`:

```bash
AUTH_MODE=local OIDC_ENABLED=false DB_NAME=marketplace_test uv run --no-sync pytest \
  tests/users/test_oidc.py tests/users/test_oidc_mysql.py \
  tests/users/test_production_auth.py tests/users/test_session_revocation.py \
  tests/users/test_session_revocation_mysql.py -q
```

The signed-token fixtures exercise the real Authlib integration against
synthetic discovery, signing keys and callback responses for both providers.
They cover issuer, audience, signature, nonce, token lifetime, browser binding
callback replay and cookie replacement when switching accounts. PostgreSQL
tests check provider-specific provisioning, account separation and concurrent
first sign-in. They also verify CSRF, expiry and logout for all three platform
roles through both the direct and `/api` routes under a path prefix.

### Staging acceptance

Use a dedicated staging registration and approved test accounts for each
provider you plan to enable. Run these checks through the public HTTPS proxy.

1. Compare discovery and the registered callback against the configured issuer,
   client ID and exact callback URI. Complete sign-in, including any required
   consent or MFA. Verify that repeat sign-in resolves the same Marketplace
   User and that a local account with the same email remains separate.
2. Verify that signing in as a different approved account switches the active
   Marketplace User. Start another sign-in and cancel it. Verify the app
   reports a generic failure and creates no new session. The signed-token
   tests cover invalid issuer, audience, state and nonce independently.
3. Use separate browser profiles with Guest, Central Data Steward and
   Administrator accounts. For each role, restore its session and sign out
   through the routes exposed by the proxy. Reopen Marketplace in a second
   browser signed into that same account and verify access has ended. Verify
   other accounts stay signed in. Provider sessions can remain active.
4. Verify expiry by revisiting the application after the 24-hour session
   lifetime. Confirm that the app requires sign-in again and that no proxy
   caches a session response. Check that the logout cookie retains `Secure`,
   `HttpOnly`, and `SameSite=Lax` in HTTPS staging.

Record the provider, proxy routes, tested roles, deployment revision and
outcomes. Keep credentials, cookies, tokens and callback URLs out of evidence.

Common failures:

- Google succeeds but Marketplace shows a generic sign-in error: inspect the safe
  `oidc_callback_failed` stage/category. `stage=provisioning` with a database error
  can indicate pending application migrations.
  Apply reviewed migrations with `uv run alembic upgrade head` to the intended
  development database before retrying; never remove audit writes to bypass it.

- Startup configuration rejected: verify mode/flag agreement, required values,
  tenant-specific issuer, openid scope, same-site application URLs and callback path.
  Only the exact Google issuer or a tenant-specific Entra issuer is permitted.
- Redirect mismatch: add the exact Marketplace callback URI to the provider’s web application registration.
- Expired sign-in: retry from the login page within ten minutes; use the same
  hostname and ensure all API processes share the database and encryption key.
- Account denied: check tenant, required stable claims, provisioning policy,
  first-login email, and local suspension; do not automatically re-enable accounts.
- Write rejected with 403: use the configured same-origin proxy and CSRF header.
- Provider unavailable: check DNS/TLS/network and provider endpoints without
  printing token requests, credentials, cookies or full authorization URLs.

Return to [Getting Started](getting-started.md), [User Administration](user-administration.md), [Troubleshooting](troubleshooting.md#openid-connect-sign-in) or the [Operations Runbook](operations-runbook.md#operate-openid-connect-sign-in). Implementation references: [authentication settings](../server/app/users/oidc_settings.py), [browser endpoints](../server/app/users/oidc_router.py), [identity provisioning](../server/app/users/oidc_service.py) and [backend configuration template](../server/.env.example).

## Marketplace entry mode

`MARKETPLACE_ACCESS_MODE` defaults to `public`, including a missing or blank value. Set `private` for the existing login-first flow. This does not change AUTH_MODE, providers, registration, tenant restrictions or OIDC provisioning. Anonymous visitors see only approved public projections; a presented invalid credential is rejected. Sign-in preserves only validated internal hash destinations, including SSO return state; logout in public mode returns to safe discovery. Configuration outages fail closed. See [access-mode architecture](deployment.md#public-discovery-and-private-entry).

In public mode, **Clear expired session** explicitly requests server-side logout and
cookie removal before returning to the public home page. Cookies for accounts removed
by a database rebuild can be cleared without updating a nonexistent user. The
button is disabled while waiting. If the request fails, the sign-in screen displays an error and offers
**Retry clearing session**; personal browser state is retained until logout succeeds.
