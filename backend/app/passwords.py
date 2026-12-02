# Import libraries
import re
import secrets
import unicodedata
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from zxcvbn import zxcvbn

# Constants
MIN_PASSWORD_LENGTH = 15
MAX_PASSWORD_LENGTH = 64
MIN_PASSWORD_SCORE = 3
ADMIN_MIN_PASSWORD_SCORE = 4
PASSWORD_RULES = (
	f"The password must have between {MIN_PASSWORD_LENGTH} and {MAX_PASSWORD_LENGTH} characters, "
	"with an uppercase letter, a lowercase letter, a number and a symbol, and it must not be easy to guess."
)
WORD_SEPARATORS = re.compile(r"[\W_]+")
TIME_COST = 2
MEMORY_COST_KIB = 19 * 1024
PARALLELISM = 1

# Argon2 hasher with the cost settings
_hasher = PasswordHasher(time_cost=TIME_COST, memory_cost=MEMORY_COST_KIB, parallelism=PARALLELISM)

# Dummy hash that makes a missing account cost the same as a wrong password
_DUMMY_HASH = _hasher.hash(secrets.token_urlsafe(16))


# True for a punctuation mark or a symbol according to the Unicode categories
def _is_symbol(character: str) -> bool:
	return unicodedata.category(character)[0] in ("P", "S")


# True when the password has the length and the kinds of characters that the rules ask for
def is_acceptable_password(password: str) -> bool:
	if not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:
		return False
	has_uppercase = any(character.isupper() for character in password)
	has_lowercase = any(character.islower() for character in password)
	has_number = any(character.isdecimal() for character in password)
	has_symbol = any(_is_symbol(character) for character in password)
	return has_uppercase and has_lowercase and has_number and has_symbol


# End a sentence of the estimator with one period
def _as_sentence(text: str) -> str:
	return text.rstrip(". ") + "."


# Minimum score of the estimator for the role, higher for an administrator
def required_score(role: str) -> int:
	return ADMIN_MIN_PASSWORD_SCORE if role == "admin" else MIN_PASSWORD_SCORE


# Return why the password is too easy to guess or None, and the words of the account count as guesses too
def find_weakness(password: str, *account_texts: str, min_score: int = MIN_PASSWORD_SCORE) -> str | None:
	words = [word for text in account_texts for word in WORD_SEPARATORS.split(text) if word]

	# The estimator fails with an empty password and above its own limit, so those get a reason and not an error
	if not password:
		return "The password is empty."
	if len(password) > MAX_PASSWORD_LENGTH:
		return f"The password has more than {MAX_PASSWORD_LENGTH} characters."
	result = zxcvbn(password, user_inputs=words)
	if result["score"] >= min_score:
		return None

	# The warning and the suggestions of the estimator tell the person what to change
	feedback = result["feedback"]
	sentences = ["The password is too easy to guess."]
	sentences += [_as_sentence(text) for text in [feedback["warning"], *feedback["suggestions"]] if text]
	return " ".join(sentences)


# The salt and the settings are stored inside the hash itself
def hash_password(password: str) -> str:
	return _hasher.hash(password)


# A wrong password or a missing or malformed hash counts as a failed check
def verify_password(stored_hash: str | None, password: str) -> bool:
	hash_to_check = _DUMMY_HASH if stored_hash is None else stored_hash
	try:
		matches = _hasher.verify(hash_to_check, password)
	except (VerificationError, InvalidHashError):
		return False

	# A missing account cannot match even though the dummy hash was checked
	return matches and stored_hash is not None


# True when the hash was made with older settings and should be replaced
def needs_rehash(stored_hash: str) -> bool:
	return _hasher.check_needs_rehash(stored_hash)
