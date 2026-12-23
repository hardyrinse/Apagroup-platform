# APA Group platform

English and French procurement support for clients, suppliers and APA teams. The Django application joins a public directory, private casework, sealed submissions, internal review, delivery records and operational reporting. It does not issue awards, sign contracts or make payments.

**Release status** • Built for isolated evaluation. Use synthetic data until the [release gates](docs/BLOCKERS.md) are closed. The [technical report](docs/TEST_RESULTS.md) maps the eight phases and T01–T14 to test evidence.

## Start a private evaluation

From the project root on Linux, install Python 3.12, Docker Engine and Compose v2. With a working package registry connection run the following.

```sh
./deploy/local
./deploy/local ps
./deploy/local exec -T web python -m qa.production_smoke
```

The helper creates random local secrets in the ignored file `.local/compose.env`. Preserve it with the local volumes. PostgreSQL starts first, migrations populate the directory, then Gunicorn and the worker start. The web port binds to loopback only. Open path `/en/` or `/fr/` on port 8000. Set `APA_PORT` before starting if the port is occupied. Use `./deploy/local stop` to stop services and `./deploy/local up -d --no-build --wait` to resume the existing image.

The local mail sink writes under `/var/lib/apa/mail` inside the web container. To test staff enrollment use `./deploy/local exec web python manage.py invite_staff admin@example.invalid admin`. Retrieve the intended test email privately and follow its link to set a password. For convenient access to test mail on a development machine use the native setup below. Never post verification codes or mail contents in issues, chat or CI logs.

## Native development

Use a fresh virtual environment. Settings read process variables. See [.env.example](.env.example) for variable names. Files named .env are not loaded automatically.

```sh
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-dev.txt
python -m pip check
python manage.py migrate --noinput
python manage.py seed_public
python manage.py runserver 127.0.0.1:8000
```

In another terminal activate the same environment and run `python manage.py process_jobs --watch`. Without the flag the worker runs once. Local storage defaults to `.local/` and local mail to `.local/mail/`. Without PGDATABASE the development database is SQLite. For PostgreSQL export PGDATABASE, PGUSER, PGHOST, PGPORT and a protected authentication method before migration. Use a separate database and a role permitted to create test databases for the test suite.

Registration creates independent organizations. Create a staff administrator locally using `python manage.py invite_staff admin@example.invalid admin`. Invite separate officers, verifiers, evaluators, approvers and editors via Accounts & roles. Use a second editor for publication. Instructions for role-specific tasks are in the [EN/FR guides](docs/GUIDES.md).

## Validate

For the isolated SMTP, scanner and browser checks, also install OpenSSL, Docker Engine, Node.js and npm. Only the accessibility runner needs npm. The scanner check downloads a pinned image and runs it with networking disabled and a temporary signature database.

```sh
ruff check .
ruff format --check .
mypy accounts cases config core operations qa sitepages sourcing suppliers
python manage.py makemigrations --check --dry-run
python manage.py test
python -m qa.recovery
python -m qa.smtp
python -m qa.clamav
python -m playwright install chromium
npm ci --ignore-scripts --prefix qa/a11y
npm audit --prefix qa/a11y
python -m qa.browser --a11y
python -m qa.release
pip-audit --no-deps --disable-pip -r requirements-dev.txt
```

The browser runner uses a system Chromium if installed, or the Playwright browser. Set CHROMIUM to a compatible executable to override. It creates its own database and saves public screenshots under `test-results/`. The release check uses temporary synthetic settings and builds the static manifest. Run `python -m qa.production_smoke` with a migrated disposable PostgreSQL database after the static build. The CI workflow runs independent dependency checks and builds the container.

## Project map

- [Master brief](docs/APA_MASTER_DEVELOPMENT_PROMPT.md), [decisions](docs/DECISIONS.md), [acceptance criteria](docs/APA_PLATFORM_BUILD.md)
- [Module map, schema, roles and HTTP contracts](docs/INTERFACES.md)
- [Deployment, monitoring, backup and rollback](docs/DEPLOYMENT.md)
- [Progress and resume instructions](PROGRESS.md), [development backlog](docs/DEVELOPMENT_BACKLOG.md)
- [Release gates](docs/BLOCKERS.md) and [test results](docs/TEST_RESULTS.md)
