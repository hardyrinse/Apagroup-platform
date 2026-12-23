# Data and HTTP reference

This reference describes Django browser forms, server-rendered HTML and downloads. The [guides](GUIDES.md) cover use in English and French. [Project setup](../README.md) covers the runtime. The app migrations are the authoritative schema. The [original design](APA_PLATFORM_ARCHITECTURE.md) includes proposed routes that differ from the implementation.

## Schema map

| Module | Relations and invariants |
|---|---|
| [Accounts](../accounts/models.py) | Django `User` has a normalized email as username. `Preference` holds locale, notification choice, contact, consent and a revocation generation. Each `Membership` links one user to one `Organization` with a role and active flag, unique per pair. `Challenge` holds a random nonce, code digest, purpose, expiry and optional destination. `AttemptBucket` counts attempts under keyed identifiers. |
| [Publishing and intake](../sitepages/models.py) | `Page` and `Taxon` have stable codes, EN/FR fields, version, active state and optional `Image`. A taxon can point to a parent and many industries. `Revision` stores author, reviewer, base version and bilingual payload. `Redirect` reserves old paths. `Country` uses a two-letter key and Africa flag. `Place` supports a same-country parent hierarchy. `Interest` is unique by organization and page. `Inquiry` stores contact or interest, consent version, owner, grant, follow-up and history. |
| [Client and casework](../cases/models.py) | A client organization owns many `Case` rows. Each holds one current assignment team, a main requirement, delivery details, optional budget, optimistic version, submission version and unique reference allocated at submission. `Item` holds extra lines. `Event` records actor, transition, time, text, release flag and optional milestone date. The assignment pins the latest applicable `Workflow` or the default rules. |
| [Suppliers](../suppliers/models.py) | One `SupplierProfile` per organization links to a registration country, many operating countries, capabilities and an optional reviewer grant. `Evidence` preserves the submitted profile snapshot. `Review` identifies the transition, actor, evidence and reason, unique by profile and version. `FollowUp` holds an internal task, owner, due date and outcome. |
| [Sourcing](../sourcing/models.py) | One case can carry several `RFQ` records. Each revision has its own terms, criteria, timing, `Lot` rows and optional predecessor. Each supplier organization gets at most one `Invitation` per revision. It contains the versioned draft and can have one `Quote` with a UUID receipt. A `Line` is unique per quote and lot. `Evaluation` stores a recommendation, optional offer, rationale and subsequent internal decision. |
| [Documents](../core/models.py) | `Document` stores a UUID, owner, original name, status, creation time, digest and bytes. Parent content type, parent ID, classification and version identify a unique record. The generic parent is resolved in application code. Public images are stored separately. |
| [Operations](../operations/models.py) | `AuditEvent` indexes actor, action, target and time. `Policy` controls notification behavior. `Delivery` is unique by membership, role, channel, event, resource, object ID and template version. A sent app delivery is the inbox entry. `DailySummary` stores one aggregate per staff team and UTC day. |

## Browser contract

- Prefix the paths below with `/en/` or `/fr/`, including trailing slashes. `GET /` redirects by language. Global endpoints include `GET /robots.txt`, `GET /sitemap-en.xml`, `GET /sitemap-fr.xml` and `GET /healthz/`. Health returns JSON `{"status":"ok"}` after a database query. It does not test mail, scanning or worker health.
- GET the form first. Retain session and CSRF cookies. POST the hidden `csrfmiddlewaretoken` and any current `version` with the named fields. Use URL-encoded form data or multipart for files. Repeat keys for multiple selections. A checked checkbox normally posts `on`. A row ID or reference alone carries no permission.
- Use ISO dates `YYYY-MM-DD` and UTC timestamps `YYYY-MM-DDTHH:MM` for procurement cutoffs. Use decimal strings for quantities and prices. Submitted text stays in the language supplied. A language change selects an interface translation.
- Successful writes usually redirect with 302. Follow the redirect and inspect the returned state, messages and any receipt. Form errors can return 200 with field errors, 400 or 422. A stale case, supplier or inquiry can return 409. Reload before retrying. Other transitions can show a validation message in HTML. Access failures may redirect to sign-in or yield 403/404. Expired verification links yield 400. Account throttling yields 429. Report the response `X-Request-ID` when available without including private data.
- `page` is one-based. Typical sizes are 12 public entries, 20 queue rows, 24 editorial entries, 25 case events or report rows and 40 audit events. Supplier evidence uses `batch` for groups of ten.

