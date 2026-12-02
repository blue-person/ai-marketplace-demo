# Contributing

These are the rules of the team for changing the code.

## Security

* SQL statements use `%s` placeholders and never join strings with request data.
* A response lists its fields one by one and never returns a whole row, so the password hash cannot leak.
* Every route that is not public checks the role and the owner through `require` in `backend/app/rbac.py`. Hiding a button in the interface is not a control.
* A route reads its body with `read_json_object` in `backend/app/security.py`, and an action that changes data uses `POST`, `PUT` or `DELETE`.
* Every action that changes data or is refused writes an event with `audit.record` in its transaction, or `audit.record_alone` when there is none. A new action goes in `ACTIONS` of `backend/app/audit.py`, and a new category also goes in the `ENUM` of `database/init/05-audit.sql`. Events never hold passwords, hashes or keys.
* A new table needs its `GRANT` line in `database/init/99-app-user.sh`. A table that is only appended to gets `SELECT` and `INSERT` only.
* A change of balance runs in one transaction that locks the rows involved in order of id.
* Real keys and the `.env` file stay out of the repository, and all data in the seed and the tests is invented.

## Code

* Names, routes, tables, interface text and comments are in English.
* Variables and functions use `snake_case`, constants `SNAKE_CASE` and classes `PascalCase`.
* Each area of the API lives in its own `routes_<area>.py` blueprint, and business rules stay out of the Vue views.
* Each external library is imported by one module only.
* Python uses tabs and is formatted with `ruff format`, with the settings of `ruff.toml`. Dependencies are added with `uv add` inside `backend` or `mock-api`, never by editing `pyproject.toml` or `uv.lock` by hand.
* Vue and JavaScript are formatted with `npm run format` inside `frontend`.

## Comments

* One line, on its own line, in English, without a final period.
* No docstrings, block comments, decoration or comments that describe a whole file.
* Imports go under `# Import libraries` and `# Import modules`, and constants under `# Constants` without a comment for each one.
* Each function, class or other definition has one short comment above it.
* Inside a function, only a step that is hard to understand at first sight gets a comment.
* A blank line goes before each comment, except the first one of the file.

## Tests

The unit tests run from `backend` with `uv run python -m pytest tests`, and `scripts/concurrency_check.py` checks the parts that need MySQL. `docs/TESTS.md` explains how a test is chosen.

## Decisions

A choice that a reader could question goes in `docs/DECISIONS.md`, with what was decided, why, what was rejected and the sources.

## Before delivering

Start from scratch with `docker compose down -v` and `docker compose up --build`, and check the main flows. Update `docs/ENTREGA.md` with the real state of each module. Build the ZIP with `uv run scripts/package.py --group NAME`, which prints the fingerprint to register on the platform.
