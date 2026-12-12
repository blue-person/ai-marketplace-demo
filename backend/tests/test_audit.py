# Import libraries
import json
import re
from decimal import Decimal
from pathlib import Path
import pytest
from flask import Flask
from mysql.connector import errors

# Import modules
from app import audit

# Constants
SCHEMA = Path(__file__).resolve().parents[2] / "database" / "init" / "05-audit.sql"


# Transaction double that keeps the statements it receives
class FakeTransaction:
	def __init__(self):
		self.inserts = []

	def insert(self, sql, params=()):
		self.inserts.append((sql, params))
		return 1


# The category of an event comes from its action and nobody passes it
def test_record_stores_the_category_of_the_action():
	tx = FakeTransaction()
	audit.record(tx, "authn_login_fail", "failure", None, target_label="a@b.test")
	_sql, params = tx.inserts[0]
	assert params[:3] == ("authn", "authn_login_fail", "failure")


# An unknown action is a code error and is not stored
def test_record_refuses_an_unknown_action():
	tx = FakeTransaction()
	with pytest.raises(ValueError):
		audit.record(tx, "made_up_action", "success", 1)
	assert tx.inserts == []


# An outcome other than success or failure cannot be stored
def test_record_refuses_an_unknown_outcome():
	with pytest.raises(ValueError):
		audit.record(FakeTransaction(), "authn_logout", "maybe", 1)


# A Decimal amount is stored as text because JSON has no decimal type
def test_record_stores_a_decimal_amount_as_text():
	tx = FakeTransaction()
	audit.record(tx, "credit_transfer", "success", 1, 2, details={"amount": Decimal("5.00")})
	assert json.loads(tx.inserts[0][1][-1]) == {"amount": "5.00"}


# An event without details stores NULL and not the text null
def test_record_stores_no_details_as_null():
	tx = FakeTransaction()
	audit.record(tx, "authn_logout", "success", 1)
	assert tx.inserts[0][1][-1] is None


# A database failure does not break the request that logs the event
def test_record_alone_does_not_raise_when_the_database_fails(monkeypatch):
	def broken_transaction():
		raise errors.DatabaseError(msg="down", errno=2003)

	monkeypatch.setattr(audit, "transaction", broken_transaction)
	audit.record_alone("authz_fail", "failure", 1)


# A wrong action still raises even in the safe variant
def test_record_alone_still_refuses_an_unknown_action():
	with pytest.raises(ValueError):
		audit.record_alone("made_up_action", "success", 1)


# Without filters the query has no WHERE clause
def test_list_events_without_filters_has_no_where(monkeypatch):
	calls = []
	monkeypatch.setattr(audit, "query", lambda sql, params=(), one=False: calls.append((sql, params)) or [])
	audit.list_events()
	sql, params = calls[0]
	assert "WHERE" not in sql
	assert params == (audit.PAGE_SIZE,)


# A filter value travels as a parameter and never inside the SQL text
def test_list_events_sends_the_filter_as_a_parameter(monkeypatch):
	calls = []
	monkeypatch.setattr(audit, "query", lambda sql, params=(), one=False: calls.append((sql, params)) or [])
	audit.list_events(category="x' OR '1'='1")
	sql, params = calls[0]
	assert "x' OR" not in sql
	assert params == ("x' OR '1'='1", audit.PAGE_SIZE)


# The account email matches the actor and the target and the label
def test_list_events_filters_an_account_by_email_on_the_three_columns(monkeypatch):
	calls = []
	monkeypatch.setattr(audit, "query", lambda sql, params=(), one=False: calls.append((sql, params)) or [])
	audit.list_events(account_email="a@b.test")
	sql, params = calls[0]
	assert "actor.email = %s" in sql and "target.email = %s" in sql and "e.target_label = %s" in sql
	assert params == ("a@b.test", "a@b.test", "a@b.test", audit.PAGE_SIZE)


# Two filters are joined with AND and keep the order of their values
def test_list_events_joins_the_filters_with_and(monkeypatch):
	calls = []
	monkeypatch.setattr(audit, "query", lambda sql, params=(), one=False: calls.append((sql, params)) or [])
	audit.list_events(category="authn", before_id=40)
	sql, params = calls[0]
	assert "e.category = %s AND e.id < %s" in sql
	assert params == ("authn", 40, audit.PAGE_SIZE)


