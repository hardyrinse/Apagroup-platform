# Implementation and acceptance plan

Work in order and continue across phase boundaries. Test each increment as it lands. The evidence below describes required future checks. No application tests have yet been performed by this handover.

## Eight phases

| Phase | Work | Exit evidence |
|---|---|---|
| 1 · Assessment | Inventory source, runtime, dependencies, hosting constraints, routes, user journeys, tests and gaps. Record decisions and initialize progress. | Baseline commands and results, target structure and migration strategy |
| 2 · Corporate site | Implement design tokens, navigation, 14 public sections, detail templates, responsive EN/FR rendering, SEO and forms. Start with a structured seed reader behind a replaceable repository interface. | Route crawl, screenshots, keyboard checks, locale and metadata tests. Track unconnected forms as incomplete |
| 3 · Data and identity | Create migrations, database-backed directory, geography, registration, login, recovery, grants, private files and audit services. Connect public forms. | Clean install, repeatable seeds, permission checks, persistent inquiries and authorized downloads |
| 4 · Portals | Implement client profiles, drafts, requests, history, messages and files. Add supplier enrollment, profile updates, evidence, verification, interests and submission tracking. | Two independent organizations of each type exercise allowed and denied paths |
| 5 · Procurement | Add triage, assignments, shortlists, RFQ versions, invitations, submissions, opening, comparisons, reviews, approvals, delivery and closure. | Complete a sourced case and an advisory-only case. Prove deadline and confidentiality rules |
| 6 · Administration | Deliver the eight modules below, bilingual CMS, reporting, configurable workflows, notifications and scheduled jobs. | Exercise scoped admin roles, publish a page pair, reconcile report totals, retry jobs without duplicates |
| 7 · QA | Run unit, integration, database, authorization, file, browser, localization, accessibility, performance and regression suites. Repair defects and rerun. | Actual results by command, screenshots, measurements, remaining limitations |
| 8 · Release preparation | Prepare environment, migrations, monitoring, backups, recovery, rollback, operating instructions and handover. | Rehearsed local or authorized staging install and restore, user guides, technical report and explicit external dependencies |

## Required administration modules

1. **Overview** — scoped counts of users, clients, suppliers by verification status, requests, active assignments, pending RFQs, received quotes, completed cases and recent activity. Drill into matching filtered records.
2. **Access** — client, supplier and staff accounts, membership, activation, suspension, password recovery, roles and permission changes with audit records.
3. **Content** — manage every public surface, media and translations. Create, edit, move, activate and retire divisions, industries, categories, subcategories, products, equipment types, professional services and classifications without a code change.
4. **Procurement** — queues, requests, assignments, RFQs, bids, evaluations, approvals, milestones, deliveries and linked records.
5. **Supplier relations** — contacts, countries, capability filters, certificates, verification history, past engagements and follow-ups.
6. **Business development** — contact, client and partner inquiries, commercial opportunities, owner, next action, due date and outcome.
7. **Analytics** — filter activity, supplier distribution by country and industry, client activity, request status, sourcing times and operational statistics. Export authorized rows with locale, period, filters, currency and generation time. Protect spreadsheets from formula interpretation. Define distinct counts for multi-country suppliers.
8. **System** — configuration, mail and integration settings with masked secrets, notification rules, translations, files, audits and backup status with permission-controlled operations.

## Acceptance scenarios

Use synthetic data, a controllable clock, isolated storage and a local mail sink. Repeat user-facing journeys in both languages. Test API policies directly as well as through the browser.

| ID | Exercise | Required observation |
|---|---|---|
| T01 | Crawl both locales, all services, menu, footer, contact, partner and opportunity actions | No dead links, dummy controls or missing translation keys. Valid canonical and alternate pairs |
| T02 | Register, verify, sign in, reset password, revoke membership and suspend an account | Expired tokens fail and stale sessions cannot retain revoked access |
| T03 | Start a network equipment request in French, save, switch to English, resume and submit twice | Category, files and values survive. One persisted request reference, queue entry and confirmation per recipient |
| T04 | Submit supplier evidence, reject with reason, resubmit, verify and suspend | Complete history. Registration and interest alone confer no verified status or quotation rights |
| T05 | Assign a case, invite supplier A, attempt access as supplier B and an unrelated client | No unauthorized detail, file, search result, message, notification or export |
| T06 | Send concurrent submissions before, exactly at and after closing with a delayed worker | Only eligible pre-close submissions accepted. Identical retries return the original receipt |
| T07 | Check sealed contents before opening, then open as authorized reviewer | No early disclosure via UI, API, files, reports, logs or jobs. Opening recorded |
| T08 | Compare two currencies, return an evaluation, revise and approve internally | Original offers preserved, no unsupported conversion or award. Only released milestones reach client |
| T09 | Upload mismatched, oversized and quarantined files, replace a version and revoke access | Invalid files rejected, protected versions retained, subsequent retrieval denied |
| T10 | Change a category, archive it, republish translations, repeat seed and migrate | Historical references resolve, editorial changes survive and public cache updates |
| T11 | Fail a delivery job, replay it, change deadline and switch preference | Single delivery per event/channel, correct locale, no stale reminder or confidential attachment |
| T12 | Reconcile dashboard and exported records against known fixtures | Filters, distinct counts, time zones and scope agree. Revoked users cannot retrieve old exports |
| T13 | Test keyboard, zoom, long French text, small phones and slow connections | Tasks remain usable, errors announced, no lost inputs. Record loading, layout shifts and interaction latency |
| T14 | Restore a disposable backup and rerun a full journey | Database and file versions agree, permissions persist and old notifications do not resend |

Use pagination and indexes for queues, directory search and reporting. Check query counts and slow paths with representative volumes. Optimize image sizes, fonts and client bundles. Separate laboratory results from field Core Web Vitals. Run project-specific lint, type checks, tests and production build. Document any unavailable check and its consequence.

## Operating documentation

Maintain README.md with actual install, environment, migration, seed, worker, test and build commands. Supply a secret-free environment example. Document the implemented architecture and folder structure, schema, API contracts, permission matrix, security controls, setup, monitoring, deployment, rollback, database and file recovery, changes and remaining requirements. Provide EN/FR client, supplier and administrator guides. Adapt filenames to existing conventions.

Use this PROGRESS.md record for each session.

| Date and phase | Completed and evidence | In progress and remaining | Blockers, dependencies and approvals | Decisions and next runnable step |
|---|---|---|---|---|

Finish with a technical report mapping each phase and T01–T14 to evidence. Identify live mail, storage, scanners, hosting, credentials, paid services, unapproved material and any other dependency still outstanding. The platform is complete only when all required journeys persist, enforce permissions, work in both languages and pass applicable checks. Distinguish development completion, release readiness and actual deployment.
