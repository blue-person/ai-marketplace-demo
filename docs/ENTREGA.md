# Ficha de entrega

> Diligencie esta ficha antes de generar el ZIP con `scripts/package.py`.
> El grupo auditor la usará para levantar y probar su aplicación.

## Datos del grupo

- **Grupo:** <!-- p. ej. grupo03 -->
- **Integrantes:** Alejandro Buelvas García y John Alexander Pinto Ramos
- **Caso:** marketplace
- **Versión entregada:** <!-- commit o etiqueta, si usan git -->
- **Fecha:** 2026-12-03

## Cómo levantar la aplicación

Se siguen estos pasos en orden, desde una terminal.

1. Entre a la carpeta del proyecto con `cd ai-marketplace-demo`.
2. Cree el archivo de configuración con `cp .env.example .env`.
3. Abra `.env` y cambie cada valor `change-me` por un secreto propio. Las claves `WORKER_API_KEY` y `DISPATCHER_API_KEY` deben ser distintas y tener al menos 32 caracteres.
4. Construya y levante todos los servicios con `docker compose up --build`.
5. Cuando termine la construcción, abra `https://localhost:8443` para usar la aplicación y `https://localhost:8025` para ver los correos que envía. Los certificados los firma una autoridad certificadora propia que se crea al arrancar, así que el navegador muestra una advertencia en cada dirección que se debe aceptar. El `README.md` explica cómo copiar el certificado de la autoridad (`ca.pem`) para confiar en ella.

Para volver a empezar con la base de datos limpia, se ejecuta `docker compose down -v` y luego el paso 4.

## Cuentas de prueba

Todas usan la contraseña `SEED_PASSWORD` del `.env`, salvo los dos administradores. El primero usa `JOHN_ADMIN_PASSWORD` y el segundo `JANE_ADMIN_PASSWORD`. Incluya al menos dos cuentas por rol.

| Rol | Correo | Datos semilla asociados |
|---|---|---|
| admin | a-johndoe@marketplace.test | Sin saldo. Ve las solicitudes, las cuentas y el registro de auditoría en el panel. |
| admin | a-janedoe@marketplace.test | Segundo administrador, con los mismos permisos. |
| developer | dev1@marketplace.test | 100.00 USD de saldo inicial y una API key. Es quien refirió a la cuenta pendiente completa. |
| developer | dev2@marketplace.test | 100.00 USD de saldo inicial y una API key. |
| company | company1@marketplace.test | 100.00 USD de saldo inicial y una API key. |
| company | company2@marketplace.test | 100.00 USD de saldo inicial y una API key. |
| bot | approval.robot@marketplace.test | No inicia sesión. Usa la API key de `WORKER_API_KEY`. |
| dispatcher | dispatch.robot@marketplace.test | No inicia sesión ni tiene saldo. Usa la API key de `DISPATCHER_API_KEY` para lanzar las ejecuciones programadas. |
| company (pendiente) | pending.complete@marketplace.test | Perfil completo. El robot la aprueba en su primer ciclo y dev1 recibe 5.00 USD. |
| developer (pendiente) | pending.incomplete@marketplace.test | Sin perfil. Espera la decisión de un administrador. |
| company (pendiente) | pending.unverified@marketplace.test | Perfil completo, pero el correo no está verificado. El robot la ignora y el backend rechaza aprobarla hasta que se abra el enlace del correo. |

La cuenta `platform@marketplace.test` (rol `system`) recibe el 20 % de cada ejecución. No inicia sesión y no se puede suspender. La semilla crea tres ejecuciones terminadas, una pagada de `company1` a un agente de `dev1`, una fallida y reembolsada de `company2` y una gratuita de `dev1` con su propio agente. Los saldos y los montos del libro usan cuatro decimales.

Las API keys de las cuentas activas se imprimen una sola vez en el log del servicio `seed`, con `docker compose logs seed`.

La semilla también crea tres ejecuciones programadas. Una recurrente de `company1` con Text Summarizer cada hora, cuyo primer lanzamiento ocurre unos 15 segundos después del arranque, una condicional de `company2` con Support Assistant cuando su saldo supera 50.00 USD, que se cumple desde el inicio, y una pausada por su dueño de `dev2` con Code Reviewer. El robot despachador lanza las dos activas por sí solo y se ven en la página Schedules y en la pestaña Schedules del panel.