# The details come back as a dictionary and not as JSON text
def test_list_events_returns_the_details_as_a_dictionary(monkeypatch):
	rows = [{"id": 1, "details": '{"from": "A", "to": "B"}'}]
	monkeypatch.setattr(audit, "query", lambda sql, params=(), one=False: rows)
	assert audit.list_events()[0]["details"] == {"from": "A", "to": "B"}


# Code and table must list the same categories
def test_every_category_of_the_code_exists_in_the_table():
	enum = re.search(r"category\s+ENUM\(([^)]*)\)", SCHEMA.read_text()).group(1)
	table_categories = set(re.findall(r"'(\w+)'", enum))
	assert set(audit.ACTIONS.values()) == table_categories


# The three events of the catalog belong to the agent category
@pytest.mark.parametrize("action", ["agent_submitted", "agent_approved", "agent_rejected"])
def test_the_agent_events_are_stored_in_the_agent_category(action):
	tx = FakeTransaction()
	audit.record(tx, action, "success", 3, 3, details={"agent_id": 7})
	_sql, params = tx.inserts[0]
	assert params[:3] == ("agent", action, "success")


# The acceptance of the privacy notice is stored with its version in the registration category
def test_the_privacy_acceptance_is_stored_in_the_registration_category():
	tx = FakeTransaction()
	audit.record(tx, "privacy_accepted", "success", 4, 4, details={"version": "2026-12-12"})
	_sql, params = tx.inserts[0]
	assert params[:3] == ("registration", "privacy_accepted", "success")
	assert json.loads(params[-1]) == {"version": "2026-12-12"}


# Write an event inside a request that comes from the given address and browser
def _record_in_request(address="10.0.0.5", agent="Test Browser/1.0", **extra):
	tx = FakeTransaction()
	headers = {"User-Agent": agent} if agent is not None else {}
	with Flask("test").test_request_context(headers=headers, environ_base={"REMOTE_ADDR": address}, **extra):
		audit.record(tx, "authn_logout", "success", 1)
	return tx.inserts[0][1]


# The address and the browser text of the request are stored before the details
def test_record_stores_the_origin_of_the_request():
	params = _record_in_request()
	assert params[6:8] == ("10.0.0.5", "Test Browser/1.0")


# An IPv6 address is stored in its normal text form
def test_record_stores_an_ipv6_address():
	assert _record_in_request(address="2001:db8::1")[6] == "2001:db8::1"


# Outside a request there is no origin to store
def test_record_outside_a_request_stores_no_origin():
	tx = FakeTransaction()
	audit.record(tx, "authn_logout", "success", 1)
	assert tx.inserts[0][1][6:8] == (None, None)


# A value that is not an address is dropped and not stored as text
@pytest.mark.parametrize("address", ["not an address", "", "999.1.1.1", "1.1.1.1, 2.2.2.2"])
def test_record_drops_an_address_that_is_not_valid(address):
	assert _record_in_request(address=address)[6] is None


# A long browser text is cut to the size of the column
def test_record_cuts_a_long_user_agent():
	stored = _record_in_request(agent="A" * 1000)[7]
	assert stored == "A" * audit.MAX_USER_AGENT_LENGTH


# A request without the browser text stores NULL and not an empty text
def test_record_stores_no_user_agent_as_null():
	assert _record_in_request(agent=None)[7] is None


# The statement names the two columns in the same order as the values
def test_the_insert_lists_the_origin_columns_in_order():
	tx = FakeTransaction()
	audit.record(tx, "authn_logout", "success", 1)
	sql, params = tx.inserts[0]
	assert "target_label, source_ip, user_agent, details" in sql
	assert sql.count("%s") == len(params) == 9


# The list of events returns the origin columns
def test_list_events_selects_the_origin(monkeypatch):
	calls = []
	monkeypatch.setattr(audit, "query", lambda sql, params=(), one=False: calls.append((sql, params)) or [])
	audit.list_events()
	assert "e.source_ip, e.user_agent" in calls[0][0]


# The table has the two columns with room for an IPv6 address and the cut text
def test_the_table_has_the_origin_columns():
	text = SCHEMA.read_text()
	assert re.search(r"source_ip\s+VARCHAR\(45\)\s+NULL", text)
	assert re.search(r"user_agent\s+VARCHAR\(255\)\s+NULL", text)
	assert audit.MAX_USER_AGENT_LENGTH == 255
