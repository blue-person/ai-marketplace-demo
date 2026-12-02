# Import libraries
import hashlib
import pytest

# Import modules
from app import email_tokens


# Transaction that records the statements and answers the reads with the rows it was given
class FakeTx:
	def __init__(self, recent=None, changed=1, owner=7):
		self.recent = recent
		self.changed = changed
		self.owner = owner
		self.queries = []
		self.executed = []
		self.inserted = []

	def query(self, sql, params=(), one=False):
		self.queries.append(sql)
		if "FROM email_tokens WHERE account_id" in sql:
			return self.recent
		if "SELECT account_id" in sql:
			return {"account_id": self.owner}
		return None

	def execute(self, sql, params=()):
		self.executed.append((sql, params))
		return self.changed

	def insert(self, sql, params=()):
		self.inserted.append((sql, params))
		return 1


# A new token is returned once and only its hash is stored
def test_issue_stores_the_hash_and_returns_the_token():
	tx = FakeTx()
	token = email_tokens.issue(tx, 7, "verify_email")
	stored = tx.inserted[0][1]
	assert stored[0] == hashlib.sha256(token.encode()).hexdigest()
	assert token not in stored
	assert stored[1:3] == (7, "verify_email")


# The account row is locked before the cooldown is read, so simultaneous requests are served one at a time
def test_issue_locks_the_account_before_the_cooldown_check():
	tx = FakeTx()
	email_tokens.issue(tx, 7, "reset_password")
	assert "FOR UPDATE" in tx.queries[0]
	assert "FROM email_tokens" in tx.queries[1]
	assert "FOR UPDATE" in tx.queries[1]


# A recent token of the same account and purpose stops the new one
def test_issue_returns_none_and_stores_nothing_during_the_cooldown():
	tx = FakeTx(recent={"found": 1})
	assert email_tokens.issue(tx, 7, "reset_password") is None
	assert tx.inserted == []


# Two tokens are never equal and have enough random bytes
def test_tokens_are_random_and_long():
	first = email_tokens.issue(FakeTx(), 7, "verify_email")
	second = email_tokens.issue(FakeTx(), 7, "verify_email")
	assert first != second
	assert len(first) >= 43


# The recovery link lasts at most 10 minutes and the verification link one day
def test_lifetimes():
	assert email_tokens.LIFETIME_SECONDS["verify_email"] == 86400
	assert email_tokens.LIFETIME_SECONDS["reset_password"] == 600
	tx = FakeTx()
	email_tokens.issue(tx, 7, "reset_password")
	assert tx.inserted[0][1][3] == 600


# A purpose that is not defined is refused before anything is written
def test_issue_refuses_an_unknown_purpose():
	tx = FakeTx()
	with pytest.raises(KeyError):
		email_tokens.issue(tx, 7, "login")
	assert tx.queries == [] and tx.inserted == []


# The statement that accepts a token checks the purpose, the use and the expiry in the same place
def test_consume_checks_everything_in_one_update():
	tx = FakeTx()
	assert email_tokens.consume(tx, "abc", "verify_email") == 7
	sql, params = tx.executed[0]
	assert "used_at IS NULL" in sql and "expires_at > NOW(3)" in sql and "purpose = %s" in sql
	assert params == (hashlib.sha256(b"abc").hexdigest(), "verify_email")


# When the update changes no row the token is refused and the account is not read
def test_consume_returns_none_when_nothing_changed():
	tx = FakeTx(changed=0)
	assert email_tokens.consume(tx, "abc", "verify_email") is None
	assert tx.queries == []


# Cancelling the links of an account only touches the ones that were not used
def test_revoke_pending_only_touches_unused_tokens():
	tx = FakeTx(changed=2)
	assert email_tokens.revoke_pending(tx, 7, "reset_password") == 2
	sql, params = tx.executed[0]
	assert "used_at IS NULL" in sql
	assert params == (7, "reset_password")


# A notice is reserved once an hour for each account and purpose
def test_a_notice_is_reserved_only_when_the_cooldown_allows_it():
	assert email_tokens.claim_notice(FakeTx(), 7, "registration_notice") is True
	assert email_tokens.claim_notice(FakeTx(recent={"found": 1}), 7, "registration_notice") is False
	assert email_tokens.COOLDOWN_SECONDS["registration_notice"] == 3600
	assert email_tokens.COOLDOWN_SECONDS["lock_notice"] == 3600
	assert email_tokens.COOLDOWN_SECONDS["pending_notice"] == 3600
	assert email_tokens.COOLDOWN_SECONDS["verify_email"] == 60


# Looking at a token does not spend it and uses the same conditions as spending it
def test_peek_reads_with_the_conditions_of_consume(monkeypatch):
	seen = []
	monkeypatch.setattr(
		email_tokens, "query", lambda sql, params=(), one=False: seen.append((sql, params)) or {"account_id": 7}
	)
	assert email_tokens.peek("abc", "reset_password") == 7
	sql, params = seen[0]
	assert (
		sql.startswith("SELECT") and "used_at IS NULL" in sql and "expires_at > NOW(3)" in sql and "purpose = %s" in sql
	)
	assert params == (hashlib.sha256(b"abc").hexdigest(), "reset_password")


# A token that is not valid has no account
def test_peek_returns_none_for_an_invalid_token(monkeypatch):
	monkeypatch.setattr(email_tokens, "query", lambda sql, params=(), one=False: None)
	assert email_tokens.peek("abc", "reset_password") is None
