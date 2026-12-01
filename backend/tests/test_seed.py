# Import libraries
from decimal import Decimal
import pytest

# Import modules
from app import passwords, seed
from app.agents import REJECTION_REASONS, validate_submission
from app.config import load_case
from app.schedules import validate_schedule
from app.seed import check_admin_passwords, read_service_key


# The delivery asks for two accounts of each role that signs in
def test_the_case_offers_two_administrators(monkeypatch):
	monkeypatch.setenv("CASE", "marketplace")
	assert [account["role"] for account in load_case()["admin_accounts"]] == ["admin", "admin"]


# A key of 32 characters is the shortest that is accepted
def test_accepts_a_service_key_of_32_characters(monkeypatch):
	monkeypatch.setenv("ROBOT_KEY", "k" * 32)
	assert read_service_key("ROBOT_KEY") == "k" * 32


# A key of 31 characters is refused
def test_refuses_a_service_key_of_31_characters(monkeypatch):
	monkeypatch.setenv("ROBOT_KEY", "k" * 31)
	with pytest.raises(SystemExit):
		read_service_key("ROBOT_KEY")


# A missing key is refused
def test_refuses_a_missing_service_key(monkeypatch):
	monkeypatch.delenv("ROBOT_KEY", raising=False)
	with pytest.raises(SystemExit):
		read_service_key("ROBOT_KEY")


# The placeholder of the example file is too short to be accepted
def test_refuses_the_placeholder_of_the_example_file(monkeypatch):
	monkeypatch.setenv("ROBOT_KEY", "change-me")
	with pytest.raises(SystemExit):
		read_service_key("ROBOT_KEY")


# The agents of the case follow the same rules as the ones that developers publish
def test_the_agents_of_the_case_pass_the_publication_rules(monkeypatch):
	monkeypatch.setenv("CASE", "marketplace")
	case = load_case()
	for agent in case["agents"]:
		clean = validate_submission(agent, [agent["model"]])
		assert clean["price_usd"] == Decimal(agent["price_usd"])
		assert agent["status"] in ("pending", "approved", "rejected")


# The case has an agent in each status and a reason only for the rejected one
def test_the_case_has_an_agent_in_each_status_and_a_reason_only_for_the_rejected_one(monkeypatch):
	monkeypatch.setenv("CASE", "marketplace")
	agents = load_case()["agents"]
	assert {agent["status"] for agent in agents} == {"pending", "approved", "rejected"}
	for agent in agents:
		assert (agent["status"] == "rejected") == ("rejection_reason" in agent)
		assert agent.get("rejection_reason", "other") in REJECTION_REASONS


# The developers of the agents are test accounts of the case with the developer role
def test_the_developers_of_the_agents_are_developer_accounts_of_the_case(monkeypatch):
	monkeypatch.setenv("CASE", "marketplace")
	case = load_case()
	developers = {account["email"] for account in case["test_accounts"] if account["role"] == "developer"}
	assert {agent["developer"] for agent in case["agents"]} <= developers


# The schedules of the case follow the same rules as the ones that people create
def test_the_schedules_of_the_case_pass_the_creation_rules(monkeypatch):
	monkeypatch.setenv("CASE", "marketplace")
	for item in load_case()["schedules"]:
		assert validate_schedule({**item, "agent_id": 1})["kind"] == item["kind"]


# The case has a recurring, a conditional and a paused schedule
def test_the_case_has_a_recurring_a_conditional_and_a_paused_schedule(monkeypatch):
	monkeypatch.setenv("CASE", "marketplace")
	items = load_case()["schedules"]
	assert {item["kind"] for item in items} == {"recurring", "conditional"}
	assert [item["status"] for item in items if "status" in item] == ["paused"]


# The accounts and the agents of the schedules exist in the case and the agents are approved
def test_the_schedules_of_the_case_use_accounts_and_approved_agents_of_the_case(monkeypatch):
	monkeypatch.setenv("CASE", "marketplace")
	case = load_case()
	owners = {account["email"]: account["role"] for account in case["test_accounts"]}
	approved = {(agent["developer"], agent["name"]) for agent in case["agents"] if agent["status"] == "approved"}
	for item in case["schedules"]:
		assert owners[item["account"]] in ("developer", "company")
		assert (item["developer"], item["agent"]) in approved


