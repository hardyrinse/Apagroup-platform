# Deployment and recovery runbook

## Release model

Build one Linux container from the reviewed commit. The image runs Gunicorn and the job worker as UID 10001 using different commands. The release manifest starts a one-off migration job first. Static assets are compressed and fingerprinted at build time. PostgreSQL contains application data, document versions, publication media and the outbox. No application object bucket is needed.

[Local Compose](../compose.yaml) includes PostgreSQL and private file mail. [Production Compose](../compose.production.yaml) expects external PostgreSQL and SMTP, a local TLS proxy and a mounted ClamAV socket. It binds the app to loopback. Run the following procedure only on authorized infrastructure. Rehearse with a fresh database, non-delivering SMTP sink and synthetic users first.

## Build

From a clean checkout with Python 3.12 and Docker Engine on the target architecture, use the pinned runtime requirements. The wheel cache is optional. Populate it on a matching Linux host if the builder cannot reach PyPI. Use a fresh cache per dependency set.

```sh
python -m pip wheel --no-deps -r requirements.txt -w deploy/wheels
export APA_IMAGE="apa-platform:$(git rev-parse --short=12 HEAD)"
docker build -t "$APA_IMAGE" .
```

The image build validates production settings using generated values. It does not connect to mail or create a database. For multi-host releases transfer the built image through an approved private registry and record its digest alongside the migration plan and commit.

## Configure

Have the deployment service inject a protected environment file outside the checkout. Keep it accessible only to the operator. The [variable example](../.env.example) has no secrets. Do not expose configuration through logs or unredacted Compose output.

| Input | Requirement |
|---|---|
| SITE_URL | Single HTTPS origin, no path or trailing slash. Used for host checks, canonicals and email links. |
| SECRET_KEY | Unique high-entropy Django key of at least 50 characters. Share it across web workers and the scheduler. Rotate with a session invalidation plan. |
| PGDATABASE, PGHOST, PGPORT, PGUSER and PGPASSWORD | Dedicated PostgreSQL database. Limit access to the app tier. Restrict migration and backup rights. For remote connections require PGSSLMODE=verify-full and make the PGSSLROOTCERT path available inside the container. |
| EMAIL_HOST, EMAIL_PORT, EMAIL_HOST_USER, EMAIL_HOST_PASSWORD and DEFAULT_FROM_EMAIL | Approved STARTTLS service, port 587 by default. Validate sender domain, bounce handling and test receipt. Verification and password recovery send directly. Operational messages use the outbox. |
| APA_SCANNER_DIRECTORY | Host directory containing clamd.ctl, accessible to UID 10001. Compose mounts this directory read-only at /run/clamav. Set socket permissions for the app, keep signatures current and allow INSTREAM payloads of at least 5 MiB. Native installs may instead set APA_CLAMDSCAN to the clamdscan executable. |
| APA_CLIENT_IP_PROXY | Optional single immediate peer IP as seen by the app. Configure only for an isolated reverse proxy that overwrites X-Real-IP with the actual client IP. Never use a shared gateway address if other clients can reach the app through it. |
| APA_PORT | Host loopback port, default 8080. The internal port is 8000. |
| APA_HTTPS_SUBDOMAINS and APA_HSTS_PRELOAD | Opt-in only after domain-wide HTTPS review. Default HSTS applies to the host for one year. The build probes the opt-in settings with a synthetic domain. |

The production file sets APA_ENV=production and APA_TRUST_TLS_PROXY=1. Terminate TLS on the same trusted host. Forward only the approved Host, replace X-Forwarded-Proto with the actual scheme, strip untrusted forwarded headers and prevent direct external access to Gunicorn. Set limits on request size, connection time, sign-in attempts and public submissions at the edge. Application throttles default to the peer address. On a verified single-proxy deployment, set APA_CLIENT_IP_PROXY and have the proxy overwrite X-Real-IP on every request. For an internet-facing Nginx proxy use `proxy_set_header X-Real-IP $remote_addr` with no client-controlled address rewriting. A missing or invalid value falls back to the peer. The app ignores X-Forwarded-For. Verify distinct source limits and a shared per-account cap before onboarding. Disable caching of private HTML, never log bodies, cookies, tokens or private paths, and restrict logs to authorized operators.

## Stage and release

1. Confirm the release gates, reserve a maintenance window and verify a restorable backup. Inspect migration operations on a disposable clone using `python manage.py migrate --plan`. Pause old workers and writes before incompatible upgrades.
2. Export APA_IMAGE, APA_PRODUCTION_ENV (absolute file path), APA_SCANNER_DIRECTORY and optionally APA_PORT in the operator shell. Use the same project name for successive releases.

