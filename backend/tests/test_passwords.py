# Import libraries
import pytest
from argon2 import PasswordHasher

# Import modules
from app import passwords
from app.passwords import (
	ADMIN_MIN_PASSWORD_SCORE,
	MAX_PASSWORD_LENGTH,
	find_weakness,
	hash_password,
	is_acceptable_password,
	needs_rehash,
	verify_password,
)

# Constants
PASSWORD = "a-correct-horse-battery"


# The right password matches its own hash
def test_accepts_the_password_that_made_the_hash():
	assert verify_password(hash_password(PASSWORD), PASSWORD) is True


# Any other password does not match
def test_refuses_a_different_password():
	assert verify_password(hash_password(PASSWORD), "another-long-password") is False


# A missing account never matches even with the dummy hash check
def test_refuses_every_password_when_there_is_no_stored_hash():
	assert verify_password(None, PASSWORD) is False


# A damaged hash counts as a failed check and not as an error
def test_refuses_a_malformed_stored_hash():
	assert verify_password("not-a-hash", PASSWORD) is False


# The salt makes two hashes of one password different
def test_gives_different_hashes_to_the_same_password():
	assert hash_password(PASSWORD) != hash_password(PASSWORD)


# A hash made with the current settings does not need a replacement
def test_does_not_ask_to_rehash_a_current_hash():
	assert needs_rehash(hash_password(PASSWORD)) is False


# A hash made with weaker settings must be replaced
def test_asks_to_rehash_a_hash_made_with_weaker_settings():
	weak_hash = PasswordHasher(time_cost=1, memory_cost=8, parallelism=1).hash(PASSWORD)
	assert needs_rehash(weak_hash) is True


# A password with the right length and every kind of character is accepted
def test_accepts_a_password_that_meets_every_rule():
	assert is_acceptable_password("Correct-horse-battery-7") is True


# A password of 14 characters is too short and 15 is enough
def test_requires_at_least_fifteen_characters():
	assert is_acceptable_password("Abcdefghijkl-1") is False
	assert is_acceptable_password("Abcdefghijklm-1") is True


# A password of 64 characters fits and 65 does not
def test_accepts_at_most_sixty_four_characters():
	assert is_acceptable_password("A1-" + "x" * (MAX_PASSWORD_LENGTH - 3)) is True
	assert is_acceptable_password("A1-" + "x" * (MAX_PASSWORD_LENGTH - 2)) is False


# Each missing kind of character is refused
@pytest.mark.parametrize(
	"password",
	["correct-horse-battery-7", "CORRECT-HORSE-BATTERY-7", "Correct-horse-battery-x", "Correct horse battery 7"],
	ids=["no uppercase", "no lowercase", "no number", "only spaces and no symbol"],
)
def test_refuses_a_password_that_lacks_a_kind_of_character(password):
	assert is_acceptable_password(password) is False


# Accented letters and emoji follow the same rules as ASCII characters
def test_accepts_unicode_letters_and_symbols():
	assert is_acceptable_password("Contraseña-ñandú-9") is True
	assert is_acceptable_password("Contraseñalarga9🙂xx") is True


# A password that follows a known pattern gets a reason that the person can act on
@pytest.mark.parametrize(
	"password", ["Qwerty123456789!", "P@ssw0rd123456789", "Summer2026!Summer2026!", "Aa1!aaaaaaaaaaaa"]
)
def test_a_guessable_password_gets_a_reason(password):
	reason = find_weakness(password)
	assert reason.startswith("The password is too easy to guess. ")
	assert reason.endswith(".")
	assert ".." not in reason


# Passwords that are hard to guess have no weakness
@pytest.mark.parametrize(
	"password", ["A-very-long-password-1", "Violin7Harbor!Quartz42", "Tangerine-Violin-Harbor-Quartz1"]
)
def test_a_hard_to_guess_password_has_no_weakness(password):
	assert find_weakness(password) is None