La semilla también crea cinco agentes de ejemplo para recorrer el catálogo. `dev1` tiene dos aprobados (Text Summarizer y Code Reviewer) y uno rechazado (Data Cleaner), y `dev2` tiene uno aprobado (Support Assistant) y uno pendiente (Market Researcher) que un administrador puede revisar en la pestaña Agents del panel.

## Estado de los módulos

| Módulo | Estado (completo / parcial / no implementado) | Observaciones |
|---|---|---|
| Registro y verificación (20 %) | completo | Registro con perfil y código de referido, que responde igual para un correo nuevo y uno ya registrado, verificación del correo con un enlace de un solo uso, aprobación o rechazo por un administrador y aprobación de los perfiles completos con el correo verificado por el robot C++ (ninguna cuenta se aprueba sin correo verificado), API key enviada por correo con solo su hash guardado, bono de 5 USD al referidor y suspensión o reactivación de cuentas. |
| Transferencias de crédito (10 %) | completo | Transferencias atómicas entre developers y companies, con bloqueo de filas en orden fijo y libro de movimientos. |
| Catálogo de agentes (10 %) | completo | Los developers publican agentes con nombre, descripción, precio por ejecución, categoría, endpoint de prueba y modelo. Cada agente queda pendiente hasta que un administrador lo aprueba o lo rechaza con un motivo de una lista, y solo los aprobados aparecen en el catálogo, al que acceden las cuentas con sesión. El endpoint de prueba se guarda y se valida, pero el backend no lo invoca, y solo lo ven el dueño y los administradores. |
| Ejecución de agentes (30 %) | completo | Developers y companies ejecutan agentes aprobados desde la página Executions o con su API key. La cabecera `Idempotency-Key` es obligatoria y evita cobrar dos veces. El precio se cobra primero, el modelo se llama fuera de la transacción y el pago (80 % al developer y 20 % a la cuenta de la plataforma) ocurre solo si el modelo responde. Si falla, el precio vuelve al usuario con un movimiento nuevo del libro. Un developer ejecuta sus propios agentes sin costo. El historial guarda el prompt (hasta 2000 caracteres) y la respuesta (hasta 4000). El usuario ve todo lo suyo, el developer ve agente, costo y ganancia sin el texto y el administrador ve solo montos. |
| Ejecuciones programadas (30 %) | completo | Developers y companies programan un agente de forma recurrente (cada cierto número de minutos, horas o días, con mínimo de 5 minutos) o condicional (cuando el saldo supera un umbral, con un enfriamiento mínimo de 10 minutos entre lanzamientos). Cada cuenta puede tener hasta 5 programaciones sin cancelar. Un robot en C++ (servicio `dispatcher`) revisa cada segundo y pide al backend lanzar las que vencieron. El backend decide qué venció con el reloj de MySQL, reclama cada programación con bloqueo de filas para lanzarla una sola vez y usa la misma función que la ejecución normal, con una clave de idempotencia derivada de la programación y del momento. Si se perdieron ocurrencias mientras el sistema estuvo apagado, se lanza una y se salta el resto. Tras tres fallos seguidos la programación se pausa sola. El dueño la pausa, la reanuda y la cancela, y el administrador la pausa o la cancela sin ver el prompt. |
| Cambio y recuperación de contraseña (adicional) | completo | Con sesión, la página Password pide la contraseña actual y la nueva, cuenta los fallos en el mismo bloqueo del login, cierra las demás sesiones y avisa por correo. Sin sesión, la página `/forgot-password` envía un enlace de un solo uso que vence a los 10 minutos, funciona con la cuenta bloqueada, cierra todas las sesiones y borra el bloqueo. El dueño recibe además un correo cuando su cuenta se bloquea, como máximo uno por hora. |
| Límite de intentos de login y sesiones en el servidor (adicional) | completo | Cada intento se cuenta antes de comprobar la contraseña. El décimo fallo bloquea el correo 30 minutos, y cada bloqueo nuevo dura el doble hasta 24 horas. El bloqueo responde 429 con `Retry-After`, incluye correos sin cuenta y el administrador lo quita con el botón Unlock de la tabla de cuentas. La sesión se guarda en el servidor, vence a los 15 minutos sin actividad o a las 8 horas del inicio, y el logout la cierra en el servidor. |
| Registro de auditoría (adicional) | completo | Registra quién hizo qué, cuándo y sobre quién, con los valores anteriores y nuevos. El administrador lo consulta en la pestaña Audit log. |

## Limitaciones conocidas

Todos los módulos del enunciado están implementados. Las decisiones técnicas y sus fuentes están en `docs/DECISIONS.md`.
