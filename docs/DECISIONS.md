# Decisions

This file explains the choices that a reader could question, either because another option looks more obvious or because the reason is not visible in the code. Each entry says what was decided, why, what was rejected and which sources support it. Bug fixes and choices that follow directly from a standard without alternatives are left out.

When a decision changes, its entry is rewritten so that the file always describes the current code.

## Data and transactions

### Parameterized queries with the plain connector

Every query sends the values of the user through `%s` placeholders and no query is built by joining strings, which prevents SQL injection (CWE-89). The default cursor of `mysql-connector-python` separates the values from the statement, which was checked in its installed source. Placeholders protect values only, so a column name that depends on the request comes from a fixed list in the code.

The data access stays with `mysql-connector-python` and SQL written by hand, which keeps each conditional `UPDATE` visible for review.

**Rejected.** Escaping by hand, which is easy to get wrong. SQLAlchemy, which would replace all the data access, hides the SQL in its object mode and offers a change of database engine that the project does not need.

**Sources.** OWASP [SQL Injection Prevention Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/SQL_Injection_Prevention_Cheat_Sheet.html) and the MySQL page of [cursor.execute()](https://dev.mysql.com/doc/connector-python/en/connector-python-api-mysqlcursor-execute.html).

### Every write in one transaction, not only the money

Each operation that writes data runs in one transaction through `transaction()` in `backend/app/db.py`, so it follows ACID (atomicity, consistency, isolation and durability). The check and the change happen in the same statement, with a conditional `UPDATE` such as `WHERE balance >= amount` or `WHERE status = 'pending'`, or after a `SELECT ... FOR UPDATE`. A plain read followed by a separate write is not used, because in MySQL a plain read inside a transaction returns a snapshot that does not protect a later write, which is the cause of race conditions such as a double spend. This also applies to the sign up, the approval of an account and the review of an agent, since two equal requests at the same time would break those data in the same way as a double payment.

Rows are locked in a fixed order, the lower account id first, and a deadlock (error 1213) repeats the whole function up to three times through `retry_on_deadlock`, which uses the library `tenacity`. No email or external call happens inside an open transaction. The database also enforces the rules with unique keys, foreign keys and `CHECK` constraints, so a balance cannot become negative even if the code had a mistake.

**Rejected.** Applying the rules only to money. Keeping a transaction open while the AI service answers, which can take seconds. `SERIALIZABLE` and `SKIP LOCKED`, which MySQL describes as unsuitable for general transactional work. A retry decorator written by the team.

**Sources.** MySQL pages on [consistent reads](https://dev.mysql.com/doc/refman/8.4/en/innodb-consistent-read.html), [locking reads](https://dev.mysql.com/doc/refman/8.4/en/innodb-locking-reads.html) and [deadlocks](https://dev.mysql.com/doc/refman/8.4/en/innodb-deadlocks-handling.html), and the [tenacity documentation](https://tenacity.readthedocs.io/).

### Balances with four decimals and prices with two

Balances and ledger amounts are `DECIMAL(12,4)`, while prices and costs are `DECIMAL(12,2)`. A price with two decimals split in 80 and 20 percent has at most three decimals, so four decimals store both shares exactly and no rounding rule is needed. The developer receives 80 percent and the platform receives the difference, and a test checks that both shares add up to the price for every price from 0.01 to 1000.00. Amounts that people type still accept two decimals only, because MySQL rounds extra decimals silently.

**Rejected.** Rounding the shares to cents, which would force a rule to give the lost cent to one side. Integers in cents, which would change every query and every amount of the interface.

**Sources.** MySQL pages on [fixed point types](https://dev.mysql.com/doc/refman/8.4/en/fixed-point-types.html) and [rounding](https://dev.mysql.com/doc/refman/8.4/en/precision-math-rounding.html).

### An audit log in the same transaction and a database user with limited rights

The table `audit_events` is the audit trail. It records who did what, when and on which account, with the old and the new values. An action writes its event in the same transaction, so both are saved or both are undone. Refusals, sign ins and invalid keys have no action to share a transaction with, so they are written in a short transaction of their own, and a failure there is logged without stopping the request. The details hold names, ids, amounts and reasons, and never passwords, hashes, tokens or whole keys. Each event also keeps the address of the client and the text of its browser, as the next entry explains.

The backend connects to MySQL as the user `app`, created by `database/init/99-app-user.sh` with grants table by table. That user cannot update or delete rows of `audit_events`, `ledger_entries` or `transfers`, so the application cannot rewrite its own history. This is the principle of least privilege.

**Rejected.** A log in the container output only, which is lost with the container and cannot be filtered. Database triggers to protect the log, which the root user can remove anyway.

**Sources.** OWASP [Logging Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Logging_Cheat_Sheet.html) and [Logging Vocabulary Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Logging_Vocabulary_Cheat_Sheet.html), and the MySQL page on [GRANT](https://dev.mysql.com/doc/refman/8.4/en/grant.html).

### The client address comes from nginx and one trusted proxy

Each audit event stores the address of the client and the text that its browser sent, cut to 255 characters, so an event can be traced to where it came from. Only nginx knows the address of the connection, so it replaces the header X-Forwarded-For with that address and does not add to what the client wrote. The backend trusts exactly one proxy through the Werkzeug middleware ProxyFix with `x_for=1`, and the tests check that a value written by the client before the proxy is ignored. When the connection comes from the Docker gateway, where a tunnel program on the same machine arrives, or from the published ranges of Cloudflare, nginx takes the client address from the last value of X-Forwarded-For with its `real_ip` module. The stored value is the address that nginx sees, so it identifies the visitor when the connection reaches nginx directly or through a proxy that nginx is set up to trust. Events written by the robots and by background tasks keep the address of their own container or none, because no browser takes part. An address is personal data, so only administrators read it, in the audit tab.

**Rejected.** Reading the first value of X-Forwarded-For, which the client can write. Trusting every proxy of the chain, which Werkzeug describes as a security issue when the number is wrong. Storing nothing about the origin, which leaves an event without a source.

**Sources.** The Flask page on [deploying behind a proxy](https://flask.palletsprojects.com/en/stable/deploying/proxy_fix/) and the Werkzeug page on the [ProxyFix middleware](https://werkzeug.palletsprojects.com/en/stable/middleware/proxy_fix/).

## Passwords and sign in


### Argon2id with the minimum settings of OWASP

Passwords are stored as salted hashes with Argon2id, a memory hard function that slows down brute force and offline cracking, using 19 MiB, 2 iterations and a parallelism of 1 through `argon2-cffi`. These are the minimum values that OWASP gives, and one hash took about 36 ms in the backend container, far below the limit of one second that OWASP suggests. Only `backend/app/passwords.py` imports the library.

**Rejected.** bcrypt, which OWASP keeps for legacy systems and which cuts the password at 72 bytes. scrypt and PBKDF2, which OWASP ranks lower. A pepper, which OWASP calls optional and asks to keep in a secrets vault that this project does not have.

**Sources.** OWASP [Password Storage Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html).

### Password rules with composition and an estimator

A password has between 15 and 64 characters, with an uppercase letter, a lowercase letter, a number and a symbol. The backend also asks the library `zxcvbn` for a score from 0 to 4 and refuses a score below 3, or below 4 for an administrator. The words of the name and the email count as guesses, so a password made of them scores lower. The seed refuses to start when the password of an administrator in the `.env` file scores below 4.

The length follows NIST and OWASP, which call a password under 15 characters weak when there is no second factor. The composition rules go against both sources, which advise against them, and the team kept them on purpose because other guides such as the MS-ISAC primer still ask for them. The estimator answers the request of NIST and ASVS to refuse common passwords, and it runs in the backend because the backend decides.

**Rejected.** Length alone, which the team did not choose. A list of leaked passwords or the Pwned Passwords service, which needs a call to an outside service on each sign up. A strength meter in the form, which would score differently from the server.

**Sources.** [NIST SP 800-63B-4](https://pages.nist.gov/800-63-4/sp800-63b.html), OWASP [Authentication Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Authentication_Cheat_Sheet.html), [ASVS 5.0 chapter V6](https://github.com/OWASP/ASVS/blob/master/5.0/en/0x15-V6-Authentication.md) and [zxcvbn-python](https://github.com/dwolfhub/zxcvbn-python).

### One answer for every failed sign in

A wrong password, an unknown email and an account that is pending, rejected or suspended all get the same 401 with the same text, which prevents user enumeration (CWE-204). The text asks the person to check the credentials and mentions that a new account may still be under review, so it helps the two cases that a legitimate person can fix without revealing which one applies. When the email does not exist, the password is still checked against a dummy hash so the time is similar, which prevents a timing attack.

**Rejected.** Showing the status of the account after a right password, which would tell it to whoever guesses the password.

**Sources.** OWASP [Authentication Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Authentication_Cheat_Sheet.html).

### A lock after ten failures that doubles each time

The tenth failed attempt for an email locks it for 30 minutes, and each new lock lasts twice as long as the one before, up to 24 hours. A good sign in or the Unlock button of an administrator resets the count. This limits brute force attacks on passwords. Each attempt is counted before the password is checked, inside a transaction that locks the counter, so forty simultaneous attempts cannot get more than ten checks.

During a lock the route answers 429 with `Retry-After`, which differs from the generic answer above. To keep the answer from revealing which accounts exist, the counter is kept for any email, with or without an account, in the table `login_throttle` under a hash of the email. The count uses the email stored in the account, because MySQL treats spellings that differ only in case or accents as the same account.

**Rejected.** A counter by IP address, which OWASP advises against. The lower limits that NIST allows, because PCI DSS asks for at most ten attempts and at least 30 minutes.

**Sources.** PCI DSS v4.0.1 requirement 8.3.4, [NIST SP 800-63B-4](https://pages.nist.gov/800-63-4/sp800-63b.html) and the OWASP [Authentication Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Authentication_Cheat_Sheet.html).

### The owner is warned by email when a lock starts

A lock can be started by a stranger who types wrong passwords, which is a denial of service against the owner. When that happens on an account with a verified email, the owner receives an email that says how long the lock lasts and links the page to recover the password, which works during a lock. The link carries no token, so no secret is created for each attempt of a stranger. At most one warning goes out per account each hour, so the warning cannot be used to fill the inbox.

**Rejected.** A link with a token in each warning. A warning for every lock without a limit. A code by email at the sign in, which ASVS does not accept as a factor.

**Sources.** [ASVS 5.0 chapter V6](https://github.com/OWASP/ASVS/blob/master/5.0/en/0x15-V6-Authentication.md) requirements 6.3.5 and 6.3.6, and the OWASP [Forgot Password Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Forgot_Password_Cheat_Sheet.html).

### Sessions stored in the server

A session is a row of the table `sessions`, and the cookie holds only a random token whose hash is stored. A request renews the session with one `UPDATE` that applies only when the session is open, was used in the last 15 minutes and started less than 8 hours ago, so an expired session cannot come back. The sign out closes the row, so a stolen copy of the cookie stops working, which limits session hijacking. The cookie is `HttpOnly`, `Secure` and `SameSite=Lax`.

**Rejected.** A signed cookie with a short lifetime, which the server cannot revoke at the sign out.

**Sources.** OWASP [Session Management Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html) and PCI DSS v4.0.1 requirement 8.2.8.

### A change of password shares the lock of the sign in

The change asks for the current password, and a wrong one counts as a failed sign in. Otherwise a stolen session would give its holder a separate set of guesses. A wrong current password answers 403 and not 401, because the interface closes the session on a 401. A good change closes every session, cancels the unused recovery links, gives the browser a new session and tells the owner by email.

**Rejected.** A separate counter for the change. Closing only the other sessions, because a new token also limits the value of a copied cookie.

**Sources.** OWASP [Authentication Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Authentication_Cheat_Sheet.html) and [ASVS 5.0](https://github.com/OWASP/ASVS/blob/master/5.0/en/0x15-V6-Authentication.md) requirements 6.2.3 and 6.3.7.

### Password recovery does its work after the answer

The page to recover a password answers the same for every email. The search for the account, the link and the email run in a background thread after the answer, because a first version that did the work before answering took about 7 ms longer for a real account, which is enough to tell who is registered. A link works once and lasts 10 minutes. A refused new password keeps the link alive, and a good reset closes every session and clears the lock but does not sign the person in. An account that waits for approval can also recover its password, because its owner may forget it before the approval and the account still cannot sign in.

**Rejected.** Doing the work before the answer. A link that signs the person in, which OWASP advises against.

**Sources.** OWASP [Forgot Password Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Forgot_Password_Cheat_Sheet.html) and [ASVS 5.0](https://github.com/OWASP/ASVS/blob/master/5.0/en/0x15-V6-Authentication.md) requirement 6.5.5.

### A browser holds one account at a time

The pages for visitors are the sign in, the sign up, the forgotten password, the reset and the verification of the email. While a session is open they show a notice with the name of the open account and the button Sign out and continue, and the page that was asked for opens after the sign out with the token of its link intact. Without this rule, a person signed in as one account who opened the recovery link of another saw one account in the top bar while changing the password of the other. A sign in also closes the session that the browser held before.

**Rejected.** Closing the session as soon as the page opens, because then any link sent by a stranger could sign a person out. Sending the person to the dashboard, which would lose the token of the link.

**Sources.** OWASP [Authentication Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Authentication_Cheat_Sheet.html), on invalidating sessions after a new authentication.

## Registration and approval

### One table for every link sent by email

Verification links, recovery links and the limits of the notices all live in the table `email_tokens`, known only to `backend/app/email_tokens.py`. A token has 32 random bytes and only its SHA-256 hash is stored. It is spent with one `UPDATE` that also checks the expiry and the purpose, so two uses at the same time cannot both succeed and a link cannot be replayed. The same table enforces the waiting time between two emails of the same kind to one account.

**Rejected.** `itsdangerous`, whose signed tokens have an expiry but cannot be spent once, so a table would be needed anyway. Flask-Security-Too, which would replace the sign in, the sessions and the lock that already exist.

**Sources.** OWASP [Email Validation and Verification Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Email_Validation_and_Verification_Cheat_Sheet.html) and [Forgot Password Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Forgot_Password_Cheat_Sheet.html).

### The token of a link travels after the #

A link looks like `/verify#<token>`. The browser does not send the part after `#` to any server, so the token stays out of the logs of nginx. The page reads it, removes it from the address bar and sends it with a `POST`. Links are built from `PUBLIC_URL` and never from the `Host` header of the request.

**Rejected.** A token in the query string, which stays in logs and can be spent by a mail scanner that opens links with `GET`.

**Sources.** OWASP [Forgot Password Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Forgot_Password_Cheat_Sheet.html), on the `Host` header and the referrer policy.

### The sign up answers the same for every email

The sign up answers 201 with the same text for a new email and for one that already has an account, so it does not reveal who is registered, which prevents user enumeration. A new email gets the account and a verification link. A known email creates nothing, and its owner receives an email that says someone tried to use the address, links the recovery page and gives `SECURITY_CONTACT_EMAIL` to report the attempt. Only the owner reads that inbox, so it is the one place where the truth can be told. That email goes out at most once an hour.

**Rejected.** The same email for both cases, which would send the owner a link that creates nothing.

**Sources.** OWASP [Authentication Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Authentication_Cheat_Sheet.html) and [Email Validation and Verification Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Email_Validation_and_Verification_Cheat_Sheet.html).

### No account is approved without a verified email

The robot only sees pending accounts whose email is verified, and the statement that approves an account also asks for a verified email, so a verification and an approval at the same time cannot cross. The administrators follow the same rule, because OWASP asks to verify ownership before the account can be used and gives no exception for a reviewer. Rejecting a request needs no verified email.

The profile is complete when the organization and the country are valid, and only then does the robot approve it. Both fields stay optional, because the case expects some requests to wait for a person. The form says that leaving them empty makes the review take longer, and a person who signs in with the right password while the account is pending receives an email that explains the state. A wrong password sends nothing, so nobody can use the sign in to fill the inbox of another person.

**Rejected.** A check inside the robot, which would put a business rule in a client. Required profile fields, which would leave nothing for an administrator to review.

**Sources.** OWASP [Email Validation and Verification Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Email_Validation_and_Verification_Cheat_Sheet.html).

### API keys are random, hashed and sent to be replaced

An API key has 32 random bytes and only its SHA-256 hash is stored. A fast hash is enough here because the key is random and long, unlike a password chosen by a person. Each account has one valid key, and a new one replaces the old one in the same statement.

The case asks for a welcome email with the credentials once the account is approved, so the approval email carries the key. Nobody can control who else reads an inbox, so the email asks the person to sign in and create a new key soon, in the way that a temporary password is sent to be changed.

**Rejected.** Leaving the key out of the email, which departs from the case statement.

**Sources.** OWASP [REST Security Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/REST_Security_Cheat_Sheet.html) and [RFC 6750](https://www.rfc-editor.org/rfc/rfc6750) for the `Bearer` header.

### Referral bonuses are protected by the database

The bonus is 5.00 USD with a limit of five per referrer. A unique key on the referred account in `ledger_entries` stops the database from paying twice for the same account, and the count of bonuses is read after the row of the referrer is locked. A referral code has 64 random bits, so a collision is very unlikely, and if it happened the unique key would refuse it and the approval would be rolled back without damage.

**Rejected.** Retrying the approval after a collision, because the same error comes from other unique keys and a blind retry could hide a real conflict.

### A privacy notice that must be accepted to sign up

The data of the accounts is personal data under Colombian Law 1581 of 2012, and the Superintendence of Industry and Commerce also treats an IP address as personal data when it can be linked to a person. The law asks for a prior and informed authorization that can be consulted later (article 9) and for telling the person what the data is used for, which rights exist and who is responsible (article 12). For this reason the sign up form has an unchecked box that links to the notice at `/privacy`, and the backend refuses the request unless `accepted_terms` is exactly `true`, so the form is only a help. The acceptance is written as a `privacy_accepted` event with the version of the notice, in the same transaction as the account, and that event is the proof that can be consulted later. The notice is written by hand because a generic text would not match what this application keeps.

**Rejected.** A generated notice, a box checked by default and a check only in the frontend.

**Sources.** Law 1581 of 2012, articles 1 to 26, read in a copy of SUIN-Juriscol, and Concept 277885 of 2015 of the Superintendence of Industry and Commerce, read in a mirror. Decree 1377 of 2013 was not read because the page answered with an access error. This text is not legal advice. The deletion of data after a retention period, the national database registry and the transfer of data to other countries are not implemented.

## Permissions

### One permission policy with Cadurso

Every permission lives in `backend/app/rbac.py` as a rule of the library Cadurso, which implements role based access control (RBAC), and the rest of the code calls `can()` and `require()`. The role and the status of the account are read from the database on each request, so a suspended account loses its powers at once. An account that is not active is denied before any rule runs. The team chose Cadurso because it already knew it and wanted a small library. Its source was read in full before use, and it denies by default.

**Rejected.** Casbin, which is heavier than the project needs. A policy written by the team without a library.

**Sources.** OWASP [Authorization Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Authorization_Cheat_Sheet.html).

### One administrator always stays active

Only an administrator can approve accounts by hand or reactivate them, so the platform must not lose the last one. Each suspension locks the active administrators in order of id and refuses with a 409 when the target is the last one. Without this, two administrators who suspend each other at the same moment both ended suspended.

**Rejected.** A database trigger, which would hide the rule outside the reviewed code. A counter column, which would have to stay equal to the real number.

### Each robot has its own account and key

The approval robot has the role `bot` and the dispatch robot has the role `dispatcher`. Each signs in with its own API key, so each key can do only its own task, which applies least privilege, and a leaked key can be traced and revoked alone. The seed stops when both keys are equal, because the unique key on the hash would otherwise leave one robot without a key and the failure would only appear later. The robots use `/api/internal`, which nginx hides from outside.

**Rejected.** A shared token, as in the template.

**Sources.** OWASP [Secrets Management Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Secrets_Management_Cheat_Sheet.html).

### The platform account cannot be changed

The account with the role `system` receives 20 percent of each execution. It cannot sign in, and both the permission policy and a `BEFORE UPDATE` trigger in `database/init/06-executions.sql` refuse any change of its status or role. A mistake in the code therefore cannot suspend it.

**Sources.** MySQL pages on [CREATE TRIGGER](https://dev.mysql.com/doc/refman/8.4/en/create-trigger.html) and [SIGNAL](https://dev.mysql.com/doc/refman/8.4/en/signal.html).

### Named administrators with a password each

The administrators are John Doe and Jane Doe, with the addresses `a-johndoe@marketplace.test` and `a-janedoe@marketplace.test`, and each one has a password variable. An address such as `admin@` is the first guess of someone who tries passwords or wants to lock the account.

**Rejected.** One shared password for both. A variable for each address, since an address is not a secret.

## Agents, executions and schedules

### The test endpoint of an agent is stored and never called

A developer gives a test endpoint for each agent, and the backend checks its format but never connects to it. Only the owner and the administrators see it. A server that calls any address chosen by a user is exposed to server side request forgery (SSRF, CWE-918), and OWASP says that when the destinations cannot be listed in advance a denylist is the best option and still not a wall. Storing the address as data avoids the problem entirely.

**Rejected.** Resolving the domain at publication, which does not stop DNS rebinding. Calling the address to prove that it answers.

**Sources.** OWASP [Server Side Request Forgery Prevention Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Server_Side_Request_Forgery_Prevention_Cheat_Sheet.html).

### An idempotency key is required to run an agent

The route that runs an agent requires the header `Idempotency-Key` with a UUID. This makes the route idempotent. A repeated request with the same key returns the saved result and charges nothing, so a retry or a replay cannot cause a double charge. The same key with another prompt answers 422, and a key whose first request is still running answers 409.

**Rejected.** An optional header, because a client that omits it can be charged twice by a retry.

**Sources.** IETF draft [The Idempotency-Key HTTP Header Field](https://datatracker.ietf.org/doc/draft-ietf-httpapi-idempotency-key-header/) and the [Stripe documentation](https://docs.stripe.com/api/idempotent_requests).

### Charge first, call the AI service outside the transaction, then pay or refund

An execution is charged and saved as pending in one transaction. The AI service is called after the commit, and a second transaction either pays the developer and the platform or returns the price through a new ledger entry, which is a compensating transaction that keeps the ledger append only. Each closing step applies only to a pending execution, so a payment and a refund cannot both happen. A pending execution older than two minutes is refunded the next time its owner reads the history or runs an agent. The developer runs the own agents for free.

**Rejected.** Paying the developer first, which would need two reversals on failure. Keeping the transaction open during the call.

### A key or a session in the same route

The routes that run agents accept an API key, as the case asks, or the session of the browser. Both paths call the same functions, so the code that charges exists once.

**Rejected.** Two separate routes, which would duplicate the charging code. Only the key, which would make the interface ask people to paste it.

**Sources.** OWASP [REST Security Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/REST_Security_Cheat_Sheet.html).

### Schedules use fixed intervals and the clock of MySQL

A recurring schedule runs every number of minutes, hours or days, from 5 minutes to 30 days. A conditional one runs when the balance is above a threshold, with at least 10 minutes between launches. Every time comes from `NOW()` of MySQL, so the robot, the backend and the database never compare two clocks. When the system was stopped and occurrences were missed, the schedule runs once and moves to the next future time, because running every missed occurrence would charge a user many times at once. An account can have 5 open schedules, and a schedule pauses itself after 3 failures in a row.

**Rejected.** Cron expressions, which need a library and make the backend validate free text.

**Sources.** Quartz Scheduler tutorials on [misfires](https://www.quartz-scheduler.org/documentation/quartz-2.3.0/tutorials/tutorial-lesson-04.html).

### A schedule is claimed with row locks and moved forward first

To launch a schedule the backend locks the account and then the schedule, checks again that it is due, and moves its next time forward in the same transaction. Only then it runs the agent with the same function as a normal execution. A second request waits for the lock, finds the schedule already moved and does nothing. The idempotency key of each launch is a UUID version 5 built from the schedule and the moment of the occurrence, so a launch claimed twice still charges once.

**Rejected.** `SKIP LOCKED`, which MySQL does not recommend for general work. A lease that repeats a launch after a crash, which adds states and cases.

**Sources.** MySQL page on [locking reads](https://dev.mysql.com/doc/refman/8.4/en/innodb-locking-reads.html) and [RFC 9562](https://www.rfc-editor.org/rfc/rfc9562.html).

## Web and network

### One check against CSRF for every request that changes data

A page of another site can make the browser send a request with the session cookie, which is called cross site request forgery (CSRF). `reject_forged_request` in `backend/app/security.py` runs before every request, and each one that is not `GET`, `HEAD` or `OPTIONS` needs the header `X-Requested-With` and a JSON body. A browser lets another origin add that header only after a preflight, which this backend never allows. A request with a `Bearer` key skips the check, because the browser does not add such a key by itself. `SameSite=Lax` stays as a second layer, because it covers sites and not ports, and another port of `localhost` counts as the same site.

**Rejected.** A synchronizer token, which adds state and changes in the interface. Checking `Origin`, which nginx and the development server make unreliable here. A decorator on each route, which a new route could miss.

**Sources.** OWASP [Cross-Site Request Forgery Prevention Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Cross-Site_Request_Forgery_Prevention_Cheat_Sheet.html) and [Flask web security](https://flask.palletsprojects.com/en/stable/web-security/).

### Text interpolation, a content policy and a cookie that scripts cannot read

To prevent cross site scripting (XSS, CWE-79), the views show data from users with the interpolation of Vue, which inserts it as text, and no view uses `v-html`. nginx adds a Content Security Policy that allows only the same origin, plus `nosniff`, `X-Frame-Options: DENY` and `Referrer-Policy: no-referrer`. The session cookie is `HttpOnly`, so `session.js` asks the backend who is signed in.

**Rejected.** A sanitizer such as DOMPurify, since no view needs HTML from users. A policy with nonces, which needs a new value on each response of static files.

**Sources.** [Vue security guide](https://vuejs.org/guide/best-practices/security.html) and OWASP [XSS Prevention Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Cross_Site_Scripting_Prevention_Cheat_Sheet.html).

### No CORS and no addresses taken from users

The interface and the API share one origin, so the backend sends no Cross-Origin Resource Sharing (CORS) header. The template returned any `Origin` with permission to send credentials. The template also had a route that called any address given in `?url=`, which was replaced by `GET /api/external-api/status`. That route asks the AI service for its list of models and answers one of two fixed sentences, and the reason of a failure goes only to the log.

**Rejected.** A list of allowed origins, because no other origin uses the API.

**Sources.** OWASP [HTML5 Security Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/HTML5_Security_Cheat_Sheet.html), [SSRF Prevention Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Server_Side_Request_Forgery_Prevention_Cheat_Sheet.html) and [Error Handling Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Error_Handling_Cheat_Sheet.html).

### No cached API answers and no version in the server header

Every answer under `/api/` carries `Cache-Control: no-store`, because the answers hold balances, prompts and the audit log, and a cache could expose sensitive data. The backend adds it, since nginx would drop the security headers in any `location` with its own `add_header`. nginx sends `server_tokens off`, so the version is hidden. The directory needs a session, so a visitor cannot list the names and roles of the accounts.

**Sources.** OWASP [HTTP Headers Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/HTTP_Headers_Cheat_Sheet.html).

### A local certificate authority made at the first start

The service `certs` creates a certificate authority, signs one certificate for each server and deletes the key of the authority, so no further certificate can be signed. Each server can read only its own key. Every connection uses TLS and checks the certificate and the name of the server, including the ones inside Docker, because passwords, keys and sessions cross them, and plain text would allow a man in the middle (MITM) attack. The services use TLS 1.3 between them, and port 8443 accepts 1.2 and 1.3 for older browsers.

**Rejected.** One self signed certificate per server, which every client would have to trust separately. Keeping the key of the authority, which could sign anything. Certificates in the repository, which would share the private keys. mkcert, which has to be installed on each machine. Plain text inside the Docker network.

**Sources.** OWASP [Transport Layer Security Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Transport_Layer_Security_Cheat_Sheet.html) and the [Mozilla TLS guidelines](https://ssl-config.mozilla.org/guidelines/latest.json).

### Services run as users without privileges

Every service that stays running uses a fixed user id without root rights, and the files copied into the images belong to root, so a compromised process cannot change its own program or escalate privileges. The ids are fixed because each private key belongs to the user that reads it. Only `certs` runs as root, because it must give each key to another user. It drops all capabilities except `CHOWN` and `DAC_READ_SEARCH`, has no network and exits before the servers start.

**Sources.** OWASP [Docker Security Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Docker_Security_Cheat_Sheet.html) and [capabilities(7)](https://man7.org/linux/man-pages/man7/capabilities.7.html).

### No default secrets and few published ports

No password or key has a value in the code, which avoids hard coded credentials (CWE-798). `docker-compose.yml` marks each one as required with `${VAR:?error}`, because an unset variable would otherwise become an empty password. MySQL publishes no port, and Mailpit is published on `127.0.0.1` only.

**Rejected.** Random values generated at startup, because the testers need to know the passwords.

**Sources.** Docker pages on [variable interpolation](https://docs.docker.com/compose/how-tos/environment-variables/variable-interpolation/) and [port publishing](https://docs.docker.com/engine/network/port-publishing/).

## Tests

### Tests only for a named behaviour

A unit test is written only when the behaviour it protects can be named, and the code is broken on purpose to see each new test fail. The rules are in `docs/TESTS.md`.

**Rejected.** A coverage target and a test for each method, which push people to write tests that check nothing.

**Sources.** [Software Engineering at Google](https://abseil.io/resources/swe-book/html/ch12.html), chapter 12, and Martin Fowler on [test coverage](https://martinfowler.com/bliki/TestCoverage.html).
