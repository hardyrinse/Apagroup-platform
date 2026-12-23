# Development backlog

See [the report](TEST_RESULTS.md) for what was exercised and [release gates](BLOCKERS.md) for dependencies outside the codebase.

| Priority | Remaining activity | Acceptance evidence |
|---|---|---|
| Before public intake | Apply reviewed EN/FR legal, supplier and privacy copy in the publishing workflow and update consent versions when required. | Two-editor review, publication history, both locales crawled, new consent versions recorded |
| Before live transactions | Test the approved SMTP provider, rate limits behind the chosen proxy and ClamAV in a private staging environment. | Verified enrollment, password recovery, scheduled messages, quarantine and replay without leaking user data |
| Before launch | Rehearse restore under production-equivalent traffic with mail disabled and measure recovery times. | Encrypted restore evidence, file and ledger reconciliation, monitoring alerts, authorized rollback plan |
| Before launch | Perform screen-reader and manual bilingual review of private forms, reports and long comparisons, and concurrency/load tests at representative volumes. | Documented accessibility and performance findings, repaired regressions and user sign-off |
| Policy dependent | Extend assignment cardinality or support distinct technical and financial envelopes if applicable. | No mixed visibility across teams, disciplines, versions or opening times |
| Policy dependent | Implement retention and closure automation after approval of rules and exceptions. | Holds override deletion and approved actions are scoped, logged and reversible where required |
| Operational improvement | Expand configurable mail templates, publication of fixed navigation and workflow text, and country-specific formatting based on approved regional needs. | Translation and publication tests, safe defaults and no modification to submitted procurement text |

Use the existing checkout and the feature branch. Preserve the master prompt and all prior handover material. Record each change with tests in PROGRESS.md and refresh this list after acceptance.
