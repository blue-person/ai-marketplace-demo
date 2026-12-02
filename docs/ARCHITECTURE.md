# Architecture

This document explains how the parts of the system connect and where each rule lives. The reasons behind the choices are in `DECISIONS.md`.

The backend is the only source of truth. It applies every business rule, permission and validation, and the interface only shows what the backend answers.

## Services

The application runs as nine services under Docker Compose.

| Service | Technology | Task |
|---|---|---|
| `certs` | Alpine, OpenSSL | Creates the certificates once before the other services start, then exits |
| `web` | nginx, Vue 3, Bootstrap 5 | Serves the interface and forwards `/api` to the backend |
| `backend` | Python 3.13, Flask, gunicorn | Applies the business rules and exposes the REST API |
| `db` | MySQL 8.4 | Stores the data |
| `worker` | C++17, libcurl | Approves pending registrations with a complete profile |
| `dispatcher` | C++17, libcurl | Launches the scheduled executions that are due |
| `mailpit` | Mailpit | Captures every email, so nothing reaches a real address |
| `mock-api` | Flask | Simulates the OpenRouter AI service |
| `seed` | Backend image | Creates the test data at startup, then exits |

```
browser ──HTTPS──> web (nginx) ──HTTPS──> backend (Flask) ──TLS──> db (MySQL)
                                                          ──STARTTLS──> mailpit
                                                          ──HTTPS──> mock-api
worker, dispatcher (C++) ──HTTPS──> backend /api/internal
browser ──HTTPS──> mailpit
```

nginx answers 404 to `/api/internal` from outside, so only the robots reach those routes. The `seed` service also connects to the database directly, before the backend starts answering.

## Certificates and TLS

Every connection uses TLS, and the side that receives a certificate checks both the authority that signed it and the name of the server.

`certs/make-certs.sh` creates a certificate authority, signs one certificate for each of `web`, `backend`, `db`, `mailpit`, `mock-api` and the development server, and then deletes the key of the authority. Each server mounts a volume that holds only its own key, readable only by its user, and the clients mount the certificate of the authority at `/certs/ca/ca.pem`. The set lasts 365 days. On each start the script keeps it when all files exist, match each other and have more than 30 days left, and otherwise creates a new set with a new authority. Running services keep the old files in memory, so after a renewal they need `docker compose up -d --force-recreate`.

| Connection | Protection |
|---|---|
| Browser to `web`, port 8443 | HTTPS with TLS 1.2 or 1.3 |
| `web`, `worker` and `dispatcher` to `backend` | HTTPS with TLS 1.3 |
| `backend` and `seed` to `db` | TLS 1.3, and MySQL refuses clients without it |
| `backend` to `mailpit` | SMTP with STARTTLS, and Mailpit refuses mail without it |
| `backend` to `mock-api` | HTTPS with TLS 1.3 |
| Browser to Mailpit, port 8025 | HTTPS, published on `127.0.0.1` only |
| Browser to the development server, port 5173 | HTTPS, on `127.0.0.1` only |

A service that misses a certificate stops with an error and never falls back to plain text. An `EXTERNAL_API_BASE_URL` must start with `https://`. The simulator is verified with the authority of the project, and any other AI service with the public authorities.

The servers read their files in `frontend/nginx.conf`, both `gunicorn.conf.py` files and the settings of `db` and `mailpit` in `docker-compose.yml`. In the backend, `tls.py` is the only file that imports `ssl`.

## Users of the containers

Every service that stays running uses a fixed user id without root rights, and the files copied into the images belong to root, so no service can change its own program.

| Service | User id | Set in |
|---|---|---|
| `backend` and `seed` | 10001 | `backend/Dockerfile` |
| `mock-api` | 10002 | `mock-api/Dockerfile` |
| `worker` and `dispatcher` | 10003 | `worker/Dockerfile` |
| `mailpit` | 10004 | `docker-compose.yml` |
| `web` | 101 | unprivileged nginx image, listening on 8443 inside the container |
| `db` | 999 | MySQL image |

Only `certs` runs as root, because it must give each key to the user of its server. It keeps only the capabilities `CHOWN` and `DAC_READ_SEARCH`, has no network and exits before the servers start. A new service with a key needs its user id in the list `SERVERS` of `certs/make-certs.sh`.

## Backend

Each area of the API is a Flask blueprint in `backend/app/routes_<area>.py`, registered in `__init__.py`. The routes read the request, call a module that holds the rules and return the answer.

| Module | Task |
|---|---|
| `config.py` | Reads the environment and `cases/marketplace/case.json` |
| `db.py` | One connection per request, `transaction()` and `retry_on_deadlock` |
| `security.py` | Reads the signed in account, checks API keys, the decorators and the check against forged requests |
| `rbac.py` | The permission policy, written with Cadurso |
| `passwords.py` | Hashing, password rules and the strength estimator |
| `sessions.py` | Server sessions with their limits of time |
| `login_throttle.py` | Failed sign in counter and locks |
| `credentials.py` | Change of password |
| `recovery.py` | Password recovery and the warning of a lock |
| `email_tokens.py` | One-time links sent by email |
| `verification.py` | Email verification |
| `registration.py` | Profile check, approval, rejection and referral bonus |
| `api_keys.py` | Creation and hashing of API keys |
| `accounts.py` | Account listing, suspension and the rule of one active administrator |
| `agents.py` | Publication, review and listing of agents |
| `executions.py` | Charge, payment, refund and history of executions |
| `schedules.py` | Validation, state changes and launch of schedules |
| `money.py` | Parsing of amounts and the revenue split |
| `audit.py` | Writing and reading the audit log |
| `mail.py` | Sending email |
| `background.py` | Runs work that no answer waits for, in a thread with the app context |
| `external_api.py` | Calls to the AI service |
| `tls.py` | TLS settings of the clients |
| `email_address.py`, `countries.py` | Validation of emails and countries |
| `seed.py` | Test data, run by the `seed` service |

