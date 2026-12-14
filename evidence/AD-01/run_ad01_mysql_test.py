import hashlib
import json
import os
import uuid
from datetime import datetime
from decimal import Decimal

import mysql.connector
from flask import Flask
from app.personal_data_retention import anonymize_account, preview_expired_requests

DB = {
    "host": "ad01-test-db",
    "port": 3306,
    "user": "ad01_app",
    "password": os.environ["AD01_APP_PASSWORD"],
    "database": "ad01_test",
    "connection_timeout": 10,
}

def digest(value):
    raw = json.dumps(value, default=str, sort_keys=True).encode()
    return hashlib.sha256(raw).hexdigest()

def rows(cur, sql, params=()):
    cur.execute(sql, params)
    return cur.fetchall()

def insert(cur, sql, params):
    cur.execute(sql, params)
    return cur.lastrowid

app = Flask(__name__)
app.config["DB"] = DB

conn = mysql.connector.connect(**DB, autocommit=True)
cur = conn.cursor(dictionary=True)

try:
    suffix = uuid.uuid4().hex[:12]
    now = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")

    # Cuenta ficticia que será anonimizada.
    account_id = insert(cur, """
        INSERT INTO accounts
            (name, email, password_hash, role, status, balance,
             organization, country, referral_code, email_verified_at)
        VALUES
            (%s, %s, %s, 'developer', 'active', 25.0000,
             %s, 'CO', %s, UTC_TIMESTAMP())
    """, (
        "AD01 Usuario Ficticio",
        f"ad01-{suffix}@example.invalid",
        "hash-ficticio-no-utilizable",
        "Organizacion de prueba",
        f"AD01{suffix[:8]}",
    ))

    # Agente ficticio asociado a la cuenta.
    agent_id = insert(cur, """
        INSERT INTO agents
            (developer_id, name, description, price_usd,
             category, test_endpoint, model, status)
        VALUES (%s, %s, %s, 1.00, 'test', %s, 'test-model', 'approved')
    """, (
        account_id,
        f"Agente AD01 {suffix}",
        "Descripcion ficticia para prueba AD-01",
        "https://example.invalid/test",
    ))

    # Sesión activa.
    session_hash = hashlib.sha256(f"session-{suffix}".encode()).hexdigest()
    cur.execute("""
        INSERT INTO sessions (id_hash, account_id)
        VALUES (%s, %s)
    """, (session_hash, account_id))

    # Token de correo aún no utilizado.
    token_hash = hashlib.sha256(f"token-{suffix}".encode()).hexdigest()
    cur.execute("""
        INSERT INTO email_tokens
            (token_hash, account_id, purpose, expires_at)
        VALUES (%s, %s, 'verify_email', DATE_ADD(UTC_TIMESTAMP(3), INTERVAL 1 DAY))
    """, (token_hash, account_id))

    # API key ficticia.
    key_hash = hashlib.sha256(f"api-key-{suffix}".encode()).hexdigest()
    cur.execute("""
        INSERT INTO api_keys (account_id, key_hash, key_prefix)
        VALUES (%s, %s, 'AD01TEST')
    """, (account_id, key_hash))

    # Programación recurrente activa.
    schedule_id = insert(cur, """
        INSERT INTO scheduled_executions
            (account_id, agent_id, kind, prompt,
             interval_seconds, next_run_at, status)
        VALUES (%s, %s, 'recurring', %s, 3600,
                DATE_ADD(UTC_TIMESTAMP(), INTERVAL 1 DAY), 'active')
    """, (
        account_id,
        agent_id,
        "Prompt ficticio de programación AD-01",
    ))

    # Ejecución completada ficticia.
    completed_key = str(uuid.uuid4())
    completed_hash = hashlib.sha256(completed_key.encode()).hexdigest()
    completed_execution_id = insert(cur, """
        INSERT INTO executions
            (account_id, agent_id, developer_id, idempotency_key,
             request_hash, prompt, response, cost_usd,
             developer_share, platform_fee, status,
             failure_reason, finished_at)
        VALUES (%s, %s, %s, %s, %s, %s, %s, 0,
                NULL, NULL, 'completed', NULL, UTC_TIMESTAMP())
    """, (
        account_id, agent_id, account_id, completed_key,
        completed_hash,
        "Prompt completado ficticio AD-01",
        "Respuesta completada ficticia AD-01",
    ))

    # Ejecución fallida ficticia.
    failed_key = str(uuid.uuid4())
    failed_hash = hashlib.sha256(failed_key.encode()).hexdigest()
    failed_execution_id = insert(cur, """
        INSERT INTO executions
            (account_id, agent_id, developer_id, idempotency_key,
             request_hash, prompt, response, cost_usd,
             developer_share, platform_fee, status,
             failure_reason, finished_at)
        VALUES (%s, %s, %s, %s, %s, %s, NULL, 0,
                NULL, NULL, 'failed', %s, UTC_TIMESTAMP())
    """, (
        account_id, agent_id, account_id, failed_key,
        failed_hash,
        "Prompt fallido ficticio AD-01",
        "test_failure",
    ))
    # Solicitud vencida, creada únicamente en la BD aislada.
    request_id = insert(cur, """
        INSERT INTO privacy_deletion_requests
            (account_id, verified_at, due_at)
        VALUES (
            %s,
            DATE_SUB(UTC_TIMESTAMP(6), INTERVAL 13 MONTH),
            DATE_SUB(UTC_TIMESTAMP(6), INTERVAL 1 MONTH)
        )
    """, (account_id,))

    # Datos previos para verificar invariantes.
    before = {
        "account_id": account_id,
        "schedule_id": schedule_id,
        "request_id": request_id,
        "session": rows(cur, "SELECT * FROM sessions WHERE account_id=%s", (account_id,)),
        "email_tokens": rows(cur, "SELECT * FROM email_tokens WHERE account_id=%s", (account_id,)),
        "api_keys": rows(cur, "SELECT * FROM api_keys WHERE account_id=%s", (account_id,)),
        "schedule": rows(cur, "SELECT * FROM scheduled_executions WHERE id=%s", (schedule_id,)),
        "executions": rows(cur, """
            SELECT * FROM executions
            WHERE account_id=%s ORDER BY id
        """, (account_id,)),
        "agent": rows(cur, "SELECT * FROM agents WHERE id=%s", (agent_id,)),
        "ledger": rows(cur, "SELECT * FROM ledger_entries ORDER BY id"),
        "transfers": rows(cur, "SELECT * FROM transfers ORDER BY id"),
        "audit": rows(cur, "SELECT * FROM audit_events ORDER BY id"),
    }

    with app.app_context():
        preview_before = preview_expired_requests()
        result = anonymize_account(account_id)
        preview_after = preview_expired_requests()

    # Consultar el estado posterior.
    after = {
        "account": rows(cur, """
            SELECT id, name, email, password_hash, role, status,
                   balance, organization, country, referral_code,
                   referred_by, email_verified_at, deactivated_at
            FROM accounts WHERE id=%s
        """, (account_id,)),
        "session": rows(cur, "SELECT * FROM sessions WHERE account_id=%s", (account_id,)),
        "email_tokens": rows(cur, "SELECT * FROM email_tokens WHERE account_id=%s", (account_id,)),
        "api_keys": rows(cur, "SELECT * FROM api_keys WHERE account_id=%s", (account_id,)),
        "executions": rows(cur, """
            SELECT * FROM executions
            WHERE account_id=%s ORDER BY id
        """, (account_id,)),        "schedule": rows(cur, "SELECT * FROM scheduled_executions WHERE id=%s", (schedule_id,)),
        "executions": rows(cur, """
            SELECT * FROM executions
            WHERE account_id=%s ORDER BY id
        """, (account_id,)),
        "agent": rows(cur, "SELECT * FROM agents WHERE id=%s", (agent_id,)),
        "ledger": rows(cur, "SELECT * FROM ledger_entries ORDER BY id"),
        "transfers": rows(cur, "SELECT * FROM transfers ORDER BY id"),
        "audit": rows(cur, "SELECT * FROM audit_events ORDER BY id"),
        "request": rows(cur, "SELECT * FROM privacy_deletion_requests WHERE id=%s", (request_id,)),
    }

    checks = {
        "funcion_retorna_true": result is True,
        "id_cuenta_preservado": bool(after["account"]) and after["account"][0]["id"] == account_id,
        "cuenta_anonimizada": bool(after["account"]) and
            after["account"][0]["email"] == f"anon-{account_id}@example.invalid",
        "cuenta_suspendida": bool(after["account"]) and after["account"][0]["status"] == "suspended",
        "sesion_revocada": bool(after["session"]) and after["session"][0]["revoked_at"] is not None,
        "token_invalidado": bool(after["email_tokens"]) and after["email_tokens"][0]["used_at"] is not None,
        "api_key_revocada": bool(after["api_keys"]) and after["api_keys"][0]["key_prefix"] == "REVOKED",
        "programacion_cancelada": bool(after["schedule"]) and after["schedule"][0]["status"] == "cancelled",
        "prompt_programado_anonimizado": bool(after["schedule"]) and
            after["schedule"][0]["prompt"] == "[Contenido anonimizado]",
        "solicitud_marcada_procesada": bool(after["request"]) and
            after["request"][0]["processed_at"] is not None,
        "ledger_sin_cambios": digest(before["ledger"]) == digest(after["ledger"]),
        "transfers_sin_cambios": digest(before["transfers"]) == digest(after["transfers"]),
        "audit_events_sin_cambios": digest(before["audit"]) == digest(after["audit"]),
        "execution_completed_prompt_anonimizado": any(
            r["id"] == completed_execution_id and
            r["prompt"] == "[Contenido anonimizado]"
            for r in after["executions"]
        ),
        "execution_completed_response_anonimizada": any(
            r["id"] == completed_execution_id and
            r["response"] == "[Contenido anonimizado]"
            for r in after["executions"]
        ),
        "execution_failed_prompt_anonimizado": any(
            r["id"] == failed_execution_id and
            r["prompt"] == "[Contenido anonimizado]"
            for r in after["executions"]
        ),
        "execution_failed_reason_anonimizado": any(
            r["id"] == failed_execution_id and
            r["failure_reason"] == "anonymized"
            for r in after["executions"]
        ),
        "execution_ids_costos_y_relaciones_preservados": digest([
            {k: r[k] for k in (
                "id", "account_id", "agent_id", "developer_id",
                "idempotency_key", "request_hash", "cost_usd",
                "developer_share", "platform_fee", "status"
            )}
            for r in before["executions"]
        ]) == digest([
            {k: r[k] for k in (
                "id", "account_id", "agent_id", "developer_id",
                "idempotency_key", "request_hash", "cost_usd",
                "developer_share", "platform_fee", "status"
            )}
            for r in after["executions"]
        ]),        "agente_conservado_sin_modificaciones": digest(before["agent"]) == digest(after["agent"]),
    }

    report = {
        "fecha_utc": datetime.utcnow().isoformat() + "Z",
        "entorno": "ad01_test - contenedor aislado",
        "cuenta_ficticia_id": account_id,
        "agente_ficticio_id": agent_id,
        "solicitud_id": request_id,
        "preview_vencidas_antes": preview_before,
        "resultado_anonimizar_account": result,
        "preview_vencidas_despues": preview_after,
        "verificaciones": checks,
        "todas_las_verificaciones_correctas": all(checks.values()),
        "observacion": (
            "agents permanece sin modificaciones; la función actual no anonimiza "
            "campos de esa tabla. audit_events permanece sin modificaciones."
        ),
        "estado_final": after,
    }

    output = os.environ["AD01_EVIDENCE_FILE"]
    with open(output, "w", encoding="utf-8") as file:
        json.dump(report, file, ensure_ascii=False, indent=2, default=str)

    print(json.dumps(report, ensure_ascii=False, indent=2, default=str))

    if not all(checks.values()):
        raise RuntimeError("Una o más verificaciones fallaron. Revisar evidencia JSON.")

finally:
    cur.close()
    conn.close()

