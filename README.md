# AI Agent Marketplace

This project is a web platform where developers publish artificial intelligence (AI) agents and companies run them and pay for each use. It was built for the Software Security course, so its code is meant to be read, tested and audited by another group and later corrected by its own team.

## Current status

The base works, and it includes sign up with a profile and a referral code, the verification of the email with a link, sign in, the change and the recovery of the password, a warning to the owner when the account is locked, the approval of accounts by an administrator or by a C++ robot that has an account of its own, which both need a verified email, the suspension and reactivation of accounts by an administrator, API keys sent by email, referral bonuses, credit transfers with a ledger, a catalog of agents that developers publish and administrators review, the execution of agents with a charge, a refund when the AI service fails, a history and a split of each payment between the developer and the platform, a limit of failed sign in attempts with growing locks that an administrator can remove, sessions that live in the server and end by inactivity, scheduled executions, recurring or conditional on the balance, that a second C++ robot launches, an audit log that an administrator reads in the panel, a directory with search for signed in users, an editable profile, test emails and a status check of the simulated external AI service. This document describes what exists today and has to be revised whenever a module changes.

## Services

The application runs as nine services under Docker Compose, which are described in the following table.

| Service | Technology | What it does |
|---|---|---|
| `certs` | Alpine, OpenSSL | Runs before the others to create the certificate authority of the project and one certificate for each server, and then exits |
| `web` | nginx, Vue 3, Bootstrap 5 | Serves the interface over HTTPS and forwards the requests that start with `/api` to the backend |
| `backend` | Python 3.13, Flask, gunicorn | Applies the business rules and exposes the REST application programming interface (API) |
| `db` | MySQL 8.4 | Stores the data |
| `worker` | C++17, libcurl | Reads the pending registrations on a timer and approves the ones with a complete profile and a verified email through the backend |
| `dispatcher` | C++17, libcurl | Same program as `worker` with the dispatch task. Every second it asks the backend for the due scheduled executions and asks it to launch each one |
| `mailpit` | Mailpit | Receives every email the application sends and keeps it locally, so nothing reaches a real address |
| `mock-api` | Flask | Simulates the OpenRouter AI service, which avoids real keys and costs |
| `seed` | Same image as the backend | Runs once at startup to create the admin and the test accounts |

## Requirements

Docker Engine with Compose v2 (or Docker Desktop) and about 4 GB of free disk space are enough to run the project. On Linux, the Docker commands must start with `sudo` when the user does not belong to the `docker` group.