# The longest password that the rules allow is scored and does not raise an error
def test_a_password_of_the_maximum_length_is_scored():
	assert find_weakness("Violin7Harbor!Quartz42" + "x9Q#" * 10 + "Zk") is None
	assert len("Violin7Harbor!Quartz42" + "x9Q#" * 10 + "Zk") == MAX_PASSWORD_LENGTH


# The words of the name and of the email count as guesses, split at spaces dots and the at sign
@pytest.mark.parametrize("texts", [("Quokka Smith",), ("Ann Lee", "quokka.smith@marketplace.test")])
def test_the_words_of_the_account_make_a_password_easier_to_guess(texts):
	assert find_weakness("Quokka2026!Quokka2026!") is None
	assert find_weakness("Quokka2026!Quokka2026!", *texts) is not None


# Text of the account that has no words does not break the check
def test_texts_without_words_are_ignored():
	assert find_weakness("Violin7Harbor!Quartz42", "", "...", "@") is None


# Estimator that answers with the score and the feedback that a test chooses
def _estimator(monkeypatch, score, warning="", suggestions=()):
	result = {"score": score, "feedback": {"warning": warning, "suggestions": list(suggestions)}}
	monkeypatch.setattr(passwords, "zxcvbn", lambda password, user_inputs=None: result)


# The minimum score is 3, so lower scores get a reason and the others do not
@pytest.mark.parametrize("score, refused", [(0, True), (1, True), (2, True), (3, False), (4, False)])
def test_the_minimum_score_is_three(monkeypatch, score, refused):
	_estimator(monkeypatch, score)
	assert (find_weakness("Violin7Harbor!Quartz42") is not None) is refused


# Each sentence of the reason ends with one period, whether or not the estimator wrote it
def test_the_reason_joins_the_warning_and_the_suggestions_as_sentences(monkeypatch):
	_estimator(monkeypatch, 1, "Straight rows of keys are easy to guess", ["Use a longer pattern.", "Add a word"])
	assert find_weakness("Violin7Harbor!Quartz42") == (
		"The password is too easy to guess. Straight rows of keys are easy to guess. Use a longer pattern. Add a word."
	)


# An estimator without a warning leaves only the suggestions
def test_the_reason_without_a_warning_keeps_the_suggestions(monkeypatch):
	_estimator(monkeypatch, 0, "", ["Add another word."])
	assert find_weakness("Violin7Harbor!Quartz42") == "The password is too easy to guess. Add another word."


# A higher minimum score refuses what the default accepts
@pytest.mark.parametrize("score, refused", [(2, True), (3, True), (4, False)])
def test_the_minimum_score_can_be_raised_to_four(monkeypatch, score, refused):
	_estimator(monkeypatch, score)
	assert (find_weakness("Violin7Harbor!Quartz42", min_score=ADMIN_MIN_PASSWORD_SCORE) is not None) is refused


# The score of an administrator is four
def test_the_score_of_an_administrator_is_four():
	assert ADMIN_MIN_PASSWORD_SCORE == 4


# An empty password gets a reason because the estimator fails with it
def test_an_empty_password_gets_a_reason(monkeypatch):
	monkeypatch.setattr(passwords, "zxcvbn", lambda *args, **kwargs: pytest.fail("the estimator must not run"))
	assert find_weakness("") == "The password is empty."


# A password above the maximum gets a reason and never reaches the estimator, which fails above 72 characters
@pytest.mark.parametrize("length", [MAX_PASSWORD_LENGTH + 1, 73, 200])
def test_a_password_above_the_maximum_gets_a_reason(monkeypatch, length):
	monkeypatch.setattr(passwords, "zxcvbn", lambda *args, **kwargs: pytest.fail("the estimator must not run"))
	assert find_weakness("a" * length) == f"The password has more than {MAX_PASSWORD_LENGTH} characters."


# An administrator needs a higher score than any other role
def test_the_required_score_is_higher_for_an_administrator():
	assert passwords.required_score("admin") == 4
	assert passwords.required_score("developer") == passwords.required_score("company") == 3