## Public and identity endpoints

| Path | Method and fields |
|---|---|
| Section and detail pages | GET by [localized paths](../sitepages/paths.py). Services accept `q`. Service, industry, opportunity and insight details add a localized slug. `illustrations/{uuid}/` serves a published WebP. |
| `request/` or `demande/` | GET with optional active `category` code. Redirects to case creation through login if needed. Example `/fr/demande/?category=F04`. |
| `contact/`, `partnerships/` or `partenariats/` | GET/POST `organization, email, message, consent`. An open opportunity detail accepts supplier POST to record interest. |
| `accounts/register/`, `accounts/reset/` | GET/POST email. Registration additionally requires `organization, role, notice`. Public roles are `client` and `supplier`. The response avoids confirming account existence. |
| `accounts/login/`, `accounts/confirm/{nonce}/` | GET/POST `email, password`. Optional query `next` is a local EN/FR path. Confirmation takes `code` and for enrollment/reset also `new_password1, new_password2`. Staff login uses the initiating session. |
| `portal/`, `accounts/settings/` | GET role links or preferences. POST settings with `first_name, last_name, title, phone, locale, email`. Here `email` is a checkbox for operational messages. |
| `accounts/password/`, `accounts/switch/`, `accounts/logout/` | GET/POST password change with `old_password, new_password1, new_password2`. POST `membership` to switch. POST to log out. |
| `accounts/access/`, `accounts/access/invite/` | Admin GET filter `q, role, state`. Invite via GET/POST `email, organization, role, locale`. |
| `accounts/access/{user_id}/` | Admin POST `action, reason`. Use `recover`, `suspend`, `activate`, `grant` with organization ID, `revoke` or `restore` with membership ID, or `role` with membership and staff role. |

## Private endpoints by role

Every private module uses the active membership. Account and grant changes invalidate stale sessions. The system administrator role does not confer procurement, evidence or editorial privileges. Public role codes are `client` and `supplier`. Staff codes are `officer`, `evaluator`, `approver`, `verifier`, `editor`, `business`, `analyst`, `auditor` and `admin`.

