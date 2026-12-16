# Application architecture and operating rules

## Choose after inspection

Keep a sound existing stack. For an empty repository, a practical default is a modular TypeScript application with Next.js, PostgreSQL, a maintained authentication library, private object storage and a separate worker using a transactional outbox. This keeps public rendering and authenticated workflows together while isolating slow tasks. Confirm runtime, worker support, migration tooling and hosting before committing. A static host alone cannot run these workflows.

Use shared domain services behind server actions or versioned endpoints. A request passes through identity, active membership, resource scope, state policy and schema validation before a transaction writes records, history and pending events. Workers deliver committed events. Never rely on a menu or client flag for access. Cache published content by locale and revision only. Keep confidential responses out of shared caches.

## Data model

Use stable IDs, foreign keys, created/updated timestamps, optimistic versions and unique constraints. Keep human-readable references separate from authorization. The following are logical records, adaptable to the chosen ORM.

| Module | Records and relationships | Integrity rule |
|---|---|---|
| Identity | User, session, organization, membership, role, grant, preference | Unique membership per user and organization. Recheck active scope on every action |
| Directory | Taxon, parent, type, translation, alias, industry mapping | Stable code, unique locale slug, acyclic parents, archived records retain historical links |
| Geography | Continent, country, administrative unit, address, coverage | Unit has country, local type and optional parent. Validate parent country and cycles |
| Client | Request, line, destination, attachment, thread, message | One owning organization. Persist submitted specification revisions and separate internal notes |
| Supplier | Profile, capability, coverage, evidence, review, engagement, interest | Review references exact evidence versions, reviewer, date and reason |
| Sourcing | Assignment, staff assignment, shortlist, RFQ, lot, invitation, amendment | A request can have several assignments and RFQs. Unique invitation per RFQ revision and supplier |
| Offers | Quote, revision, line, receipt, opening event | Bind offer to invitation and RFQ revision. Preserve immutable submissions |
| Review | Criterion, evaluation, comparison, recommendation, internal decision | Record criteria version, evidence, reviewer and reasons. Changes require a new revision |
| Delivery | Milestone, delivery record, authorized contract attachment, completion review | Publish selected progress separately from internal history |
| Content | Page, article, opportunity, media, menu, translation, revision, inquiry, follow-up | Per-language publication status, publication history and assigned inquiry owner |
| Operations | Workflow definition, transition, event, notification, job, report, audit event | Pin active cases to a workflow version. Uniquely identify deliveries and retries |

Seed all 54 African countries with maintained country identifiers and EN/FR names. Test the expected set, uniqueness and an international extension. Permit optional levels from region/province through district/city to delivery site. Support multiple supplier operating countries separately from registration country, service area, origin, manufacture, assignment and delivery. Do not require a universal postcode or province.

Store amounts as exact decimals with currency codes, quantities with units and dates as local dates where appropriate. Store instants in UTC with the relevant named time zone. Display local formats and explicit deadline zones. Compare offers by lot, unit, tax basis, freight, lead time and currency. Keep currencies separate unless an authorized rate, source and effective date are recorded. Preserve originals.

## Access matrix

Deny by default. Combine capabilities with membership, assignment, document classification and workflow state. A user switching organizations must lose the previous scope, including cached views.

| Actor | Allowed within scope | Excluded by default |
|---|---|---|
| Visitor | Read published content, submit validated inquiries | Private profiles, offers and attachments |
| Client member | Own permitted requests, shared messages, files, progress and history | Other organizations, shortlist notes and raw bids |
| Supplier member | Own profile, evidence, interests, invitations, draft offers and receipts | Other bids, private client files and internal reviews |
| Verification officer | Assigned supplier evidence and reasoned review | Pricing and self-verification |
| Procurement officer | Assigned intake, shortlist, invitations, milestones and released records | Sealed contents and unassigned cases |
| Evaluator | Assigned opened offers and criteria within discipline | Premature access or release of a decision |
| Internal approver | Review submitted recommendations, return or record decision | Official award or changing source bids |
| Editor / business development | Published assets and drafts / assigned inquiries respectively | Procurement files through CMS or media search |
| Analyst / auditor | Specifically granted reports / redacted activity respectively | Unrestricted exports and raw attachments |
| System administrator | Accounts, grants, settings and backup operations | Implicit permission to read quotes or grant oneself case access |

## Workflow defaults

Make transitions configurable by assignment type. Validate permitted source state, actor, required evidence and version. Record previous and next states, actor, reason and time. Configuration cannot bypass confidentiality or create an award.

