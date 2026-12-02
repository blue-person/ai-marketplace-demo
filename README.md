# AI Agent Marketplace


A mock-up of a web platform where developers can publish AI agents for companies to run and pay for on a per-use basis.

The platform was developed as part of a Software Security course, where a separate team audits the application to identify vulnerabilities.

## Modules

* Sign up with email verification, approval by an administrator or by a C++ robot, API keys and referral bonuses.
* Credit transfers between accounts with a ledger.
* A catalog of agents that developers publish and administrators review.
* Paid execution of agents, with a refund when the AI service fails and an 80 and 20 percent split between the developer and the platform.
* Scheduled executions, recurring or conditional on the balance, launched by a second C++ robot.
* Password change and recovery, a lock after repeated failed sign ins, sessions stored in the server and an audit log.

## Requirements

Docker Engine with Compose v2, or Docker Desktop, and about 4 GB of free disk space. [uv](https://docs.astral.sh/uv/) is needed only to run the tests outside Docker or to build the delivery ZIP.

## Quick start

```bash
cp .env.example .env
docker compose up --build
```

Before the second command, replace every `change-me` value in `.env`. The comments of that file explain each value, and `openssl rand -hex 16` gives a good random secret. The two robot keys must differ and have at least 32 characters.

When the build ends, open the application at `https://localhost:8443` and the captured emails at `https://localhost:8025`. The certificates are signed by an authority that the project creates on its first start, so the browser shows a warning once for each address. To trust that authority from `curl` or another client, copy its certificate.

```bash
docker compose cp web:/certs/ca/ca.pem ca.pem
curl --cacert ca.pem https://localhost:8443/api/health
```

## Test accounts

| Role | Email | Password variable |
|---|---|---|
| Administrator | `a-johndoe@marketplace.test` | `JOHN_ADMIN_PASSWORD` |
| Administrator | `a-janedoe@marketplace.test` | `JANE_ADMIN_PASSWORD` |
| Developer | `dev1@marketplace.test`, `dev2@marketplace.test` | `SEED_PASSWORD` |
| Company | `company1@marketplace.test`, `company2@marketplace.test` | `SEED_PASSWORD` |

Developers and companies start with 100.00 USD. The seed also creates example agents, executions, schedules and three pending registrations, which `ENTREGA.md` lists. The API key of each active account is printed once by `docker compose logs seed`.

## Trying the API

A script that uses the session cookie must send the header `X-Requested-With` and a JSON body on every request that changes data. A client with an API key needs neither. To run an agent with a key, send a new UUID in `Idempotency-Key`, so a retry is not charged twice.

```bash
curl --cacert ca.pem -X POST https://localhost:8443/api/agents/1/executions \
  -H "Authorization: Bearer $API_KEY" \
  -H "Idempotency-Key: $(uuidgen)" \
  -H "Content-Type: application/json" \
  -d '{"prompt": "Summarize this text in one line."}'
```

## Tests

```bash
cd backend && uv run python -m pytest tests
```

The concurrency checks run against the running stack.

```bash
set -a && . ./.env && set +a
REQUESTS_CA_BUNDLE=ca.pem uv run --project backend scripts/concurrency_check.py
```

## Useful commands

```bash
docker compose logs -f backend               # follow the log of one service
docker compose up --build                    # rebuild after a code change
docker compose down -v                       # delete all data and certificates
docker compose up -d --force-recreate        # restart after the certificates are renewed
docker compose exec db mysql -u root -p app  # open a MySQL console
```

## Common problems

* **A port is in use.** Change the number on the left of the matching `ports` entry in `docker-compose.yml`.
* **A change in a `.sql` file, `DB_USER` or `DB_PASSWORD` has no effect.** The database scripts run only when its volume is created, so run `docker compose down -v`.
* **The `seed` service fails.** Read `docker compose logs seed`. A weak administrator password or a short or repeated robot key stops it with a message that names the variable. Fix `.env` and run `docker compose up -d` again.
* **A service fails after some months.** The certificates last 365 days and are renewed on the next start. Run `docker compose up -d --force-recreate` and copy `ca.pem` again.

## Documentation

* `docs/ARCHITECTURE.md` explains how the parts fit together.
* `docs/DECISIONS.md` explains the choices that a reader could question.
* `docs/CONTRIBUTING.md` lists the rules for changing the code.
* `docs/TESTS.md` explains how tests are chosen.
* `ENTREGA.md` and `GUIA_AUDITOR.md`, in the root folder, are the delivery sheet and the auditor guide of the course, in Spanish.
