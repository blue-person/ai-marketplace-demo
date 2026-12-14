from datetime import datetime, timezone
from app.audit_retention import (
    RETENTION_MONTHS,
    BATCH_SIZE,
    purge_expired_events
)

result = purge_expired_events(dry_run=True)

rows = [
    ("Periodo de retención", f"{RETENTION_MONTHS} meses"),
    ("Fecha de referencia", "created_at"),
    ("Zona horaria", "UTC"),
    ("Criterio de vencimiento", f"Más de {RETENTION_MONTHS} meses"),
    ("Evento excluido", "privacy_accepted"),
    ("Tamaño de lote", f"{BATCH_SIZE} registros"),
    ("Modo de ejecución", "Simulación"),
    ("Eventos vencidos", str(result["expired"])),
    ("Registros eliminados", str(result["deleted"])),
    ("Eliminación efectiva", "No ejecutada"),
    ("Resultado", "CORRECTO" if result["dry_run"] and result["deleted"] == 0 else "REVISAR"),
]

w1 = max(len("PARÁMETRO"), max(len(x[0]) for x in rows))
w2 = max(len("RESULTADO"), max(len(x[1]) for x in rows))
line = "+" + "-" * (w1 + 2) + "+" + "-" * (w2 + 2) + "+"

print("\nPOLÍTICA DE RETENCIÓN DE EVENTOS DE AUDITORÍA")
print("AI Agent Marketplace")
print("Verificación UTC:", datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"))
print(line)
print(f"| {'PARÁMETRO':<{w1}} | {'RESULTADO':<{w2}} |")
print(line)

for key, value in rows:
    print(f"| {key:<{w1}} | {value:<{w2}} |")

print(line)
print("Fuente: app.audit_retention.py y consulta de simulación.")
