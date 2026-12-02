# Ficha de entrega

> Diligencie esta ficha antes de generar el ZIP con `scripts/package.py`.
> El grupo auditor la usará para levantar y probar su aplicación.

## Datos del grupo

- **Grupo:** Grupo de Buelvas y Pinto
- **Integrantes:** Alejandro Buelvas García y John Alexander Pinto Ramos
- **Caso:** marketplace
- **Versión entregada:** commit `3803aee`
- **Fecha:** 2026-12-03

## Cómo levantar la aplicación

1. Entre a la carpeta del proyecto con `cd ai-marketplace-demo`.
2. Cree la configuración con `cp .env.example .env`.
3. En `.env`, cambie cada valor `change-me` por un secreto propio. `WORKER_API_KEY` y `DISPATCHER_API_KEY` deben ser distintas y tener al menos 32 caracteres.
4. Levante los servicios con `docker compose up --build`.
5. Abra `https://localhost:8443` para la aplicación y `https://localhost:8025` para los correos. El navegador muestra una advertencia en cada dirección porque los certificados los firma una autoridad propia creada al arrancar. El `README.md` explica cómo copiar su certificado (`ca.pem`).

Para empezar con la base de datos limpia, ejecute `docker compose down -v` y repita el paso 4.

## Cuentas de prueba

Todas usan la contraseña `SEED_PASSWORD` del `.env`, salvo los dos administradores, que usan `JOHN_ADMIN_PASSWORD` y `JANE_ADMIN_PASSWORD`. Incluya al menos dos cuentas por rol.

| Rol | Correo | Datos semilla asociados |
|---|---|---|
| admin | a-johndoe@marketplace.test | Revisa solicitudes, cuentas, agentes, ejecuciones, programaciones y el registro de auditoría. |
| admin | a-janedoe@marketplace.test | Mismos permisos que el anterior. |
| developer | dev1@marketplace.test | 100.00 USD y una API key. Refirió a `pending.complete`. Tiene dos agentes aprobados y uno rechazado. |
| developer | dev2@marketplace.test | 100.00 USD y una API key. Tiene un agente aprobado y uno pendiente. |
| company | company1@marketplace.test | 100.00 USD y una API key. |
| company | company2@marketplace.test | 100.00 USD y una API key. |
| bot | approval.robot@marketplace.test | No inicia sesión. Usa la API key de `WORKER_API_KEY`. |
| dispatcher | dispatch.robot@marketplace.test | No inicia sesión. Usa la API key de `DISPATCHER_API_KEY`. |
| system | platform@marketplace.test | Recibe el 20 % de cada ejecución. No inicia sesión ni se puede suspender. |
| company (pendiente) | pending.complete@marketplace.test | Perfil completo y correo verificado. El robot la aprueba en su primer ciclo y dev1 recibe 5.00 USD. |
| developer (pendiente) | pending.incomplete@marketplace.test | Sin perfil. Espera a un administrador. |
| company (pendiente) | pending.unverified@marketplace.test | Perfil completo y correo sin verificar. Nadie puede aprobarla hasta que se abra el enlace del correo. |

Las API keys de las cuentas activas se imprimen una vez con `docker compose logs seed`.

La semilla también crea estos datos.

* Cinco agentes, tres aprobados (Text Summarizer, Code Reviewer y Support Assistant), uno pendiente (Market Researcher) y uno rechazado (Data Cleaner).
* Tres ejecuciones terminadas, una pagada de `company1`, una fallida y reembolsada de `company2` y una gratuita de `dev1` con su propio agente.
* Tres programaciones. Una recurrente de `company1` cada hora, que se lanza por primera vez unos 15 segundos después del arranque, una condicional de `company2` que se lanza cuando su saldo supera 50.00 USD y una pausada de `dev2`.

## Estado de los módulos

| Módulo | Estado (completo / parcial / no implementado) | Observaciones |
|---|---|---|
| Registro y verificación (20 %) | completo | Registro con perfil y código de referido, verificación del correo con un enlace, aprobación por un administrador o por el robot C++, API key enviada por correo, bono de 5 USD al referidor y suspensión de cuentas. Ninguna cuenta se aprueba sin correo verificado. |
| Transferencias de crédito (10 %) | completo | Transferencias atómicas entre developers y companies, con bloqueo de filas y libro de movimientos. |
| Catálogo de agentes (10 %) | completo | Los developers publican agentes y un administrador los aprueba o rechaza con un motivo. Solo los aprobados aparecen en el catálogo. El endpoint de prueba se guarda pero el backend no lo llama. |
| Ejecución de agentes (30 %) | completo | Con API key o sesión y la cabecera `Idempotency-Key`. Se cobra primero, se llama al modelo fuera de la transacción y se paga 80 % al developer y 20 % a la plataforma, o se reembolsa si el modelo falla. |
| Ejecuciones programadas (30 %) | completo | Recurrentes o condicionales según el saldo. El robot `dispatcher` revisa cada segundo y el backend lanza cada ocurrencia una sola vez. Se pausan solas tras tres fallos seguidos. |
| Cambio y recuperación de contraseña (adicional) | completo | Cambio con la contraseña actual y recuperación con un enlace de un solo uso que vence a los 10 minutos. |
| Límite de intentos y sesiones en el servidor (adicional) | completo | El décimo fallo bloquea el correo 30 minutos y cada bloqueo nuevo dura el doble hasta 24 horas. La sesión vence a los 15 minutos sin uso o a las 8 horas. |
| Registro de auditoría (adicional) | completo | Quién hizo qué, cuándo y sobre quién. El administrador lo consulta en la pestaña Audit log. |

## Limitaciones conocidas

Todos los módulos del enunciado están implementados. Las limitaciones que conocemos son las siguientes.

* **Contraseña como único factor.** No hay autenticación de múltiples factores (MFA). Para compensarlo, las contraseñas exigen entre 15 y 64 caracteres con mayúscula, minúscula, número y símbolo, un estimador rechaza las fáciles de adivinar y los administradores necesitan un puntaje mayor. OWASP y NIST desaconsejan las reglas de composición, y se mantuvieron a pesar de eso. Las contraseñas se guardan con Argon2id y sin pepper.
* **Bloqueo de cuentas.** Quien conozca el correo de una cuenta puede bloquearla a propósito con diez intentos fallidos. El bloqueo dura al menos 30 minutos, y el dueño recibe un aviso y puede recuperar su contraseña. El contador es por correo y no hay bloqueo por dirección IP.
* **API key por correo.** La key se envía por correo al aprobar la cuenta. El mensaje pide reemplazarla, pero el correo no se puede proteger.
* **Correos sin cola.** Se envían desde un hilo del backend, así que uno puede perderse si el proceso se detiene antes de enviarlo.
* **Auditoría.** El registro no guarda la dirección IP ni el navegador de quien actúa.
* **Sin borrado de datos.** Las cuentas, los agentes, las ejecuciones y los eventos de auditoría no se eliminan, solo cambian de estado o reciben filas nuevas. Únicamente se purgan los contadores antiguos de intentos fallidos, y no hay una política de retención.
* **Sin límite en el estado de la API externa.** El botón que consulta el estado del servicio de IA no tiene límite de clics.
* **Sin `Strict-Transport-Security`.** La cabecera no se envía, porque el certificado es de una autoridad local y la cabecera afectaría a otros proyectos en `localhost`.
* **Entornos probados.** El proyecto solo se probó en Linux, con Chromium y Firefox. No se probó en Windows, macOS, Docker Desktop ni Safari.

Las decisiones técnicas y sus fuentes están en `docs/DECISIONS.md`.
