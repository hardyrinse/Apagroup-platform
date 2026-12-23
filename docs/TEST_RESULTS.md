# Technical report • 23 December 2026

The platform runs privately on the packaged web and worker stack. This report describes development and release rehearsal evidence. Production launch is subject to the [release gates](BLOCKERS.md). The baseline was a documentation-only repository at `41b1143`. The [master development prompt](APA_MASTER_DEVELOPMENT_PROMPT.md) and prior handover are preserved.

## Reproducible checks

| Phase | Evidence | Result |
|---|---|---|
| 1 · Assessment | Git inventory, handover review, architecture and workflow decisions D17–D21 | Local SQLite and PostgreSQL deployment paths documented |
| 2 · Site | Directory seeds, publishing tests and sitemap crawl | Both languages, 14 sections including request handoff, 306 canonical pages, 12 divisions, 121 categories and seven industries |
| 3 · Data and identity | Migrations, repeat seed, accounts and workspace tests | Passed on SQLite and PostgreSQL, including authorization and private attachments |
| 4 · Portals | Cases and suppliers suites, Chromium enrollment | Drafts, role separation, review, messaging, file history and submission tested. Supplier and staff journeys use Django clients |
| 5 · Procurement | Sourcing concurrency and two cross-module journeys | One advisory case tested separately. Sourcing through closure passed in both languages |
| 6 · Administration | Accounts, publishing, business, operations and workspace suites | Role landings, publishing, reports and worker exercised. Live integrations remain open |
| 7 · QA | Ruff lint and formatting, mypy, full suites, pip check and pip-audit | 75 tests passed on SQLite and the same 75 on PostgreSQL, zero failures or skips. Type checks passed on 96 source files. No known vulnerabilities reported in the updated pinned lists at check time |
| 8 · Release | Production Django checks, fingerprinted assets, image build, Compose startup and recovery | Both application configurations ran on loopback. Production settings used a disposable PostgreSQL database, proxy headers, synthetic host and inactive external services |

The [GitHub Actions run for the code checkpoint](https://github.com/hardyrinse/Apagroup-platform/actions/runs/51459441600) passed both platform and dependency jobs. See [CI configuration](../.github/workflows/quality.yml) for commands. The [setup guide](../README.md) reproduces local checks. Use [deployment instructions](DEPLOYMENT.md) before any release.

## Acceptance evidence

| Scenario | Observed behavior and scope |
|---|---|
| T01 | [Public routes](../sitepages/test_public.py) exercised both sitemaps, canonical and alternate metadata, internal navigation, consent, inquiries, interest, category handoff and 54 African country codes. Legal pages await approved copy. |
| T02 | [Identity](../accounts/tests.py) covered registration, verification, recovery, staff challenge, expiration, account suspension, membership changes and organization switching. Verification mail stayed local. An authenticated STARTTLS [test sink](../qa/smtp.py) received both locales. Three proxy checks covered peer selection, malformed headers, separate client buckets and a shared account limit. |
| T03 | [Cases](../cases/tests.py) and [browser QA](../qa/browser.py) covered F04 selection, a French or English draft, text attachment, language switch and submission. The Django test retried the submission and verified a single reference and receipt event. |
| T04 | [Supplier tests](../suppliers/tests.py) covered multiple evidence files, rejection, resubmission, verification, suspension and conflict checks. No supplier gained approval by registering. |
| T05 | [Integrated journeys](../core/test_journey.py) used nine scoped identities, including an unrelated client and an uninvited verified supplier. Private records, notices, exports and attachments remained restricted. |
| T06 | [Sourcing](../sourcing/tests.py) exercised concurrent offers, exclusive closing and idempotent retries with a controlled clock and no worker. The two database engines were tested separately. |
| T07 | Receipt metadata stayed distinct from prices, notes and documents. Review access was tested before and after explicit opening. This is application-level sealing. |
| T08 | Two original offers in USD and XOF, evaluation return, revision, internal approval, independent instruction, delivery, feedback and closure passed. The client saw only released progress. |
| T09 | [File tests](../core/test_workspace.py) exercised bad types, size, missing scanner and simulated ClamAV socket responses. Case, supplier and sourcing tests exercised versioning and revocation. A separate [offline ClamAV integration](../qa/clamav.py) exercised clamd 1.5.5 with a single harmless test signature. It allowed ordinary and 5 MiB files, quarantined the marker and failed closed when stopped. Production signatures and permissions remain unverified. |
| T10 | [Publishing](../sitepages/test_publishing.py) tested second-editor review, archival, aliases, reseeding, taxonomy cycles, scheduled content, private previews and image processing. |
| T11 | [Operations](../operations/tests.py) exercised failure, bounded retry, replay, preferences, changed deadlines, team summaries, permission revocation and deduplication. No live provider was contacted. |
| T12 | The same suite checked CSV escaping, filtered totals, UTC periods, supplier grouping, report authorization and paging. Query counts for 151 cases were within one query of the one-case baseline. |
| T13 | Chromium exercised navigation by keyboard, Escape focus, zoom, 320/390/768/1024/1440 px widths and both languages. A failed language switch preserved data for retry. [English desktop](evidence/en-1440.png) and [French mobile](evidence/fr-320.png) are captured examples. The [axe-core runner](../qa/accessibility.py) reported no automated WCAG A/AA violations on 36 public and account samples plus ten verification, request, draft, submission and portal states in Chromium. Screen-reader and field testing remain open. |
| T14 | [Recovery runner](../qa/recovery.py) performed an isolated SQLite restore. A separate PostgreSQL pg_dump and pg_restore rehearsal used two isolated databases. Each verified file integrity, permitted and denied retrieval, zero repeated deliveries and a second full procurement journey after restoration. |

The local Chromium sample measured homepage load events from 53 to 442 ms with zero observed layout shift across ten captures. With 120 ms simulated latency and 1.6 Mbit/s downstream, the cold French contact page loaded in 606 ms. Retrying the language switch after an injected disconnection took 272 ms. These are synthetic observations. They do not establish field Core Web Vitals or WCAG conformance.

## Issues found and corrected

The first full run exposed an invalid bound GET form, an ambiguous French fixture, and PostgreSQL transaction closure during worker tests. Later checks caught a stale email link expectation, a mobile layout shift and a dependency advisory. The corrected suites passed. The browser and integration suites have different scope. Browser automation covers the client path. Server-side integration tests cover the complete multi-role procurement cycle.

The isolated production configuration served both homepages, both directories, login forms and five hashed static assets. The simulated proxy received an HTTPS redirect for an insecure request, login redirects for private workspaces, and HTTP 403 for anonymous reports. Migrations were current and the worker polled successfully. This did not test DNS, public TLS termination, external mail delivery, live scan signatures, production scale or external publication.

A [bounded public read](../qa/public_read.py) against the rebuilt production Compose image at code checkpoint `fd5d366` fetched all 306 distinct routes across the two sitemaps. Every page returned 200 with the expected language. With eight concurrent requests on loopback the run took 4.84 seconds, with median 116 ms, p95 182 ms and maximum 371 ms. This samples origin performance without public TLS, assets or authenticated writes. It is unsuitable for sizing production infrastructure.