- **Request** — Draft → Submitted → In review → Assigned → In progress → Completed → Closed. Allow a reasoned clarification loop and cancellation. Drafts permit missing fields. Submission requires an organization, category, description, quantity/unit where applicable, destination and timing. Budget is optional and requires currency when entered. Confirm before submission. Generate one reference, queue item and receipt atomically. An advisory assignment may skip RFQ stages.
- **Supplier** — Registered → Documentation submitted → Under review → Verified or Rejected. Verification requires a documented check. Allow reasoned suspension and resubmission for renewed review. Preserve history. An interest record cannot create an invitation. Check active eligibility again at submission.
- **RFQ** — Draft → Approved for issue → Open → Closed → Opened for evaluation → Evaluated → Internal review → Decision recorded → Archived. Include specification versions, lots, selected recipients, issue and closing times, opening policy and response tracking. Record amendments and notify affected invitees. Never silently change submitted terms.
- **Delivery** — Track planned and actual milestones, exceptions, supporting documents and completion. An internal recommendation alone cannot initiate a binding order. Record any independently authorized instruction before tracking its fulfillment.

### Submission and opening

Use a transaction and authoritative database time. Lock or conditionally update the relevant state. Verify the invitation, current revision, organization, active status, required lines and cleared files. Accept only while open and strictly before closing. Scope idempotency keys to actor and operation. A retry of the same accepted payload returns the same receipt, including after close. Reject conflicting reuse. Preserve original timestamps.

Default to sealed offers. Until authorized opening, staff see only permitted receipt metadata. Suppress values, filenames, previews, search snippets, exports, logs, notifications and evaluation access. Suppliers retain access to their own permitted records. Enforce closure by time even when a worker is delayed. Opening requires the configured time, closed state, explicit permission and an audited event. Separate technical and financial access when configured. Record comparisons, rationale, returns for revision and internal approvals. Do not describe application access controls as independently certified sealing.

## Interface examples

Adapt route syntax to repository conventions. Document each actual contract, scope, examples, pagination and error codes.

| Operation | Expected effect |
|---|---|
| POST /requests, PATCH /requests/{id} | Create or version-check a draft and return its saved revision |
| POST /requests/{id}/submit | Return a stable reference and receipt |
| POST /suppliers/{id}/reviews | Require review permission and evidence references |
| POST /rfqs/{id}/issue | Freeze current specifications and create invitation events |
| POST /invitations/{id}/quotes | Validate deadline and return an opaque receipt |
| POST /rfqs/{id}/open | Enforce opening policy and audit access |
| POST /assignments/{id}/decisions | Record internal outcome with rationale |
| GET /files/{id}/download | Recheck parent and file permissions before streaming |
| POST /reports | Persist allowed filters and reauthorize generation and retrieval |

Return stable error codes with localized messages. Distinguish invalid fields, expired sessions, denied access, version conflicts and throttling without disclosing hidden objects.

## Files, security and privacy

Use a maintained identity system, secure password hashing, verified registration, expiring single-use resets, session rotation and revocation, secure cookies, CSRF controls, throttling and privileged MFA support. Validate server inputs, parameterize queries, sanitize rich text and encode output. Keep secrets in runtime configuration. Return safe errors with correlation IDs.

Use private storage for profiles, credentials, licenses, specifications, RFQs, bids, evaluations, contracts, deliveries and reports. Validate size, extension, signature and type. Generate opaque keys. Quarantine pending checks, integrate malware scanning where available and document any missing scanner. Never mark unchecked content clean. Track owner, parent, classification, hash, version, upload time and access events. Recheck permission on every download. Keep public media in a separate collection.

Minimize data collection. Record notice versions and consent where applicable. Configure jurisdiction-specific retention, holds, account closure and reviewed deletion procedures. Protect backups, test restoration of data and files together and restrict audit access. Monitor failed jobs, latency, overdue tasks and backup health without logging sensitive payloads.

## Automation

Write outbox events in the business transaction. Deduplicate by event, channel, recipient and template version. Resolve permissions, notification preferences and locale at delivery. Use bounded retries, a failed-job queue and audited replay. Recalculate reminders after changed deadlines. Cancel stale jobs. Link to authenticated records without attaching sensitive material.

Support registration, request receipt and routing, supplier evidence and quote receipts, assignments, document alerts, status changes, approaching deadlines, overdue tasks, scheduled reports and operational summaries. Deliver in-app and by configured email. Administrators may configure safe triggers, recipients, intervals and bilingual templates. No rule may approve an award, verify evidence or send an unconfirmed decision.