Each external library is imported by one module only, so replacing it means replacing that module. For example `argon2` and `zxcvbn` live in `passwords.py`, `cadurso` in `rbac.py`, `smtplib` in `mail.py` and `requests` in `external_api.py`. In the same way each table that needs special care is known by one module only, such as `audit_events` in `audit.py`, `sessions` in `sessions.py` and `email_tokens` in `email_tokens.py`.

Every request that changes data passes `reject_forged_request` in `security.py`, which asks for the header `X-Requested-With` and a JSON body unless the request carries a `Bearer` key. Every answer under `/api/` gets `Cache-Control: no-store`. Emails are sent after the commit, and the work of the password recovery and of the notices runs in `background.py` after the answer.

## Data

The tables are created by the numbered files in `database/init`, which run only when the database volume is new.

| Table | Content |
|---|---|
| `accounts` | Name, email, password hash, role, status, balance and profile. The status is `pending`, `active`, `rejected` or `suspended` |
| `api_keys` | The hash of the one valid key of each account |
| `transfers` | Credit transfers between accounts |
| `ledger_entries` | Every change of balance, only appended to |
| `agents` | The catalog, with status `pending`, `approved` or `rejected` |
| `executions` | Each run of an agent with its idempotency key, prompt, answer, cost and shares |
| `scheduled_executions` | Each schedule with its kind, interval or threshold, status and next launch |
| `audit_events` | Who did what, when and on which account, only appended to |
| `login_throttle` | Failed sign in count and lock of each email, also for emails without an account |
| `sessions` | The hash of the token of each session with its last use |
| `email_tokens` | The hash of each link sent by email, with its purpose and expiry |

Every write goes through `transaction()` in `db.py`, which commits at the end of the block and rolls back on any error. Balances and ledger amounts have four decimals and prices have two. Each balance equals the sum of its ledger entries, and a `CHECK` keeps it from going negative.

The backend connects as the MySQL user `app`, created by `database/init/99-app-user.sh` with grants table by table. That user can only read and append to `transfers`, `ledger_entries` and `audit_events`. A new table needs its line in that script.

## Main flows

### Registration and approval

A sign up creates a `pending` account and sends a verification link. The answer is the same for an email that already has an account, whose owner receives a notice instead. The `worker` robot asks `/api/internal/registrations` for the pending accounts with a verified email, approves those with an organization and a country, and leaves the rest for an administrator. The approval activates the account, creates its API key, sends it by email and pays the referral bonus, all in one transaction.

### Execution of an agent

A developer or a company runs an approved agent with its API key or its session, and sends an `Idempotency-Key` header. The price is charged and the execution saved as `pending` in one transaction. The AI service is called after the commit. A second transaction pays 80 percent to the developer and 20 percent to the platform, or refunds the price if the service failed. An execution that stays pending for two minutes is refunded the next time its owner reads the history or runs an agent. A developer runs the own agents for free.

### Scheduled executions

A schedule is recurring, every 5 minutes to 30 days, or conditional, when the balance is above a threshold with at least 10 minutes between launches. Every second the `dispatcher` robot asks the backend for the due schedules and asks it to launch each one. The robot holds no rules. The backend locks the account and the schedule, checks that it is still due, moves its next time forward and only then runs the agent with the same function as a normal execution. After three failures in a row the schedule pauses itself. The owner pauses, resumes and cancels it, and an administrator can pause or cancel any schedule but cannot read its prompt.

### Sign in, sessions and passwords

The tenth failed sign in for an email locks it for 30 minutes, and each new lock doubles up to 24 hours. The owner of a locked account receives an email, at most once an hour, with a link to recover the password, which works during a lock. A session ends after 15 minutes without requests or 8 hours after the sign in. The pages for visitors do not open while a session is open, and offer to sign out first.

## Robots

Both robots are the same program, `worker/src/robot.cpp`, and `ROBOT_TASK` chooses `approvals` or `dispatch`. Each one has its own account and API key, sent in the `Authorization` header, so each key can do only its own task. The robots never connect to the database and trust only the authority of the project. After a failed cycle a robot doubles its wait up to 30 seconds. `WORKER_INTERVAL_SECONDS` sets the interval and `LOG_LEVEL` the lowest level of log that is written.

## Frontend

The Vue application lives in `frontend/src`. Each page is a file in `views`, the routes are in `router/index.js` and `api.js` wraps every call to the backend and adds `X-Requested-With`. The session cookie is `HttpOnly`, so `session.js` asks the backend which account is signed in. The views insert data from users as text, never as HTML.

For changes with hot reload, `npm run dev` serves the interface at `https://127.0.0.1:5173` and forwards `/api` to the running application. It needs three files in the project folder, copied while the application runs, and they must be copied again after the certificates change.

```bash
docker compose cp web:/certs/ca/ca.pem ca.pem
docker compose cp certs:/certs/servers/dev/cert.pem dev-cert.pem
docker compose cp certs:/certs/servers/dev/key.pem dev-key.pem
cd frontend && npm ci && npm run dev
```

Git, the images and the delivery ZIP leave out every file that ends in `.pem`.
