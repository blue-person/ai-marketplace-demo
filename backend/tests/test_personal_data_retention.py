
import pytest

from app import personal_data_retention as retention


class FakeTransaction:
    def __init__(self, request=None, account=None, execute_results=None):
        self.request = request
        self.account = account
        self.execute_results = list(execute_results or [])
        self.queries = []
        self.executions = []

    def query(self, sql, params=(), one=False):
        self.queries.append((sql, params, one))

        if "FROM privacy_deletion_requests" in sql:
            return self.request

        if "FROM accounts" in sql:
            return self.account

        return None

    def execute(self, sql, params=()):
        self.executions.append((sql, params))

        if self.execute_results:
            return self.execute_results.pop(0)

        return 1


class FakeTransactionContext:
    def __init__(self, tx):
        self.tx = tx

    def __enter__(self):
        return self.tx

    def __exit__(self, exc_type, exc_value, traceback):
        return False


def test_preview_expired_requests_returns_count(monkeypatch):
    calls = []

    def fake_query(sql, params=(), one=False):
        calls.append((sql, params, one))
        return {"total": 3}

    monkeypatch.setattr(retention, "query", fake_query)

    result = retention.preview_expired_requests()

    assert result == 3
    assert calls[0][2] is True
    assert "due_at <= UTC_TIMESTAMP()" in calls[0][0]
    assert "processed_at IS NULL" in calls[0][0]


def test_preview_expired_requests_returns_zero(monkeypatch):
    monkeypatch.setattr(
        retention,
        "query",
        lambda sql, params=(), one=False: {"total": 0},
    )

    assert retention.preview_expired_requests() == 0


def test_anonymize_account_returns_false_without_expired_request(monkeypatch):
    tx = FakeTransaction(request=None, account={"id": 10})

    monkeypatch.setattr(
        retention,
        "transaction",
        lambda: FakeTransactionContext(tx),
    )

    result = retention.anonymize_account(10)

    assert result is False
    assert tx.executions == []
    assert len(tx.queries) == 1


def test_anonymize_account_returns_false_for_system_account(monkeypatch):
    tx = FakeTransaction(
        request={"id": 5},
        account=None,
    )

    monkeypatch.setattr(
        retention,
        "transaction",
        lambda: FakeTransactionContext(tx),
    )

    result = retention.anonymize_account(1)

    assert result is False
    assert tx.executions == []
    assert len(tx.queries) == 2


def test_anonymize_account_executes_all_expected_updates(monkeypatch):
    tx = FakeTransaction(
        request={"id": 25},
        account={"id": 10},
        execute_results=[1, 1, 1, 1, 1, 1, 1],
    )

    monkeypatch.setattr(
        retention,
        "transaction",
        lambda: FakeTransactionContext(tx),
    )

    result = retention.anonymize_account(10)

    assert result is True
    assert len(tx.executions) == 7

    sql_statements = [sql for sql, _ in tx.executions]

    expected_tables = [
        "UPDATE sessions",
        "UPDATE email_tokens",
        "UPDATE api_keys",
        "UPDATE scheduled_executions",
        "UPDATE executions",
        "UPDATE accounts",
        "UPDATE privacy_deletion_requests",
    ]

    for expected in expected_tables:
        assert any(expected in sql for sql in sql_statements)

    assert not any(
        "UPDATE audit_events" in sql
        for sql in sql_statements
    )


def test_anonymize_account_preserves_account_identifier(monkeypatch):
    tx = FakeTransaction(
        request={"id": 25},
        account={"id": 10},
        execute_results=[1, 1, 1, 1, 1, 1, 1],
    )

    monkeypatch.setattr(
        retention,
        "transaction",
        lambda: FakeTransactionContext(tx),
    )

    assert retention.anonymize_account(10) is True

    account_update = next(
        (sql, params)
        for sql, params in tx.executions
        if "UPDATE accounts" in sql
    )

    sql, params = account_update

    assert "WHERE id = %s" in sql
    assert params[-1] == 10
    assert "balance" not in sql.lower()


