# Import libraries
from contextlib import contextmanager

# Import modules
from app import credentials


# Transaction that records the statements and answers the update of the hash
class FakeTx:
	def __init__(self, changed=1):
		self.changed = changed
		self.executed = []

	def execute(self, sql, params=()):
		self.executed.append((sql, params))
		return self.changed


# Use the fake transaction and record the writes of the other modules
def _use(monkeypatch, tx):
	calls = []

	@contextmanager
	def fake_transaction():
		yield tx

	monkeypatch.setattr(credentials, "transaction", fake_transaction)
	monkeypatch.setattr(
		credentials.email_tokens, "revoke_pending", lambda _tx, account_id, purpose: calls.append(("revoke", purpose))
	)
	monkeypatch.setattr(credentials.audit, "record", lambda *args, **kwargs: calls.append(("audit", args[1])))
	monkeypatch.setattr(
		credentials.sessions, "replace_all", lambda _tx, account_id: calls.append(("sessions", account_id)) or "tok"
	)
	return calls


# The update only applies while the hash is still the one that was checked
def test_the_update_checks_the_old_hash(monkeypatch):
	tx = FakeTx()
	_use(monkeypatch, tx)
	assert credentials.change_password(5, "old", "new") == "tok"
	sql, params = tx.executed[0]
	assert "password_hash = %s" in sql and sql.endswith("AND password_hash = %s")
	assert params == ("new", 5, "old")


# A good change cancels the recovery links, writes the event and replaces the sessions
def test_a_good_change_does_everything_in_the_same_transaction(monkeypatch):
	calls = _use(monkeypatch, FakeTx())
	credentials.change_password(5, "old", "new")
	assert calls == [("revoke", "reset_password"), ("audit", "password_changed"), ("sessions", 5)]


# A lost race changes nothing else
def test_a_lost_race_touches_nothing_else(monkeypatch):
	calls = _use(monkeypatch, FakeTx(changed=0))
	assert credentials.change_password(5, "old", "new") is None
	assert calls == []
