
import os
import mysql.connector
from .config import db_params

RETENTION_MONTHS = 12
BATCH_SIZE = 500


def connect():
    params = db_params()
    params["user"] = os.environ["DB_RETENTION_USER"]
    params["password"] = os.environ["DB_RETENTION_PASSWORD"]
    return mysql.connector.connect(**params)


def purge_expired_events(dry_run=True):
    connection = connect()
    cursor = None

    try:
        cursor = connection.cursor()

        retention_condition = (
            f"created_at < UTC_TIMESTAMP() "
            f"- INTERVAL {RETENTION_MONTHS} MONTH "
            f"AND action <> 'privacy_accepted'"
        )

        cursor.execute(
            f"SELECT COUNT(*) FROM audit_events WHERE {retention_condition}"
        )
        expired = cursor.fetchone()[0]

        if dry_run:
            return {
                "expired": expired,
                "deleted": 0,
                "dry_run": True
            }

        deleted = 0

        while True:
            cursor.execute(
                f"DELETE FROM audit_events "
                f"WHERE {retention_condition} "
                f"LIMIT %s",
                (BATCH_SIZE,)
            )

            batch = cursor.rowcount
            connection.commit()
            deleted += batch

            if batch < BATCH_SIZE:
                break

        return {
            "expired": expired,
            "deleted": deleted,
            "dry_run": False
        }

    except Exception:
        connection.rollback()
        raise

    finally:
        if cursor is not None:
            cursor.close()
        connection.close()


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    print(purge_expired_events(dry_run=not args.apply))
