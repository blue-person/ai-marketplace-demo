# Import libraries
import hashlib
from typing import NamedTuple

# Import modules
from . import audit
from .db import query, retry_on_deadlock, transaction

# Constants
MAX_FAILURES = 10
BASE_LOCK_SECONDS = 30 * 60
MAX_LOCK_SECONDS = 24 * 60 * 60
WINDOW_SECONDS = 24 * 60 * 60
PURGE_AFTER_SECONDS = 7 * 24 * 60 * 60
PURGE_BATCH = 100


# Result of counting an attempt and the lock state it leads to
class Reservation(NamedTuple):
	seconds_left: int | None = None
	closed_level: int | None = None
	closed_seconds: int | None = None


# Hash the email so the table never stores what was typed
def _key(email: str) -> str:
	return hashlib.sha256(email.encode("utf-8")).hexdigest()


# Lock seconds for a level that double until the maximum
def lock_seconds(level: int) -> int:
	return min(BASE_LOCK_SECONDS * 2 ** (level - 1), MAX_LOCK_SECONDS)


# Delete a batch of old rows so invented emails do not fill the table
def _purge_old_rows(tx) -> None:
	tx.execute(
		"DELETE FROM login_throttle WHERE updated_at < NOW() - INTERVAL %s SECOND "
		"AND (locked_until IS NULL OR locked_until < NOW()) LIMIT %s",
		(PURGE_AFTER_SECONDS, PURGE_BATCH),
	)


# Count the attempt before checking the password
@retry_on_deadlock
def reserve_attempt(email: str) -> Reservation:
	key = _key(email)

	# Create the row first so a first failure has a row to lock
	with transaction() as tx:
		created = tx.execute(
			"INSERT INTO login_throttle (email_hash) VALUES (%s) ON DUPLICATE KEY UPDATE email_hash = email_hash",
			(key,),
		)
		row = tx.query(
			"SELECT failures, lock_level, locked_until > NOW() AS locked, "
			"TIMESTAMPDIFF(SECOND, NOW(), locked_until) AS remaining, "
			"updated_at < NOW() - INTERVAL %s SECOND AS stale FROM login_throttle WHERE email_hash = %s FOR UPDATE",
			(WINDOW_SECONDS, key),
			one=True,
		)

		# A locked email skips the count and the password check
		if row["locked"]:
			return Reservation(seconds_left=max(row["remaining"], 1))
		failures = 1 if row["stale"] else row["failures"] + 1
		reservation = Reservation()
		if failures < MAX_FAILURES:
			tx.execute("UPDATE login_throttle SET failures = %s WHERE email_hash = %s", (failures, key))
		else:
			level = row["lock_level"] + 1
			seconds = lock_seconds(level)
			tx.execute(
				"UPDATE login_throttle SET failures = 0, lock_level = %s, locked_until = NOW() + INTERVAL %s SECOND "
				"WHERE email_hash = %s",
				(level, seconds, key),
			)
			reservation = Reservation(closed_level=level, closed_seconds=seconds)
		if created:
			_purge_old_rows(tx)
		return reservation


# Write the lock event only when the failed attempt closed the lock
def record_lock(reservation: Reservation, email: str, account_id: int | None) -> None:
	if reservation.closed_level is None:
		return
	audit.record_alone(
		"authn_account_locked",
		"failure",
		None,
		account_id,
		None if account_id else email[:254],
		{"level": reservation.closed_level, "seconds": reservation.closed_seconds},
	)


# Forget the failures of an email inside an open transaction
def clear_in(tx, email: str) -> None:
	tx.execute("DELETE FROM login_throttle WHERE email_hash = %s", (_key(email),))


# Forget the failures of an email after a good login
@retry_on_deadlock
def clear(email: str) -> None:
	with transaction() as tx:
		clear_in(tx, email)


# Remove an active lock and report whether one existed
@retry_on_deadlock
def unlock(email: str, account_id: int, admin_id: int) -> bool:

	# The condition on the lock makes a second unlock change nothing
	with transaction() as tx:
		changed = tx.execute(
			"DELETE FROM login_throttle WHERE email_hash = %s AND locked_until > NOW()",
			(_key(email),),
		)
		if not changed:
			return False
		audit.record(tx, "authn_account_unlocked", "success", admin_id, account_id)
		return True


# Map each locked email to the end of its lock
def locks_of(emails: list[str]) -> dict:
	if not emails:
		return {}
	keys = {_key(email): email for email in emails}

	# Join only the placeholders and pass the hashes as parameters
	placeholders = ", ".join(["%s"] * len(keys))
	rows = query(
		f"SELECT email_hash, locked_until FROM login_throttle WHERE locked_until > NOW() AND email_hash IN ({placeholders})",
		tuple(keys),
	)
	return {keys[row["email_hash"]]: row["locked_until"] for row in rows}