# Administrators of the tests, with the variable that holds the password of each one
ADMINS = [
	{"name": "John Doe", "email": "john@marketplace.test", "password_env": "TEST_JOHN_PASSWORD"},
	{"name": "Jane Doe", "email": "jane@marketplace.test", "password_env": "TEST_JANE_PASSWORD"},
]


# Give each administrator of the tests a password through the environment
def _set_passwords(monkeypatch, john, jane):
	monkeypatch.setenv("TEST_JOHN_PASSWORD", john)
	monkeypatch.setenv("TEST_JANE_PASSWORD", jane)


# Passwords that are hard to guess let the seed go on
def test_the_seed_accepts_strong_administrator_passwords(monkeypatch):
	_set_passwords(monkeypatch, "Violin7Harbor!Quartz42", "Tangerine-Violin-Harbor-Quartz1")
	check_admin_passwords(ADMINS)


# A weak password stops the seed with the name of the variable and without the password
@pytest.mark.parametrize("weak", ["change-me", "Qwerty123456789!", "x" * 80, ""])
def test_the_seed_stops_for_a_weak_administrator_password(monkeypatch, weak):
	_set_passwords(monkeypatch, "Violin7Harbor!Quartz42", weak)
	with pytest.raises(SystemExit) as stop:
		check_admin_passwords(ADMINS)
	message = str(stop.value)
	assert "TEST_JANE_PASSWORD" in message
	assert "TEST_JOHN_PASSWORD" not in message
	assert weak not in message or weak == ""


# A missing variable counts as an empty password and stops the seed
def test_the_seed_stops_when_the_password_variable_is_missing(monkeypatch):
	monkeypatch.setenv("TEST_JOHN_PASSWORD", "Violin7Harbor!Quartz42")
	monkeypatch.delenv("TEST_JANE_PASSWORD", raising=False)
	with pytest.raises(SystemExit):
		check_admin_passwords(ADMINS)


# An administrator needs a score of four, which is higher than the score of a public account
def test_the_seed_asks_administrators_for_a_score_of_four(monkeypatch):
	result = {"score": 3, "feedback": {"warning": "", "suggestions": []}}
	monkeypatch.setattr(passwords, "zxcvbn", lambda password, user_inputs=None: result)
	_set_passwords(monkeypatch, "Violin7Harbor!Quartz42", "Tangerine-Violin-Harbor-Quartz1")
	with pytest.raises(SystemExit):
		check_admin_passwords(ADMINS)
	result["score"] = 4
	check_admin_passwords(ADMINS)


# The name and the email of the administrator count as guesses
def test_the_seed_counts_the_words_of_the_administrator(monkeypatch):
	_set_passwords(monkeypatch, "Quokka2026!Quokka2026!", "Violin7Harbor!Quartz42")
	check_admin_passwords([{**ADMINS[1], "password_env": "TEST_JOHN_PASSWORD"}])
	with pytest.raises(SystemExit):
		check_admin_passwords(
			[{"name": "Quokka Smith", "email": "q@marketplace.test", "password_env": "TEST_JOHN_PASSWORD"}]
		)


# The email of the administrator counts as guesses too
def test_the_seed_counts_the_email_of_the_administrator(monkeypatch):
	monkeypatch.setenv("TEST_JOHN_PASSWORD", "Quokka2026!Quokka2026!")
	admin = {"name": "Other Person", "email": "quokka@marketplace.test", "password_env": "TEST_JOHN_PASSWORD"}
	with pytest.raises(SystemExit):
		check_admin_passwords([admin])


# The seed stops for a weak administrator password before it opens the database
def test_the_seed_checks_the_administrators_before_it_connects(monkeypatch):
	monkeypatch.setenv("CASE", "marketplace")
	monkeypatch.setenv("SEED_PASSWORD", "Violin7Harbor!Quartz42")
	monkeypatch.setenv("JOHN_ADMIN_PASSWORD", "change-me")
	monkeypatch.setenv("JANE_ADMIN_PASSWORD", "Violin7Harbor!Quartz42")
	monkeypatch.setattr(seed, "connect", lambda: pytest.fail("the seed must stop before it connects"))
	with pytest.raises(SystemExit) as stop:
		seed.main()
	assert "JOHN_ADMIN_PASSWORD" in str(stop.value)
