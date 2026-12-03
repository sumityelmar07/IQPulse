# IQPULSE SSO implementation and VM deployment runbook

**Purpose:** End-to-end roadmap for implementing corporate Single Sign-On (SSO) in the existing Angular + Flask + IIS/Waitress IQPULSE deployment, then releasing it to the current Windows VM.  
**Assumption to confirm:** Atlas Copco uses Microsoft Entra ID for workforce identity. If the approved provider is another OIDC provider, the same design applies with provider-specific registration and endpoints.  
**Deployment approach selected:** Angular SPA uses authorization code + PKCE through Microsoft Authentication Library for Angular (MSAL Angular); Flask remains the resource API and validates access tokens on every protected request. This matches the current SPA/API separation and avoids inventing an OIDC protocol implementation.  
**Current-state caution:** The repository's Angular route guard is client-side only. The Flask API currently does not establish authenticated identity, so protect the API before treating SSO as complete.

## 1. Target architecture and request flow

```mermaid
sequenceDiagram
    actor User
    participant SPA as Angular on IIS
    participant IdP as Corporate identity provider
    participant API as Flask API / Waitress
    participant DB as MySQL
    User->>SPA: Open IQPULSE
    SPA->>IdP: Authorization Code + PKCE sign-in
    IdP-->>SPA: Authorization code, then tokens via MSAL
    SPA->>API: HTTPS request + API access token
    API->>API: Validate signature, issuer, audience, time, scopes/roles
    API->>DB: Execute authorized operation
    DB-->>API: Result
    API-->>SPA: JSON response
```

