# 15. Recuperación de contraseña por código al correo

* **Estado:** Aceptado
* **Fecha de decisión:** 2026-12-11
* **Autores:** Equipo GlucoTracker

## Contexto y Problema
Un usuario que olvida su contraseña no tiene forma de recuperarla: solo existe `PUT /usuario/{id_usuario}/password`, que cambia la contraseña de un id sin probar que quien lo pide es su dueño (protegido para médico y paciente desde ADR-0014, abierto para el administrador por RB-07). Se necesita un flujo público, para los tres roles (paciente, médico y administrador), que pruebe la posesión del correo registrado sin revelar qué correos existen (REQ-009).

Restricciones: sin cambios en el esquema de Supabase, sin secretos nuevos (se reutiliza el correo emisor de `EMAIL_USER`/`EMAIL_PASS`), sin tocar el JWT ni `AUTH_REQUIRED` (ADR-0014) y sin tocar el ML ni el NLP.

**Verificación de solo lectura en el Supabase real (2026-12-11, Fase 0):**
* El correo y el hash de **los tres roles** están en la tabla `usuario` (`correo`, `contrasena`, `rol`, `estado`); `paciente`, `medico` y `administrador` solo enlazan por `id_usuario`. Los 90 correos son únicos, también sin distinguir mayúsculas.
* El backend hashea con bcrypt de 10 rondas (`core/security.py`, `bcrypt==5.0.0`, que rechaza más de 72 bytes) y verifica con `bcrypt.checkpw`.
* `usuario.rol` tiene además `soporte`, `medico_supervisor` y `pendiente`, y hay cuentas con `estado = false`.
* **Dos contraseñas están guardadas sin hash** (no son bcrypt): esos usuarios hoy no pueden iniciar sesión (RB-11). La recuperación les permite fijar una contraseña hasheada.
* La auditoría (`auditoria_endpoints`) admite `id_usuario`, `id_rol` e `ip_origen` en NULL (ya hay filas así).
* Las últimas 300 filas de auditoría tienen solo 3 IP distintas, todas privadas: el backend ve la IP del puente de Docker o de un NAT, porque arranca sin `--proxy-headers`.
* `usuario` tiene columnas del backend Node que el código actual no usa (`intentos_fallidos`, `bloqueado_hasta`, `fecha_cambio_contrasena`, `email_verificado`); este flujo no las toca.

## Alternativas Consideradas
1. **Enlace mágico por correo (URL con token):** cómodo, pero el token viajaría en una URL (historial, registros de proxies, vistas previas de correo que abren enlaces) y la app nativa necesitaría enlaces profundos. Descartada.
2. **Código de 6 dígitos que se reenvía en el paso 3 junto con la contraseña nueva:** dos pantallas y sin estado extra, pero el código se verifica tarde: un error en la contraseña obliga a decidir si el código se gasta, y el código (de poca entropía) viaja dos veces y queda vivo más tiempo en la app.
3. **Código de 6 dígitos que se consume en el paso 2 y se canjea por un token de restablecimiento de un solo uso (elegida):** el código de poca entropía se gasta enseguida; el paso 3 usa un token aleatorio de 256 bits, corto en el tiempo, atado a un único usuario, que tolera errores de la política sin gastarse (como máximo 3 envíos).
4. **Supabase Auth (recuperación integrada):** obligaría a migrar las cuentas y las contraseñas bcrypt de `usuario` (la misma razón que descartó Supabase Auth en ADR-0014).

## Decisión Tomada
Tres endpoints **públicos** (sin JWT), en `backend/app/api/password.py`, con la lógica en `backend/app/services/reset_service.py`:

1. `POST /api/password/solicitar-codigo {correo}` → **siempre** 200 `{"mensaje": "Si el correo está registrado, te enviamos un código."}`. La búsqueda y el envío ocurren en una tarea en segundo plano; para un correo que no corresponde a una cuenta válida se hace el mismo trabajo de generar el código, sin guardarlo ni enviarlo.
2. `POST /api/password/verificar-codigo {correo, codigo}` → 200 `{token_restablecimiento, expira_en}` y el código queda **consumido**; 400 `{"error": "Código incorrecto o vencido."}`, idéntico para código incorrecto, vencido, agotado, reemplazado o correo inexistente.
3. `POST /api/password/restablecer {token_restablecimiento, contrasena_nueva}` → 200 `{"mensaje": "Contraseña actualizada."}`; 400 con la regla incumplida si es la política, o «Código incorrecto o vencido.» si el token no sirve.

**Cuentas que entran:** `rol` `paciente`, `medico` o `administrador` y `estado = true` (como el login). Las demás se tratan como correo inexistente. **El correo se compara igual que en el login:** exacto tras quitar los espacios del borde; los límites por correo se cuentan en minúsculas, para que no se esquiven cambiando mayúsculas.

**Código:** 6 dígitos con `secrets.randbelow(10**6)` y ceros a la izquierda; se guarda como HMAC-SHA256 con una clave aleatoria por arranque (`secrets.token_bytes(32)`, nunca en disco ni en logs) y se compara con `hmac.compare_digest`. Vale 5 minutos, uno activo por usuario (pedir otro anula el anterior), máximo 5 intentos fallidos por código (al quinto se anula) y se consume al verificarse.

