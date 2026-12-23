# Decision register

Initial handover · 14 December 2026. “Required” records the owner’s brief. “Proposed” records a reversible implementation choice. “Open” identifies missing evidence or a production decision. Continue independent development using safe defaults.

| ID | Status | Decision and consequence |
|---|---|---|
| D01 | Required | Deliver the public website and full procurement operations in one platform. All eight phases are in scope |
| D02 | Required | EN and FR cover every interface, notification, report and generated label. Preserve workflow state across language changes |
| D03 | Required | Start with 12 editable divisions and the supplied categories. Support all 54 African countries and extension beyond Africa |
| D04 | Required | Separate registration, documented verification, invitation, evaluation and internal approval. No automatic commercial decision |
| D05 | Required | Scope confidential records by role, organization, assignment and time. Maintain activity and audit history |
| D06 | Required | Use the specified six brand colors and a responsive professional design. Suggested homepage wording remains editable |
| D07 | Required | Inspect before choosing technology, preserve useful work, test continuously and observe the authorization limits in AGENTS.md |
| D08 | Confirmed | Use [APAGROUP_MASTER_CORPORATE_REFERENCE.md](APAGROUP_MASTER_CORPORATE_REFERENCE.md) as the APA Group corporate reference. |
| D09 | Proposed | For an empty repository use a modular application, relational database, private storage and worker. Reassess after inspecting hosting |
| D10 | Proposed | Use paired routes, saved preference then browser language then English fallback. Keep one implementation and stable translation IDs |
| D11 | Proposed | Seal quotations by default, use exclusive closing time and explicit audited opening. Disable post-submission replacement unless a version policy is approved |
| D12 | Proposed | Use draft copy, sample journeys and synthetic fixtures only in development. Keep unreviewed material out of production |
| D13 | Open | APA management to verify legal name, contact channels, domain, logos, imagery rights and public references. Omit unsupported claims |
| D14 | Open | Procurement lead to confirm evidence criteria, invitation eligibility, reviewers, thresholds, amendments, opening procedures and exceptional cases before real use |
| D15 | Open | Responsible business and legal reviewers to confirm privacy, retention, terms, supplier notices, regulated activities and jurisdiction-specific requirements before affected processing |
| D16 | Open | Technical owner to confirm hosting, database, private storage, mail, scanning, monitoring, recovery objectives and deployment authorization. Use local adapters meanwhile |

## Maintaining the record

Append dated decisions with ID, status, owner or source, reason, affected modules, alternatives considered and verification. Link superseded entries rather than erasing them. Update the affected specification, code, tests and progress together. Record actual authorization separately from a proposed setting.

### 2026-12-19 · D17 · Implementation choice (engineering)

After inspecting the documentation-only checkout, use Django 5.2 LTS on Python 3.12 with server-rendered templates, relational migrations, Django identity and a separate management-command worker. This implements D09 without a separate JavaScript framework or client API. PostgreSQL is the deployment target. SQLite IMMEDIATE transactions support a disposable local environment without external services. Store private file versions in the same transactional database for atomic local recovery. Separate public media. Use file mail in development. See [validation](TEST_RESULTS.md) for evidence and gaps.

### 2026-12-23 · D18 · Release engineering

Run the same image as a web server and separate job worker, with an explicit migration job. Keep the default rehearsal private and use PostgreSQL, external SMTP, a private scanner socket and a trusted TLS proxy for the production topology. See [deployment](DEPLOYMENT.md). This avoids duplicating releases for the web and worker processes.

### 2026-12-23 · D19 · Media processing

A fresh dependency check flagged Pillow 13.0.0 with CVE-2026-137940 and listed no fixed release. Replace the dependency with libvips through pyvips. Explicitly decode only JPEG or PNG, bound the pixel count, autorotate and resize, remove metadata and re-encode as WebP. Keep public editorial images separate from private document handling. The publication tests and the updated dependency check passed.

### 2026-12-23 · D20 · Procurement defaults

Use one assigned team per case with multiple RFQs and immutable revisions. Enforce an exclusive closing instant, separate authorized opening and internal approval, no exchange-rate inference and no automatic commercial action. The initial policy opens technical and financial information together. These are development defaults pending D14, tested in the [acceptance report](TEST_RESULTS.md).

### 2026-12-23 · D21 · Rate limits and release verification

Use the network peer for rate limits by default. Production may select one known proxy that replaces X-Real-IP. This prevents all visitors sharing an address bucket behind a trusted edge without allowing arbitrary forwarding chains. Account limits remain independent of the network. Exercise the optional configuration and the default with [identity tests](../accounts/tests.py). Keep the scanner, mail and accessibility test tools separate from runtime dependencies. Use a non-delivering TLS sink and network-isolated scanner to test protocols without involving participants.