def test_anonymize_account_preserves_financial_records(monkeypatch):
    tx = FakeTransaction(
        request={"id": 25},
        account={"id": 10},
        execute_results=[1, 1, 1, 1, 1, 1, 1],
    )

    monkeypatch.setattr(
        retention,
        "transaction",
        lambda: FakeTransactionContext(tx),
    )

    assert retention.anonymize_account(10) is True

    sql_statements = [sql.lower() for sql, _ in tx.executions]

    assert not any("delete from ledger_entries" in sql for sql in sql_statements)
    assert not any("delete from transfers" in sql for sql in sql_statements)
    assert not any("update ledger_entries" in sql for sql in sql_statements)
    assert not any("update transfers" in sql for sql in sql_statements)


def test_anonymize_account_does_not_modify_audit_events(monkeypatch):
    tx = FakeTransaction(
        request={"id": 25},
        account={"id": 10},
        execute_results=[1, 1, 1, 1, 1, 1, 1],
    )

    monkeypatch.setattr(
        retention,
        "transaction",
        lambda: FakeTransactionContext(tx),
    )

    assert retention.anonymize_account(10) is True

    assert not any(
        "audit_events" in sql.lower()
        for sql, _ in tx.executions
    )


def test_anonymize_account_uses_anonymized_values(monkeypatch):
    tx = FakeTransaction(
        request={"id": 25},
        account={"id": 10},
        execute_results=[1, 1, 1, 1, 1, 1, 1],
    )

    monkeypatch.setattr(
        retention,
        "transaction",
        lambda: FakeTransactionContext(tx),
    )

    assert retention.anonymize_account(10) is True

    schedule_update = next(
        params
        for sql, params in tx.executions
        if "UPDATE scheduled_executions" in sql
    )

    execution_update = next(
        params
        for sql, params in tx.executions
        if "UPDATE executions" in sql
    )

    account_update = next(
        params
        for sql, params in tx.executions
        if "UPDATE accounts" in sql
    )

    assert schedule_update[0] == retention.ANONYMIZED_TEXT
    assert execution_update[0] == retention.ANONYMIZED_TEXT
    assert execution_update[1] == retention.ANONYMIZED_TEXT
    assert execution_update[2] == retention.ANONYMIZED_FAILURE

    assert account_update[0] == "Cuenta anonimizada 10"
    assert account_update[1] == "anon-10@example.invalid"
    assert account_update[2] == "!ANONYMIZED-10!"


def test_anonymize_account_raises_if_account_update_fails(monkeypatch):
    tx = FakeTransaction(
        request={"id": 25},
        account={"id": 10},
        execute_results=[1, 1, 1, 1, 1, 0],
    )

    monkeypatch.setattr(
        retention,
        "transaction",
        lambda: FakeTransactionContext(tx),
    )

    with pytest.raises(RuntimeError, match="No se pudo anonimizar"):
        retention.anonymize_account(10)


def test_anonymize_account_raises_if_request_processing_fails(monkeypatch):
    tx = FakeTransaction(
        request={"id": 25},
        account={"id": 10},
        execute_results=[1, 1, 1, 1, 1, 1, 0],
    )

    monkeypatch.setattr(
        retention,
        "transaction",
        lambda: FakeTransactionContext(tx),
    )

    with pytest.raises(RuntimeError, match="No se pudo cerrar la solicitud"):
        retention.anonymize_account(10)


def test_anonymize_account_selects_request_for_update(monkeypatch):
    tx = FakeTransaction(
        request={"id": 25},
        account={"id": 10},
        execute_results=[1, 1, 1, 1, 1, 1, 1],
    )

    monkeypatch.setattr(
        retention,
        "transaction",
        lambda: FakeTransactionContext(tx),
    )

    assert retention.anonymize_account(10) is True

    request_sql = tx.queries[0][0]
    account_sql = tx.queries[1][0]

    assert "FOR UPDATE" in request_sql
    assert "FOR UPDATE" in account_sql
    assert "role <> 'system'" in account_sql