The Python parts are managed with [uv](https://docs.astral.sh/uv/). The `backend` and `mock-api` folders each have their own `pyproject.toml` and `uv.lock`, and the Docker images install exactly what the lock files list. Working on the code outside Docker, or building the delivery ZIP with `uv run scripts/package.py --group NAME`, needs only `uv`, because it downloads the right Python version by itself.

## Quick start

To start, copy the example settings and replace every `change-me` value with a secret of your own. The passwords of the two administrators have to be hard to guess, and a random value from `openssl rand -hex 16` is enough. The values of `WORKER_API_KEY` and `DISPATCHER_API_KEY` are the API keys of the approval robot and of the dispatch robot, they must be different, and each one needs at least 32 characters, for example `mk_` followed by the output of `openssl rand -hex 24`. The values `DB_USER` and `DB_PASSWORD` define the MySQL user that the application uses, which is created the first time the database starts. Then build and start the services.

```bash
cp .env.example .env
docker compose up --build
```

When the build ends, the application is available at `https://localhost:8443` and the captured emails at `https://localhost:8025`.

## Users of the services

The services that stay running use accounts without administrator privileges inside their containers, and none of them can change its own program. The ids are fixed, so the owner of each private key stays the same after a new build.

| Service | User id |
|---|---|
| `backend` and `seed` | 10001 |
| `mock-api` | 10002 |
| `worker` and `dispatcher` | 10003 |
| `mailpit` | 10004 |
| `web` | 101 |
| `db` | 999 |

The only exception is `certs`, which runs as `root` because only that user can give each key to another one. It drops all the Linux capabilities except the one to change the owner of a file and the one to read any file, it cannot gain new privileges, it has no network and it exits when the files are ready. A volume that was created by an earlier version needs no extra step, because on each start `certs` gives each key to its current user and keeps the certificates.

## Certificates and encrypted connections

All the connections of the application use TLS, from the browser to `web` and Mailpit and between the services, and the side that receives a certificate checks both who signed it and the name of the server. No certificate has to be installed or generated by hand. The service `certs` creates a certificate authority for this copy of the project, signs one certificate for each of `web`, `backend`, `db`, `mailpit` and `mock-api` and one for the development server of the interface, and deletes the key of the authority, so it cannot sign anything else. Each server receives only its own private key, which only the user of that server can read, and the clients receive the public certificate of the authority. These files live in Docker volumes, outside the repository, the images and the delivery ZIP.

Because the authority is new, the browser shows a warning on the first visit to each of the two addresses, and the page opens after the warning is accepted. A client that checks certificates, such as `curl`, needs a copy of the public certificate of the authority. The following command copies it to the project folder, where Git and the delivery ZIP leave out the files that end in `.pem`.

```bash
docker compose cp web:/certs/ca/ca.pem ca.pem
```

Importing the same file as an authority in the trust store of the browser or of the operating system is the usual way to remove the warning, although that step was not tested here.

| Connection | How it is protected |
|---|---|
| Browser to `web`, port 8443 | HTTPS with TLS 1.2 or 1.3 |
| `web`, `worker` and `dispatcher` to `backend` | HTTPS with TLS 1.3 |
| `backend` and `seed` to `db` | TLS 1.3, and MySQL refuses clients without it |
| `backend` to `mailpit` | SMTP with STARTTLS and TLS 1.3, and Mailpit refuses mail without it |
| Browser to Mailpit, port 8025 | HTTPS, published only on `127.0.0.1` |
| `backend` to `mock-api` | HTTPS with TLS 1.3 |
| Browser to the development server, port 5173 | HTTPS, only on `127.0.0.1` |

The set lasts 365 days. On each start `certs` keeps it while all the files exist, match each other, have the expected permissions and have more than 30 days left, and otherwise it creates the whole set again with a new authority. The services that are already running keep the old files in memory, so after a renewal they have to be created again with the following command, and `ca.pem` has to be copied and imported again. The same command solves a start that fails because the certificates changed. The command `docker compose down -v` also removes the set.

```bash
docker compose up -d --force-recreate
```

A service that misses a certificate stops or refuses the connection with an error in its log, and it does not fall back to plain text. A value of `EXTERNAL_API_BASE_URL` has to start with `https://`, and a service other than the simulator is verified with the public certificate authorities, not with the one of the project.

## Development server of the interface

This step is optional and only serves to change the interface with hot reload. The command `npm run dev` serves it over HTTPS at `https://127.0.0.1:5173` and forwards `/api` to the application, which it verifies with the certificate of the authority. It needs three files in the project folder, which the following commands copy while the application runs.

```bash
docker compose cp web:/certs/ca/ca.pem ca.pem
docker compose cp certs:/certs/servers/dev/cert.pem dev-cert.pem
docker compose cp certs:/certs/servers/dev/key.pem dev-key.pem
cd frontend && npm ci && npm run dev
```

The file `dev-key.pem` is a private key that only its owner can read, and Git, the images and the delivery ZIP leave it out. After the certificates are created again, which also happens after `docker compose down -v`, the three files have to be copied again. When one of them is missing the server stops with a message that names it.

## Test accounts

The two administrators sign in with `a-johndoe@marketplace.test` and `a-janedoe@marketplace.test`, which are listed under `admin_accounts` in `cases/marketplace/case.json`. Their passwords are stored in `JOHN_ADMIN_PASSWORD` and `JANE_ADMIN_PASSWORD`. The four test accounts share the password stored in `SEED_PASSWORD`. They are `dev1@marketplace.test` and `dev2@marketplace.test` for developers, and `company1@marketplace.test` and `company2@marketplace.test` for companies. The seed also creates the accounts of the approval robot and of the dispatch robot, which cannot sign in, and three pending registrations. One has a complete profile and a verified email, and the robot approves it in its first cycle. One has a complete profile and an email that was never verified, so the robot ignores it and the backend refuses to approve it until the owner opens a link. The last one has no profile and waits for an administrator. The seed also creates the account of the platform, which receives its share of each execution and cannot sign in or be suspended, and three finished executions that show a paid run, a run that failed and was refunded and a free run of an agent by its own developer. The seed also creates five example agents, three approved, one pending and one rejected, so the catalog and the review tab of the panel have data from the start. A developer publishes from the page Agents, an administrator approves or rejects from the tab Agents of the panel, and every signed in person reads the approved agents in the catalog. The seed also creates three scheduled executions. A recurring one of `company1` runs once an hour and its first launch comes about 15 seconds after the start, a conditional one of `company2` runs when its balance is above 50.00 USD, which is true from the start, and a paused one of `dev2` shows the paused state.

## Running an agent

A developer or a company can run an approved agent from the page Executions of the interface, or with the API key of the account. The request needs an `Idempotency-Key` header with a UUID, so a retry of the same request returns the saved result and does not charge a second time. The same key with another prompt answers 422, and the same key while the first request still runs answers 409. The price is charged first, the AI service is called afterwards, and the payment of 80 percent to the developer and 20 percent to the platform happens only when the answer arrives. When the service fails the price returns to the balance through a new entry of the ledger. A developer runs the own agents for free. The example below uses the key that `docker compose logs seed` prints for `company1@marketplace.test`.

```bash
curl --cacert ca.pem -X POST https://localhost:8443/api/agents/1/executions \
  -H "Authorization: Bearer $API_KEY" \
  -H "Idempotency-Key: $(uuidgen)" \
  -H "Content-Type: application/json" \
  -d '{"prompt": "Summarize this text in one line."}'
```

The prompt can have up to 2000 characters. The history is read with `GET /api/executions` and one execution with `GET /api/executions/<id>`. A developer reads the earnings of the own agents with `GET /api/agents/mine/executions`, and an administrator reads the amounts of all the executions with `GET /api/admin/executions`.

## Scheduled executions

A developer or a company can schedule an agent from the page Schedules of the interface, or with the API key of the account. A recurring schedule runs every given number of minutes, hours or days, with a minimum of 5 minutes and a maximum of 30 days, and its first launch comes one interval after it is created. A conditional schedule runs when the balance of the account is above a threshold in USD, it is checked as soon as it is created, and it waits at least a cooldown between two launches, with a minimum of 10 minutes. Each account can have up to 5 schedules that are not cancelled, and the prompt can have up to 2000 characters. A developer can schedule an own agent, which runs for free.

```bash
curl --cacert ca.pem -X POST https://localhost:8443/api/schedules \
  -H "Authorization: Bearer $API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"agent_id": 1, "kind": "recurring", "every": 1, "unit": "hours", "prompt": "Summarize the news of the day."}'
```

A conditional schedule sends `"kind": "conditional"`, `threshold_usd`, `cooldown_every` and `cooldown_unit` instead of `every` and `unit`. The schedules are read with `GET /api/schedules`, and `POST /api/schedules/<id>/pause`, `resume` and `cancel` change their state. A schedule is active, paused or cancelled, and a cancelled one cannot change again. An administrator reads all the schedules without their prompts in the tab Schedules of the panel and can pause or cancel any of them. The owner cannot resume a schedule that an administrator paused, and only the administrator can.

The robot `dispatcher` does not decide anything about the rules. Every second it asks the backend for the ids of the due schedules and asks it to launch each one, one after the other. The backend decides what is due with the clock of MySQL. Before it launches, it locks the account and the schedule, checks again that the schedule is due, and moves the next time forward, so two requests for the same schedule launch it once. Then it runs the agent with the same function as a normal execution, which charges the price, calls the AI service outside of any transaction, pays the shares or returns the price, and the key of idempotency of each launch comes from the schedule and the moment of its occurrence. When the system was stopped and several occurrences were missed, one launch happens and the next time moves to the next future multiple of the interval. After a launch of a conditional schedule, the next one waits for the cooldown. A launch that is skipped because the balance is not enough or the agent is not approved any more, and a launch that the AI service did not answer, count as failures, and after three in a row the schedule pauses itself. A success sets the count to zero, and resuming a schedule also does.

The script `scripts/concurrency_check.py` stops the `dispatcher` while it runs and starts it again at the end, because a launch moves credit and would change the balances in the middle of a check. It trusts the copy of the certificate of the authority through the variable `REQUESTS_CA_BUNDLE`, and it reads `SEED_PASSWORD` from the environment.

```bash
set -a && . ./.env && set +a
REQUESTS_CA_BUNDLE=ca.pem uv run --project backend scripts/concurrency_check.py
```

## Email verification

Each new account starts with an unverified email. The sign up sends a link to the address, and opening it marks the address as verified. The link points to the address in `PUBLIC_URL`, which is `https://localhost:8443` unless the `.env` file says otherwise, and it carries its token after a `#`, so the browser does not send the token to any server and it stays out of the logs of nginx. The page `/verify` reads the token, sends it to the backend with a `POST` and removes it from the address bar. A link works once and lasts one day, and the table keeps only its hash. If the link does not work, the same page offers to send a new one, with the same answer for every address and at most one link per minute for each account. To try it, sign up on the page `/register`, open Mailpit at `https://localhost:8025` and click the link of the email. The accounts of the seed are created as verified, except `pending.unverified@marketplace.test`.

The form puts the optional fields, which are the organization, the country and the referral code, below a separator and a text that says that completing them gives a more complete experience and that leaving them empty makes the verification take longer, because an administrator has to review the request. A person who tries to sign in with the right password while the account is still pending gets the same generic answer as any failed sign in, and an email that says that the account is pending and that a message will arrive when it is approved. When the email is not verified yet, the message asks for the verification first. The email goes out at most once an hour for each account, and never for a wrong password, so nobody else can use the sign in page to fill the inbox of the owner.

The approval needs two conditions, a verified email and, for the robot, a complete profile. The backend decides both, so the list that the robot reads has only the accounts that meet them, and the route that approves refuses an account with an unverified email whether the robot or an administrator asks. The panel shows whether the email of each request is verified and disables the button Approve until it is, only as a convenience. To follow the whole path, sign up with an organization and a country on the page `/register`, open the link of the email in Mailpit at `https://localhost:8025`, and wait for the next cycle of the robot, which takes up to one minute, until the account becomes active and its API key arrives by email.

The sign up answers the same, with status 201 and the same message, for an email that is new and for one that already has an account, so the answer does not tell who is registered. For a new email the backend creates the account and sends the verification link. The page shows a panel with the title Check your email and a text that claims nothing about the account, so it is true in both cases. For an email that already has an account the backend creates nothing and sends its owner an email with the subject You already have an account, which says that someone tried to use the address, links the page to reset the password and gives the address to report the attempt, set with `SECURITY_CONTACT_EMAIL` and `support@marketplace.test` by default. That email goes out at most once an hour. The emails are sent by a thread of the backend after the commit, so the time of the answer does not depend on the mail server.

## Password rules

A new password has between 15 and 64 characters, with an uppercase letter, a lowercase letter, a number and a symbol. The backend also asks the estimator zxcvbn how hard the password is to guess, on a scale from 0 to 4, and it refuses a score below 3 with the reason that the estimator gives. The words of the name and of the email count as guesses, so a password made of them gets a lower score. The estimator runs at sign up, and the accounts that the seed creates for the tests and the robots are not checked. The administrators only exist through the seed, which asks for a score of 4 for the password of each one in the `.env` file and stops with a message that names the variable when a password does not reach it, so a value such as `change-me` does not start the application. The rules are the constants `MIN_PASSWORD_LENGTH`, `MAX_PASSWORD_LENGTH`, `MIN_PASSWORD_SCORE` and `ADMIN_MIN_PASSWORD_SCORE` in `backend/app/passwords.py`.

## Changing the password

A signed in person changes the password from the page Password, which asks for the current password, the new one and the new one again. The new password follows the rules above, and the account of an administrator needs a score of 4. A wrong current password counts as a failed sign in, so the same lock applies and a stolen session cannot be used to guess the password. A good change replaces the hash, closes every session of the account, cancels the recovery links that were not used, gives the browser that made the change a new session and sends an email that tells the owner about the change. The email never carries the password.

## Recovering the password

The page `/forgot-password`, which the sign in page links, asks for an email and always answers the same, so it does not say whether the account exists. The backend does all the work in a background thread after it answers, and it sends a link only when the account exists, has a verified email, signs in with a password and is active or waiting for approval, with at most one link a minute for each account. The link points to `/reset-password` with its token after a `#`, works once and lasts 10 minutes. The page asks for the new password twice, and the backend applies the same rules as in the sign up and the higher score of an administrator. A password that is refused leaves the link alive. A good reset replaces the password, cancels the other links, closes every session, removes the failed sign in count and sends an email that tells the owner about it. It does not sign in anybody, so the person goes to the sign in page. The pages for people who are not signed in, which are the sign in, the sign up, the forgotten password, the reset and the verification of the email, do not open while a session is open in the browser. They show a notice with the button Sign out and continue, and the page that was asked for, with the token of its link, opens right after the person signs out. So one browser never mixes two accounts, and a link that somebody sends cannot sign anybody out. A sign in also closes the session that the browser held before. The recovery works while an account is locked, because the lock only applies to the sign in with a password. To try it, open the page, type the email of a test account, open the email in Mailpit at `https://localhost:8025` and follow the link.

## Sign in limits and sessions

Every failed sign in gets the same answer, with the title We could not sign you in and a text that asks the person to check the credentials or to check the email in case the account is still under review. The text is the same for a wrong password, an unknown email and an account that is pending, rejected or suspended, so it does not tell who has an account, and it covers the case of a person who registered a moment ago and waits for the approval.

Each sign in attempt is counted for its email before the password is checked. The tenth failed attempt locks the email for 30 minutes, and each new lock lasts twice as long as the one before, up to 24 hours. A good sign in clears the count and the level. While an email is locked, the route answers 429 with the header `Retry-After` and the minutes that are left, even when the password is right. The count also exists for emails without an account, so the answer does not show which accounts exist. An administrator removes a lock with the Unlock button of the accounts table in the panel.

A session is a row in the server and the cookie keeps only a random token. It ends after 15 minutes without requests or 8 hours after the sign in, and the sign out closes it in the server, so a copy of the cookie stops working. The cookie is marked `Secure`, `HttpOnly` and `SameSite=Lax`, so the browser sends it only over HTTPS and the scripts of the page cannot read it. The interface sends the user to the sign in page with a notice when the server answers 401. The limits are the constants `IDLE_TIMEOUT_SECONDS` and `ABSOLUTE_TIMEOUT_SECONDS` in `backend/app/sessions.py`, and the lock times are in `backend/app/login_throttle.py`.

## Warning of a lock

When a lock starts for an account that exists, has a verified email and can sign in, the owner gets an email that says for how many minutes the account was locked, and it links the page `/forgot-password`. The link carries no token, so the owner asks for a normal recovery link from there, which works while the account is locked. At most one warning goes out for each account in an hour. The answer of the sign in does not change, it is the same 429 with `Retry-After` for every email, and the work happens in a background thread after the answer. The warning does not prevent the lock and it does not protect the account by itself. It informs the owner and gives a way out that does not need an administrator, and the button Unlock of the panel stays. It is not a second factor of authentication, and the sign in does not ask for any code from the email.

## Protection against forged requests

A page of another site could try to make the browser of a signed in person send a request with the session cookie, which is known as cross-site request forgery (CSRF). The backend therefore checks each request that changes data, among them the sign up, the sign in and the sign out. Such a request needs the header `X-Requested-With` with any value, otherwise it gets 403, and a body of type `application/json`, otherwise it gets 415. A browser lets a page of another origin send that header only after the backend allows it, which this backend does not do. The history of executions and the audit log also ask for the header, because reading them can write a refund or an event. The interface sends the header on each request. A client that sends an API key as `Authorization: Bearer` needs neither the header nor a particular body type. A script that signs in and keeps the cookie has to send both, as in the following example.

```bash
curl --cacert ca.pem -c cookies.txt https://localhost:8443/api/auth/login \
	-H "X-Requested-With: script" -H "Content-Type: application/json" \
	-d '{"email": "dev1@marketplace.test", "password": "VALUE_OF_SEED_PASSWORD"}'
```

The check is registered once for the whole application in `backend/app/__init__.py`, so a new route is covered without further code.

## Useful commands

Four commands cover most of the daily work.

```bash
docker compose logs -f backend                   # read the logs of one service
docker compose up --build                        # rebuild after changing code
docker compose down -v                           # delete all data to start clean
docker compose exec db mysql -u root -p app      # open a MySQL console
```

## Documentation

The structure of the code is explained in `docs/ARCHITECTURE.md`, the rules for changing it are in `docs/CONTRIBUTING.md`, the way tests are chosen and written is in `docs/TESTS.md` and the technical decisions with their sources are in `docs/DECISIONS.md`. The delivery sheet in `docs/ENTREGA.md` records the accounts, the status of each module and the known limits, while `docs/GUIA_AUDITOR.md` explains how the auditor group starts the application. These last two files are written in Spanish, as the course provides them.

## Common problems

If a port is already in use, change the number on the left of the matching `ports` entry in `docker-compose.yml`, which for Mailpit comes after the address `127.0.0.1`. A change in a `.sql` file appears only after `docker compose down -v`, because those scripts run when the database volume is first created. For the same reason, a change of `DB_USER` or `DB_PASSWORD` after the first start needs `docker compose down -v` as well. When the `seed` service fails, its log is available with `docker compose logs seed`.

If the `seed` service reports that `WORKER_API_KEY` or `DISPATCHER_API_KEY` must have at least 32 characters, or that the two must be different, change the value in `.env` and run `docker compose up -d` again. A `Duplicate entry` error for `uq_api_keys_hash` appears when a robot receives the key that the other one had before, and two new values solve it. These cases do not need `docker compose down -v`, which deletes the data.