| Role and path | Contract |
|---|---|
| Client and assigned staff · `cases/` | GET `status` filter. Eligible officer POST `claim={case_id}` to claim unassigned intake. Evaluator and approver detail links lead to assigned consultations. |
| Client · `accounts/organization/` | GET/POST the active organization profile using `name, contact, email, country, department, address, version`. Stale updates return 409. |
| Client · `cases/new/` | GET optional `category`. POST to create an incomplete draft. Main fields are `category, description, quantity, unit, country, place, destination, due_date, budget, currency, upload`. Currency required for a budget. |
| Client · `cases/{id}/` | GET review or `?edit=1`. POST `version` and `action=save` with draft fields, `line` with description, quantity and unit, `remove` with item ID or `submit` with `confirm=on`. The original submission version can be retried for the same reference. |
| Officer · `cases/{id}/` | POST versioned actions `review`, `clarify`, `assign`, `start`, `note`, `instruction`, `plan`, `delivery`, `exception`, `complete`, `close` as state permits. Assignment takes `kind` (advisory or sourcing), optional `assignment_country` and membership IDs `officer, evaluator, approver`. Sourcing requires three distinct actors. Use `text` for explanations, `date` and optional `release` for milestones. Internal notes, instructions and milestones can take an `upload`. |
| Client or handling officer · `cases/{id}/` | POST `version` and `action=message` with text or `file` with upload. Cancellation requires a reason in `text`. Client `reply` returns a clarification to review. Client `feedback` records a completion review. Clients see released events only. |
| Admin · `cases/workflows/` | GET history. POST `kind, require_plan, require_instruction, require_feedback` to publish rules for subsequent assignments. |
| Admin · `cases/areas/` | GET areas by optional country. POST `country, parent, kind, name_en, name_fr` to add a bilingual administrative area. Any parent must be in the same country. |
| Supplier · `relations/` | GET current dossier, `?edit=1` to edit. POST versioned `save` with `contact, email, phone, registration_country, registration_number, registered_address, countries, capabilities, scope, manufacturing, manufacturing_countries, distribution, experience`, `submit` with `description, confirmed` and at least one of `file, company_profile, license, certificate`. Supply `certificate_scope, valid_until` where applicable, or `revise` with `confirm` to relinquish verification and reopen the profile. |
| Officer or verifier · `relations/` | GET `q, country, manufacture, capability`. Officers see verified profiles. Verifiers can filter `status` and claim eligible dossiers outside their own organizations. |
| Verifier · `relations/{profile_id}/` | POST versioned `claim` before accessing evidence. Use `decide` with `decision, reason, checked` for verification, rejection or suspension. Use `followup` with `task_action, due`, and `complete` with `task, outcome`. |

### Sourcing and files

| Role and path | Contract |
|---|---|
| Assigned team or verified supplier · `sourcing/` | GET assigned consultations or issued invitations. Staff GET `sourcing/case/{case_id}/` for an assigned sourcing case. |
| Officer · `sourcing/case/{case_id}/new/`, `sourcing/rfq/{id}/revise/` | GET/POST `terms, criteria, closes, opens, recipients, attachment`. Recipients are eligible supplier organization IDs. Include Django formset counts and `form-{n}-description`, `form-{n}-quantity`, `form-{n}-unit` for 1–50 lots. A revision requires `reason`, supersedes the old revision and needs new approval. No changes to an issued consultation once closed. |
| Assigned staff · `sourcing/rfq/{id}/` | GET terms and receipt metadata. POST `version, action`. Approver `approve`, officer `issue`, evaluator `open` after both cutoffs, evaluator `evaluate` with `reason`, optional `proposal` receipt UUID and `attachment`. Approver `return` or `accept` with reason. Officer `archive`. Returned evaluations can be revised. Acceptance records an internal decision only. |
| Invited supplier · `sourcing/invitation/{id}/` | GET own offer, terms and receipt. POST `action=save` with `version, currency, tax, freight, lead_days`, each `price_{lot_id}` and optional `origin_{lot_id}, manufacture_{lot_id}, notes, attachment`. Then POST only `action=submit`, the saved `version` and CSRF token. |
| Authorized reader · `files/{uuid}/download/` | GET a cleared file as an attachment. Parent, assignment, state, release and integrity checks apply on retrieval. Access denied or unavailable files return 404. |

A supplier with a member involved in the case cannot submit. Submission checks database time after acquiring locks and requires an instant strictly earlier than `closes`. Once accepted, the same authorized actor retrying the same saved version gets the original receipt. No replacement is available. Totals are sums of quantity times unit price in the submitted currency. Freight and tax are separate terms.

Staff cannot read sealed offer contents. The assigned evaluator can compare after explicit opening. The assigned approver can compare in review, decided and archived states. These rules also gate evaluation files and the latest submitted offer attachment. A handling officer sees only the latest draft specification after submission. Clients retain the previous versions. A client can download shared case records and released event attachments. A verifier needs the assigned grant and no conflicting supplier membership to download evidence.

### Editorial, commercial and operational modules

