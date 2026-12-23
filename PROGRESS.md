# Development log

| Date and phase | Completed and evidence | In progress and remaining | Blockers, dependencies and approvals | Decisions and next runnable step |
|---|---|---|---|---|
| 2026-12-19 · 1 | Inspected all ten handover files, no source, CI, dependencies or tests at 41b1143. Git read, fsck, document links and Node/TypeScript smoke passed. Created develop from main and codex/platform. | Building bilingual modules and acceptance checks | Original master attachment absent. D13–D16 apply. | D17. Run migrations and seed once model integration is complete. |
| 2026-12-23 · 2–7 | Recovered the implementation, preserved the complete master prompt, pushed the website, identity, portals, procurement, operations and integration tests to codex/platform. | Release checks, packaging and restore rehearsal | Public material, processing policy, production host and integrations require clearance. | Update notification link assertion to match the localized inbox and rerun both DB suites. |
| 2026-12-23 · 7–8 | Verified 72 tests per database, SQLite and PostgreSQL recovery, bilingual Chromium journeys and Compose health. Updated scanner adapter and production Compose specification. | Rehearsing the production app tier against isolated PostgreSQL. | No live mail, scanner or external deployment. | Finish release runbook and reconcile CI on PR #1. |
| 2026-12-23 · 8 | Recovered all local changes and pushed 33956ec. Production Compose ran privately with migrations, Gunicorn, worker and PostgreSQL. Verified both languages, HTTPS redirects, anonymous report denial and five hashed assets. The [code checkpoint CI](https://github.com/hardyrinse/Apagroup-platform/actions/runs/51459441600) passed. | Release documentation and acceptance evidence recorded. | [Release gates](docs/BLOCKERS.md) remain. No production traffic, credentials or outbound mail used. | Recheck the latest PR status and use the following resume sequence. |

## Resume without starting over

1. Check `git status -sb`, `git log -5 --oneline` and `gh pr view 1`. Use the existing checkout. The implementation is on `codex/platform` targeting `develop` in [PR #1](https://github.com/hardyrinse/Apagroup-platform/pull/1). Preserve any newer edits.
2. Use `./deploy/local ps` to check services. If absent, follow the [local bootstrap](README.md). Never assume the previous processes, local mail or databases survived a session interruption.
3. Run `gh pr checks 1` and the affected tests. Compare against [the acceptance evidence](docs/TEST_RESULTS.md). Address any regression first. Check [the backlog](docs/DEVELOPMENT_BACKLOG.md) for remaining work.
4. In an authorized staging environment, verify real scanner and mail adapters with controlled recipients before admitting participant data. Until those services are available, continue private usability and capacity testing. Preserve the release boundaries in AGENTS.md.