The SPA must request an **access token whose audience is the IQPULSE API**. An ID token identifies the signed-in person to the client; it is not proof that a caller is authorized to use the API. Flask independently validates the access token and applies application permissions. Microsoft recommends authorization code with PKCE for SPAs and provides MSAL libraries to handle the protocol ([app types and SPA flow](https://learn.microsoft.com/en-us/entra/identity-platform/v2-app-types), [MSAL Angular](https://learn.microsoft.com/en-us/entra/msal/javascript/angular/)).

### Components that remain on the VM

- IIS continues serving the compiled Angular SPA over HTTPS and proxying `/api/*` to Waitress.
- Waitress continues hosting Flask on loopback only (for example `127.0.0.1:5000`).
- MySQL and file storage remain where they are for this first release.
- The browser makes outbound HTTPS requests to the identity provider. The VM does not need an inbound identity-provider connection. Confirm corporate firewall/proxy rules permit the VM and clients to reach the approved login/token/JWKS endpoints as needed.

## 2. Owners and inputs required before coding

| Owner | Must provide/decide |
|---|---|
| Identity / Entra administrator | Tenant ID; app registration ownership; approved redirect URI; expose API application ID URI; app roles or scopes; user/group assignment policy; consent; test accounts; token claims policy. |
| VM / IIS administrator | Production and test hostnames; HTTPS certificate validity/chain; IIS URL Rewrite/ARR config; API proxy prefix behavior; app-pool/service account; deployment and rollback window; firewall/proxy allowlists. |
| Product owner / data owner | Permission matrix for every role and endpoint; who may upload, review, administer users/structure, view reports; account/role lifecycle; emergency-access policy. |
| Development team | Map existing employee records to corporate identity using a stable immutable key; do not assume display name or email is unique/unchanging. Decide behavior for missing/duplicate mapping. |

Do not put real tenant IDs, secrets, private certificates, user data or production endpoints in source control. Create separate dev/test and production registrations and config.

## 3. Phase 0 — inventory and protect the baseline

1. Record the current production commit/build, frontend and backend paths, IIS config owner, service name, Python environment, database backup path, and steps to restart/rollback.
2. Take a verified database backup and copy the currently deployed frontend/backend build into a rollback directory using the operations team's approved procedure. Confirm the backup can be read; ideally rehearse restore in a non-production environment.
3. Make a complete API inventory from Flask route decorators. For every route, record method, resource, required role/permission, whether anonymous access is intentional, and whether it accepts user/object identifiers.
4. Build the permission matrix with product owner. Example starting point (must be confirmed against actual business workflows):

| App role | Intended capabilities |
|---|---|
| `Employee` | Submit drawings; view own submissions/assigned work; update permitted annotations. |
| `Reviewer` | Review assigned drawings, approve/reject and submit review comments. |
| `Manager` | Manager dashboards and team workflows expressly approved by owner. |
| `HR` / `IQPULSE.Admin` | User/org administration and configuration. Keep this tightly assigned. |

The current UI has `HR`, `Employee`, and `Manager` checks and route data, but the backend security boundary does not yet mirror that policy. Create a server-side permission map and identify object-level rules (e.g., creator may see own work; reviewer may act only on assigned items).

## 4. Phase 1 — configure the identity provider

Use non-production first. Names in the portal can change; the identity admin should use current tenant procedures.

### 4.1 Register the API resource

1. Create an app registration such as `IQPULSE API - TEST`, single-tenant for the Atlas Copco workforce unless identity architecture specifies otherwise.
2. Record the **Application (client) ID** and **Directory (tenant) ID**. Set an application ID URI, typically `api://<api-application-client-id>` if allowed by tenant standards.
3. Expose a delegated scope such as `access_as_user` (display name and admin/user consent settings per policy). The Angular SPA will request this scope; Flask will require it.
4. Define app roles in the API registration (recommended for a small app-specific role vocabulary): `Employee`, `Reviewer`, `Manager`, `IQPULSE.Admin`. Set allowed member types to users/groups as policy permits. Assign corporate security groups to these app roles in the Enterprise Application.
5. Decide whether Enterprise App **Assignment required** should be enabled. If enabled, assign approved groups and roles, then verify admin consent and access behavior. This controls who can sign in, while API authorization still checks the role/scope claim ([restrict app to users](https://learn.microsoft.com/en-us/entra/identity-platform/howto-restrict-your-app-to-a-set-of-users), [app roles in tokens](https://learn.microsoft.com/en-us/entra/identity-platform/howto-add-app-roles-in-apps)).
6. Avoid a client secret for the SPA. A browser app is a public client and cannot protect a secret.

### 4.2 Register the Angular SPA

1. Create `IQPULSE SPA - TEST` (or use a separate SPA registration if identity governance prefers). Configure it as a **Single-page application** platform.
2. Add exact redirect URI(s), e.g. `https://iqpulse-test.<approved-domain>/` and a dedicated auth response route if selected. Add exact logout/post-logout URI(s). No wildcard redirect URIs.
3. Add API permission for the API's `access_as_user` scope. Obtain tenant admin consent if required.
4. Keep the API registration and SPA registration IDs separate in configuration. Publish an app registration change record with owners and expiration/rotation responsibilities (no secret is required in the SPA).

### 4.3 Claims and user mapping

1. Prefer app roles over raw group IDs for API authorization: roles are app-specific and arrive in the `roles` claim. Confirm exact claim contents from a real test access token using a safe local decoder; do not paste tokens into online sites or tickets.
2. Choose a stable person key to map tokens to IQPULSE users. Prefer Entra `oid` plus `tid` (object ID + tenant ID). Store those as external identity keys in a migration-backed DB column/table. Email/UPN may be retained for display and matching only after duplicate review; names are display values only.
3. Decide JIT provisioning versus pre-provisioning. Safer first rollout: only allow assigned users and require a reviewed mapping to an active IQPULSE employee row. Deny unknown identities with a generic access-denied response and log a correlation ID.
4. Define role changes/deactivation workflow, timing, and how existing sessions expire. Short token life alone does not instantly revoke already-issued access tokens; document the maximum access window.

## 5. Phase 2 — implement Angular sign-in

1. Select an MSAL Angular version compatible with the project's Angular 16 dependency tree. Pin package versions and use the supported Microsoft package pair `@azure/msal-browser` and `@azure/msal-angular`; review current official compatibility guidance before installing.
2. Put public config (tenant ID, SPA client ID, API scope, redirect URI) in Angular environment configuration. These values are identifiers, not secrets. Do not ship client secrets in Angular bundles.
3. Configure MSAL with tenant-specific authority (not `common`), exact redirect URI, auth code flow with PKCE (library managed), and the approved cache approach. Do not implement implicit flow or manually parse OAuth protocol responses.
4. Add a login entry/action, account selection behavior if multiple accounts are possible, redirect handling, and logout route. On successful sign-in, read basic display claims for UI only. Do not treat a frontend `roles` value as backend enforcement.
5. Add an HTTP interceptor scoped only to the IQPULSE API origin/path. It should acquire the API access token silently and attach `Authorization: Bearer <access token>`; if interaction is required, trigger an appropriate sign-in/consent flow. Do not attach tokens to arbitrary URLs, static assets, or external links.
6. Replace `AuthService`'s homegrown `sessionStorage` login state with MSAL account state for navigation/UI. Remove use of browser `loginTime` as the actual session expiry control. Angular guards remain useful for user experience but are not authorization controls.
7. Restrict redirect handling to configured URLs and test SPA deep links through IIS rewrite rules. Preserve the existing app's return route after login only after validating it is an internal route.
8. Avoid putting access tokens, ID tokens or sensitive claims into app logs, query strings, analytics, or error reports. Use MSAL's supported cache defaults and document the selected browser storage behavior and XSS risk.

## 6. Phase 3 — enforce security in Flask (critical gate)

### 6.1 Add token validation middleware/decorators

1. Add a small auth module, for example `backend/Atlashost/auth.py`, that reads only trusted server config: tenant ID, expected API audience/application ID URI, allowed issuer, expected API scope, and accepted role names.
2. Use a maintained JWT/OIDC validation library compatible with Python version pinned on the VM. Validation must use the identity provider's OIDC discovery metadata and JWKS signing keys with safe cache/rotation behavior. Do not merely Base64-decode a JWT. Do not trust browser-supplied identity/role headers from the public network.
3. For every protected request, validate: signature; permitted signing algorithm; issuer; audience; `exp` and `nbf`; tenant ID; expected token version; required delegated scope (`scp`) or app role (`roles`), as appropriate. Reject malformed/unknown key IDs. Return `401` on invalid/missing credentials and `403` on valid identity without required permission.
4. Set a request-local principal only after successful validation (e.g., tenant, object ID, display name, scopes, roles). Never infer identity from `emp_id` sent in JSON/query/path.
5. Create decorators/helpers for role and permission checks and use them on all non-public route handlers. Default deny. Public exceptions should be explicit and minimal (for example, health/readiness endpoint policy); login/password-recovery local routes should be retired or explicitly controlled after SSO cutover.
6. Add object-level authorization in the query/action layer. A valid employee token must not allow changing another employee's record by substituting an ID. Check drawing creator/reviewer assignment for each read and write. Admin operations require the admin role regardless of what the SPA displays.
7. Ensure CORS is restricted to the exact production/test SPA origins and required methods/headers. Do not leave wildcard origins when authorization headers/credentials are used. For bearer-token CORS, allow only the specific `Authorization` and content headers needed.
8. Standardize auth failures without leaking token contents or validation internals. Log event type, user key (where validated), endpoint, decision, and request correlation ID; redact Authorization headers.

### 6.2 Secure database identity mapping

1. Add a migration for `tenant_id` and `identity_object_id` (or a dedicated linked identities table) with unique constraints. Preserve existing `emp_id` as the business identifier.
2. Populate mappings from an HR-approved export. Produce a report for unmatched and duplicate emails/UPNs; do not auto-link ambiguous users.
3. On request, resolve the validated `(tid, oid)` pair to an active IQPULSE account and current app roles. Deny inactive or unmapped identities. Decide whether roles come from token roles, DB mapping, or both; use one authoritative role lifecycle and document it. A practical pattern is IdP app roles define broad app capability while database checks enforce IQPULSE object/business ownership.
4. Make admin create/edit/deactivate operations auditable and ensure they cannot create a privileged local account that bypasses identity governance.

### 6.3 Close existing local-auth bypasses

1. Identify current `/admin-login`, `/auth/forgot-password/*`, `/auth/change-password`, and any password reset/admin endpoints. Decide which are removed, disabled, or replaced by a corporate self-service flow.
2. Keep a break-glass admin only if approved by security. If retained, isolate it, store a strong hashed credential, rate-limit and monitor it, require MFA through approved control if possible, and document emergency custody/rotation. Never silently fall back to local login if the IdP is unavailable.
3. Review all route decorators, including late-file routes and direct `connect_to_db()` endpoints. Authentication must cover the entire Flask app consistently, not only routes found in the first section.

## 7. Phase 4 — local development and verification

1. Create a dev app registration and local redirect URI, e.g. `http://localhost:4200/` for SPA development. Use a dedicated API audience/scope and dev test groups; do not use production identities/configuration for tests.
2. Add non-secret Angular config to `environment.development.ts`; inject backend validation settings through local environment variables or an untracked `.env`. Add required dependencies to package manifests/lockfiles.
3. Start the Flask API and Angular app locally using the project's established commands. Verify redirect URI, CORS origin, proxy/API base URL, tenant authority, and system clock.
4. Test successful sign-in for each role, API token acquisition, token renewal, logout, and direct API calls. Verify no route succeeds merely because the Angular guard allows it.
5. Test negative cases: no token; malformed token; modified signature; expired token; wrong tenant/issuer; wrong API audience; missing API scope; missing role; inactive user; unmapped/duplicate identity; user attempts another person's drawing; user attempts admin CRUD; IdP/JWKS temporarily unreachable; key rotation refresh.
6. Use automated tests at the auth helper and route permission layers. Include a regression scan proving every route is classified public/protected and protected routes have tests. Do not use production tokens in test logs/artifacts.
7. Check browser console/network logs and backend logs for token leakage. Verify HTTPS-only configuration in the test environment and exact CORS origins.

## 8. Phase 5 — pre-production VM deployment

### 8.1 Prepare the VM/IIS environment

1. Reserve a test hostname and DNS record; bind valid HTTPS certificate in IIS; verify the full trust chain from a managed client.
2. Confirm IIS URL Rewrite/ARR proxies the intended API path to Waitress without rewriting the `Authorization` header, changing the path unexpectedly, or exposing the Waitress port externally. Keep Waitress bound to loopback/private interface only.
3. Verify proxy behavior for `Host`, `X-Forwarded-Proto`, client IP, request body size and response headers. Configure Flask trusted proxy handling only for known IIS proxy addresses; never trust arbitrary forwarded headers.
4. Add explicit API upload-size limits in IIS and Flask, sized from approved PDF/batch needs. Confirm timeout limits support legitimate uploads but prevent workers being occupied indefinitely.
5. Ensure server time is synchronized. JWT expiry validation depends on accurate time; use the corporate time service and a small, documented clock-skew tolerance.
6. Create an application service identity with least privilege: read deployed code/config; write only required upload/log/temp folders; no interactive admin rights. Use a least-privilege MySQL account (not root) and secrets protected by the organization's approved secret store or Windows ACL-protected environment/service configuration.
7. Configure outbound TLS access to the identity provider's OpenID metadata/JWKS endpoints if Flask validates tokens online/refreshes keys. Allow the Angular clients to reach the Entra sign-in endpoints.

### 8.2 Deploy test build

1. Build Angular production/test artifacts with the test identity config. Inspect generated bundles to confirm no secret or production tenant configuration is present.
2. Install/pin Python dependencies in the VM's application virtual environment from the reviewed lock/requirements file. Capture current versions and maintain rollback package set. Do not update unrelated dependencies in the SSO release unless needed and reviewed.
3. Back up deployed static files, Flask source/config, IIS rewrite config, and DB before changing anything. Apply DB identity migration using the approved migration procedure; verify row counts and rollback script.
4. Deploy backend auth middleware and config first while the test SPA is still restricted to test users. Restart Waitress using the service procedure and verify process startup, health/readiness, DB access and clean logs.
5. Deploy Angular build to the test IIS directory, verify SPA routes and proxy paths, then validate SSO end-to-end with assigned users.
6. Run the acceptance matrix below and collect evidence (screenshots/log correlation IDs/config export with secrets omitted). Ask identity admin and product owner to sign off on role assignment and endpoint access.

### 8.3 Test acceptance matrix

| Test | Expected result |
|---|---|
| Assigned employee opens site | Redirects to corporate sign-in as needed; returns to IQPULSE; permitted employee flows work. |
| Unassigned user signs in | Denied at assignment/sign-in policy or API, with no app data exposed. |
| API called with no token | `401`, no data read or mutation. |
| Expired/modified/wrong-audience token | `401`, no data read or mutation. |
| Employee calls HR/admin endpoint | `403`, no side effects. |
| User substitutes another employee/drawing ID | `403` or safe `404`, no data disclosure or mutation. |
| Reviewer acts on unassigned task | `403`, no status change. |
| Logout | Local app state cleared; identity-provider logout behavior matches approved expectation; protected API call without a token fails. |
| IdP/JWKS transient outage | Existing validated keys behave according to documented cache policy; unknown key fails closed; app produces controlled error, not worker exhaustion. |
| Waitress restart / IIS refresh | Site recovers; authentication and API health verified after restart. |
| Upload near and over configured limit | Valid in-limit upload works; oversized upload gets controlled `413` and leaves no partial records/files. |

## 9. Phase 6 — production cutover on the VM

### Go/no-go checklist

- Identity admin confirms production app registration, scopes/roles, assignments, consent, redirect/logout URIs, and role ownership.
- Product owner signs the endpoint/role/object permission matrix.
- Security review accepts token validation, local login retirement/break-glass policy, CORS, headers, secret handling, logging and HTTPS.
- Dev/test negative tests pass; no unresolved critical authorization finding remains.
- Production DB backup and tested restore/rollback are available; migration has reviewed forward and rollback steps.
- Production certificate, DNS, IIS ARR path, request limits, outbound network access, server clock, service identity and secret permissions are verified.
- Support owner has contact path for identity login failures and VM/app failures; outage/runbook is published.

### Cutover sequence

1. Announce a maintenance window and freeze unrelated releases/schema changes.
2. Take final DB backup and capture deployed build/config versions. Verify backup completion.
3. Apply the reviewed DB identity-link migration and reconcile user mappings. Stop if unmatched/duplicate privileged accounts remain unresolved.
4. Deploy backend auth/API authorization and restart Waitress. Before opening broad user access, confirm protected endpoints fail closed from a controlled test client.
5. Deploy Angular production build with production tenant/client/scope values and exact production redirect URI. Keep access assignment limited to pilot group.
6. Pilot with representative Employee, Reviewer, Manager and Admin accounts. Verify all acceptance tests, logs and operational metrics.
7. Expand the assigned user/group population in stages, watching sign-in failures, API 401/403/5xx, latency, worker health and support tickets.
8. Retire local password login only after SSO access is validated for every required cohort and account mapping is reconciled. If a break-glass route is retained, confirm its controls and monitoring before go-live.
9. Record release ID, app registration IDs (not secrets), role mapping, deployment time, migration version, approvers and rollback decision deadline.

### Rollback plan

Rollback trigger examples: legitimate users broadly blocked; API authorization incorrectly grants access; production errors exceed agreed threshold; data migration corrupts identity mapping; Waitress/IIS cannot recover within the agreed window.

1. Stop staged group expansion or temporarily disable the new SPA/API access assignment as appropriate. Do not open the API anonymously as a rollback shortcut.
2. Restore previous frontend/backend build only if it does not re-expose a known critical unauthenticated API risk. The existing code is not a safe security fallback. If auth middleware has to be reverted, restrict site/API network access or take the app offline until a secure version is restored.
3. Revert DB migration only with the reviewed migration rollback; retain identity mappings and audit evidence unless data owner approves deletion.
4. Notify identity, VM, product and security owners; preserve correlation IDs and sanitized logs.
5. Reconcile whether the root cause was registration, redirect/CORS/proxy, claims/roles, mapping, token validation, or deployment. Correct in test and repeat acceptance before another production attempt.

## 10. Post-deployment operations

- **Access lifecycle:** identity team owns group/app-role assignment and removal; app owner audits privileged assignments at an agreed cadence.
- **Secrets/keys:** SPA has no secret. Protect any server-side confidential material with approved Windows/service secret storage; establish expiry/rotation alerts if any credentials are introduced later.
- **Signing-key rotation:** validator refreshes OIDC metadata/JWKS safely; monitor unknown `kid` failures and test key rotation before production changes where possible.
- **Monitoring:** alert on sign-in failures, 401/403 spikes, invalid token patterns, admin actions, API 5xx, DB availability, request latency, upload failures, disk space and Waitress health. Redact bearer tokens and cookies.
- **Patch and review:** keep Angular/MSAL/Python auth packages supported; review vendor security advisories and update through test before production.
- **Recovery:** document IdP outage behavior, VM restart, certificate expiry, DB restore, file restore, and operator access. SSO depends on corporate identity availability; define expected user message and recovery communications.
- **Quarterly checks:** confirm redirect URIs, app owners, assignments, role mapping, break-glass controls, certificate expiry, support contacts, and restore/runbook status.

## 11. Concrete source-code touchpoints in this repository

Expected areas to change during implementation (exact filenames may change as modules are organized):

- `frontend/package.json` and lockfile: add/pin MSAL Angular/browser dependencies.
- `frontend/src/app/app.module.ts` or a dedicated auth module: MSAL providers, guard/interceptor configuration.
- `frontend/src/app/auth.service.ts`: replace fabricated local session with MSAL account state.
- `frontend/src/app/auth.interceptor.ts`: acquire and attach the API access token only to the API endpoint.
- `frontend/src/app/auth.guard.ts` and `app-routing.module.ts`: retain UI navigation guards, remove reliance on them for security, align route roles.
- `frontend/src/environments/environment*.ts`: tenant, SPA client ID, API scope, redirect configuration; never secrets.
- `backend/Atlashost/app.py` plus a new auth module: validation, principal context, decorators, CORS and explicit public route allowlist.
- Database schema/migration: immutable external identity mapping and uniqueness constraints.
- IIS `web.config` / ARR configuration maintained on the VM: proxy path, HTTPS/security headers, body/time limits, SPA fallback and API routing.
- Service environment/config: tenant, API audience, issuer, expected scope; secret-free where possible.

## 12. Completion definition

SSO is done only when: corporate sign-in works in production over HTTPS; Flask validates API access tokens and authorizes every sensitive route and object; old local login cannot bypass identity governance; all roles and identity mappings are approved; negative tests prove default-deny behavior; logs do not expose tokens; IIS/Waitress behavior is verified; the production pilot and rollback/recovery runbooks are signed off.

## Official references

- Microsoft, [MSAL Angular](https://learn.microsoft.com/en-us/entra/msal/javascript/angular/).
- Microsoft, [Application types and SPA authorization code + PKCE](https://learn.microsoft.com/en-us/entra/identity-platform/v2-app-types).
- Microsoft, [MSAL authentication flows](https://learn.microsoft.com/en-us/entra/identity-platform/msal-authentication-flows).
- Microsoft, [Restrict an app to a set of users](https://learn.microsoft.com/en-us/entra/identity-platform/howto-restrict-your-app-to-a-set-of-users).
- Microsoft, [Add app roles and receive them in tokens](https://learn.microsoft.com/en-us/entra/identity-platform/howto-add-app-roles-in-apps).
- Microsoft, [Security tokens and claims](https://learn.microsoft.com/en-us/entra/identity-platform/security-tokens).
- OWASP, [Session Management Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html).
- OWASP, [Authorization Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Authorization_Cheat_Sheet.html).