| Role and path | Contract |
|---|---|
| Editor · `site-editor/` | GET `section` (page, taxon or revisions) and `q`. GET/POST `new/{kind}/`, `edit/{target}/{code}/` or `revise/{revision_id}/` below this root. Use `version`, paired `name_*`, `body_*`, `slug_*`, `seo_*` fields ending in `en` and `fr`. Optional `picture` requires both `alt_*` values. JPEG/PNG up to 5 MiB and 16 megapixels is converted to WebP. |
| Editor · `site-editor/revision/{id}/` | GET preview. POST author `action=submit`. Another editor posts `action=return` or `action=release` with `reviewed_en=on` and `reviewed_fr=on`. Base version must still match. Releasing an inactive item withdraws it. The private image preview route is `site-editor/preview/{uuid}/`. |
| Business development · `business/` | GET assigned work by `status` or `kind`. POST `claim/` for the oldest eligible inquiry. GET/POST `new/` with organization, email, message and consent. GET/POST `{id}/` with `version, owner_grant, status` and `next_action, due_date` or a final `outcome` when closing. Reassignment stays within the team. |
| Any member · `operations/` | GET accessible app notifications. POST `read={delivery_id}` to mark a current entry read. |
| Admin · `operations/system/` | GET account counts, queue and service status. POST `version, mail, daily_summary, lead_hours, reminder_en, reminder_fr`. Separate POST `replay={failed_id}` to requeue one failed job or `rescan=1` to request a blind quarantine scan when the scanner is configured. |
| Analyst · `operations/reports/` | GET `start, end, country, client, status, activity, supplier, industry`. Add `format=csv` for a freshly authorized CSV with filters, totals and all matching case rows. |
| Auditor · `operations/audit/` | GET with optional `action` for redacted activity. No attachment or quotation content. |

Editorial targets are `page` and `taxon`. Editorial kinds include insights, opportunities, division, industry, category, subcategory, product, equipment, professional and classification. Pages support additional menu/footer links. Posts take attribution, publication date, a required HTTPS source for insights and a UTC deadline for opportunities. Non-root taxonomy items need an active parent. Move active children before retiring a parent.

The analytics period is inclusive and in UTC. It filters team requests by submission and supplier profiles across the directory by creation. Country filters use client delivery and supplier operating countries respectively. Supplier and industry filters restrict the supplier cohort. Client, status and activity (active, complete, pending or quoted) restrict the case cohort. Distinct supplier counts can overlap across countries or industries. Quotations count against issued, non-superseded consultations. Rows sort by latest case update and include counts of consultations awaiting opening and quotations received. Elapsed days use whole days from submission to completion. Hours to first current RFQ measure submission to the earliest issue still in force, rounded to two decimal places. CSV downloads include budget currency and omit budget and offer amounts.

`python manage.py process_jobs` schedules reminders and drains a batch. Add `--watch` to poll. Each delivery checks current permissions and preferences again. Mail carries an `X-APA-Delivery` ID for downstream deduplication. SMTP can still duplicate a message if delivery succeeds but confirmation is lost. Failed sends retry after two and four minutes before manual replay is needed. Registration and sign-in codes use direct security mail. Daily summaries, when enabled, retain UTC team counts and the interface displays the latest seven generated snapshots.

## Example browser exchange

A client opens `GET /fr/demande/?category=F04`. After authentication the draft page receives the selected code. With the client's session cookie and the form's CSRF token, a synthetic request can post the following URL-encoded body to `/fr/cases/new/`. Substitute a current or future date at execution time.

```text
action=save&category=F04&description=Commutateurs&quantity=3&unit=pieces&country=KE&destination=Nairobi&due_date=2030-05-02&csrfmiddlewaretoken=FORM_TOKEN
```

Follow the returned case location. The client can review the same numeric ID at `/en/cases/{id}/`. Read the saved version from that form. After user confirmation, POST to the detail URL.

```text
action=submit&version=SAVED_VERSION&confirm=on&csrfmiddlewaretoken=FORM_TOKEN
```

Follow the redirect and verify the displayed reference and submission time. A 409 requires reopening the saved draft. A 422 calls for correcting the indicated field or file. Keep private request text out of query parameters and logs.