```sh
docker compose -p apa -f compose.production.yaml config --quiet
docker compose -p apa -f compose.production.yaml up -d --wait
docker compose -p apa -f compose.production.yaml ps -a
docker compose -p apa -f compose.production.yaml exec -T web python manage.py migrate --check
docker compose -p apa -f compose.production.yaml exec -T web python -m core.healthcheck
```

3. Confirm that the migration job exited successfully. Keep ingress private. Migrations seed the directory and pending-review policy pages. Repeated `python manage.py seed_public` inserts missing rows without overwriting edits. Review the public copy in both languages. Confirm expected redirects, static assets, canonical URLs and reports access using an unauthenticated session.
4. On an authorized private target use `python manage.py invite_staff` with a controlled address and role `admin` to bootstrap. This sends real email with the production backend. Use distinct users for the business roles. Rehearse enrollment, revocation, document quarantine, staff second factor, invitation and the complete procurement journey using controlled recipients.
5. Open public ingress only after approval. Observe the release and keep the previous image and backup until acceptance. Never run the test suite or synthetic recovery runner on the production database.

## Local release sampling

For a disposable rehearsal only, set SITE_URL to `https://release.example.invalid` and run the production topology on loopback with test configuration. Run `python -m qa.public_read --port 8080` from the host, matching the published port. The runner supplies the synthetic Host and proxy scheme headers and requests each localized sitemap page once with eight workers. It fails on HTTP errors, redirects, unexpected hosts, duplicate paths and language mismatches. It creates anonymous sessions. Use a separate staging exercise for load and recovery targets.

## Monitoring and operations

- Monitor /healthz/ for the expected JSON and HTTP 200. It verifies a database query only. Independently check the worker process, last successful delivery, retries, oldest pending job, daily summary time, sign-in failures, latency, storage growth, backup age and scanner health. Escalate repeated 5xx responses, undelivered security mail or missed deadlines. Use the X-Request-ID response header for incident correlation.
- Run one `python manage.py process_jobs --watch` service. It polls every 30 seconds when idle. For scheduled runs use `python manage.py process_jobs`. System administrators can retry a failed delivery and request a blind rescan. A scan failure leaves files quarantined. A clean recheck does not automatically approve supplier evidence.
- A database commit and SMTP acceptance are separate events. Deduplicate at the provider using X-APA-Delivery if supported. Reconcile ambiguous deliveries before replay. Deadline enforcement uses database time even when workers are stopped.
- Schedule `python manage.py clearsessions`. Document retention, legal holds, audit access and secure disposal require approved policy. Preserve original offers and evidence versions. Do not run bulk deletion as a substitute for retention review.

## Backup, restore and rollback

Use encrypted backups in a separate access-controlled location with tested retention. Keep keys and release configuration in the secret store. Back up PostgreSQL with the host service or a separate operator environment using compatible PostgreSQL client tools. The application image does not contain pg_dump. For a native deployment with the same PG environment, the following command creates a new owner-only snapshot and records the success time under APA_DATA.

```sh
python manage.py backup "$NEW_SNAPSHOT_PATH"
```

For PostgreSQL the snapshot is a custom pg_dump archive. For SQLite it is an integrity-checked database copy. Neither includes emails, secrets or logs. Managed service snapshots need their own monitoring. An absent local timestamp does not establish backup failure.

1. Stop delivery and writes. Restore into an empty, isolated target with outbound mail blocked. With the target PG connection configured, run `pg_restore --no-owner --exit-on-error --dbname="$RESTORE_DATABASE" "$NEW_SNAPSHOT_PATH"`. For SQLite copy the snapshot to db.sqlite3 in a fresh private APA_DATA directory. Keep the source untouched.
2. Match the application image to the snapshot, check migrations, compare row counts and file hashes, verify denied and allowed downloads and confirm no prior deliveries are pending. Invalidate sessions and outstanding challenges under the approved recovery process. Reconcile post-snapshot access changes, offers and notifications before reopening.
3. For a compatible rollback restore the previous image. For incompatible migrations restore the matching database alongside the previous image and reconcile intervening writes first. Never reverse an irreversible migration in place. Keep the failed environment for investigation.
4. Verify bilingual public and private journeys, resume one worker, then restore traffic under the incident owner's authorization. Record elapsed time and data loss against the agreed recovery objectives.