**Token de restablecimiento:** `secrets.token_urlsafe(32)`, de un solo uso, 5 minutos desde que se emite, atado a un usuario; se guarda solo su hash SHA-256 en memoria y viaja únicamente en el cuerpo de las peticiones. Si la contraseña no cumple la política, el token no se consume (máximo 3 envíos por token). Pedir un código nuevo, usar el token o cambiar la contraseña anulan los códigos y tokens pendientes de ese usuario.

**Contraseña nueva:** al menos 12 caracteres, como máximo 72 bytes en UTF-8 (bcrypt), con al menos una letra y un número, y distinta de la actual (se compara con el hash guardado; un valor guardado que no es un hash bcrypt válido cuenta como «no coincide», sin error ni mensaje distinto). Se guarda con el mismo `hash_password` del backend. El usuario sale del token, nunca de un id enviado por el cliente. `PUT /usuario/{id}/password` no se reutiliza ni se modifica.

**Almacén:** en memoria del proceso del backend (un solo proceso uvicorn: el `Dockerfile` no usa `--workers`). Se pierde al reiniciar, lo que anula todos los códigos y tokens.

**Límites** (en memoria, ventana deslizante; 429 con `Retry-After`):
* Paso 1 por correo: 3 cada 15 minutos (429), con 60 s de espera mínima entre solicitudes; dentro de la espera responde la frase genérica (200) sin enviar. Se cuenta por el correo escrito (en minúsculas), exista o no la cuenta, así que el 429 no revela si existe.
* Paso 1 global: tope de correos **enviados** por hora (`PASSWORD_RESET_MAX_CORREOS_HORA`, 30 por defecto), para proteger la cuota del correo emisor; alcanzado el tope, 429 para todos, sin enviar. Al ser común a todos los correos, no revela cuál existe.
* Paso 1 por IP: 5 cada 15 minutos. Pasos 2 y 3 por IP: 10 cada 15 minutos.
* **IP real:** el backend arranca con `--proxy-headers --forwarded-allow-ips "${FORWARDED_ALLOW_IPS:-127.0.0.1}"` (como el NLP); el código no lee `X-Forwarded-For` por su cuenta. `FORWARDED_ALLOW_IPS` queda en su valor por defecto o en una IP de confianza explícita, **nunca `*`** (se podría falsificar `X-Forwarded-For`): si contiene `*`, el backend no arranca. Sin un proxy de confianza, la IP es la del puente de Docker y el límite por IP se comparte entre todos: por eso los límites por IP son **configurables y se pueden apagar** (`PASSWORD_RESET_LIMITE_IP`), y los fuertes son por correo, por código y el global.

**Interruptor:** `PASSWORD_RESET_ENABLED` (por defecto `true`); con `false`, los tres endpoints responden 404.

**Correo:** `EmailService` con una plantilla nueva (`get_reset_template`: el código, «válido por 5 minutos; si no lo pediste, ignora este correo») y un aviso tras el cambio («Tu contraseña fue cambiada», sin contraseña ni código). Si el envío falla, solo se registra la clase de la excepción y la respuesta sigue siendo la genérica. Cambio mínimo en `EmailService.send_email`: su `print` deja de mostrar el texto de la excepción (puede llevar la dirección) y muestra solo la clase.

**Registros y auditoría** (la fila se verificó contra el Supabase real en TASK-074; la línea de log es de nivel INFO y hoy no se muestra porque el backend no configura ese nivel)**:** una fila anónima en `auditoria_endpoints` por evento (`rol = "recuperacion"`, `endpoint`, `operacion`, `exito`, `codigo_http`; `id_usuario`, `id_rol` e `ip_origen` en NULL) y una línea de log con el tipo de evento y el resultado: `codigo_solicitado`, `verificacion_correcta`, `verificacion_fallida`, `contrasena_restablecida`, `limite_superado`. Nunca correo, código, token ni contraseña en logs, métricas ni auditoría (a diferencia de la auditoría actual del login, que guarda el correo).

**App:** enlace «¿Olvidaste tu contraseña?» en el login y tres pantallas; el código y el token viven solo en el estado de la pantalla y se borran al salir; al terminar vuelve al login con «Contraseña actualizada. Inicia sesión.» y no inicia sesión sola.

## Consecuencias
* **Positivas:** recuperación para los tres roles sin cambios de esquema ni secretos nuevos; el código de poca entropía se gasta en el paso 2; respuestas que no revelan qué correos existen; los dos usuarios con contraseña sin hash pueden fijar una hasheada.
* **Negativas / riesgos asumidos:**
  * **Las sesiones abiertas no se revocan** al cambiar la contraseña (RB-08): un token JWT emitido antes sigue valiendo hasta que vence (como mucho 5 horas, ADR-0014).
  * **Códigos y tokens en memoria** (RB-09): se pierden al reiniciar el backend y no funcionarían con varios procesos o instancias.
  * **Agotar las solicitudes de un correo ajeno** (RB-10): cualquiera puede pedir 3 códigos para el correo de otra persona y retrasar a su dueño hasta 15 minutos. Se acepta: no da acceso a la cuenta.
  * El tope global de correos por hora puede retrasar a usuarios legítimos durante un ataque.
  * Sin un proxy de confianza, el límite por IP actúa como global para los clientes externos (verificado en local con Docker Desktop en TASK-074; por eso es configurable).
  * El buzón de correo es el factor de recuperación: quien controla el correo de un usuario puede cambiar su contraseña.
