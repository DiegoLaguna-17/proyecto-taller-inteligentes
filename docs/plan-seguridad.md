# Plan de seguridad — Etapa A: token JWT para médicos y pacientes

> Plan de trabajo para Claude Opus (Claude Code). Resuelve RB-01 y RB-03, y avanza TASK-014 y TASK-025.
> Orden pedido por el equipo: **primero el token**. CORS, OTP y el resto de endurecimiento quedan en la Etapa B (§ 9), después.
> Alcance: **solo backend de negocio (`backend/app/`) y app móvil (`mobile/`)**, más la integración del chatbot al final. **No se toca el modelo de ML.**

## 0. Prompt de arranque (pegar tal cual en Claude Code)

```
Lee CONTEXT.md, requirements.md, design.md y tasks.md, y luego docs/plan-seguridad.md completo. Vas a ejecutar la Etapa A
(token JWT solo para médicos y pacientes), fase por fase. Reglas:
- Spec primero: antes de escribir código de una fase, actualiza design.md, tasks.md, docs/risks.md y escribe el ADR-0014.
  Si algo contradice el diseño o el plan, detente y pregúntame (CLAUDE.md, protocolo de divergencia).
- NO hagas commit, push ni PR. NO uses git stash, git reset, git checkout, git clean ni git restore. Yo hago los commits.
- Nunca imprimas ni registres .env, claves, tokens, secretos, IP, correos, contraseñas, OTP ni datos clínicos o personales.
- No toques backend/ml_service/ ni nada del modelo. No cambies el esquema de Supabase: solo lecturas (GET) para verificarlo.
- No menciones la palabra "demo" en mensajes de la app ni de los servicios.
- Termina cada fase con sus pruebas en verde (docker compose --profile pruebas run --rm backend_test, y npm run typecheck y
  npm test en mobile/) y dime qué criterio de verificación cumpliste. Para y espérame al final de cada fase.
```

## 1. Decisión del equipo (alcance)

- **El JWT es solo para los roles `medico` y `paciente`.** El rol `administrador` **no recibe token** y sus endpoints **no cambian** en esta etapa.
- Consecuencia aceptada y que debe quedar escrita en `docs/risks.md` como riesgo nuevo (RB-07): los endpoints de administración (`/api/administradores/*`, `GET /api/general/auditoria`) y el cambio de contraseña de un administrador siguen sin autenticación. Con el backend público, cualquiera puede, por ejemplo, activar médicos o leer la auditoría. Se cierra cuando el equipo decida incluir a los administradores.
- El resto del plan está pensado para que incluir al administrador después sea solo añadir el rol a la matriz de § 4 y entregarle token.

## 2. Qué se toma del backend de seguridad (Node/Express) y qué no

Referencia: https://github.com/DiegoLaguna-17/Backend-Glucotracker-seguridad (el backend actual en FastAPI es un port de este).

**Se adopta (adaptado a FastAPI):**
- **Token con identidad y rol** firmado, verificado en cada petición (`verificarToken`), y 401 sin token, 403 con token inválido o vencido.
- **Autorización por rol y por permiso** después de autenticar (`getPermisos` y `verificarPermiso`). Aquí el equivalente mínimo es **autorizar por rol y por propiedad del recurso** (§ 4); los permisos finos por tabla (`usuario_rol`, `rol_permiso`) quedan fuera salvo que existan en el Supabase real (ver § 5, fase 0).
- Registro de seguridad de eventos de login (ya existe `registrar_auditoria`; se reutiliza).
- La política de bloqueo tras 3 intentos y el vencimiento de contraseña son de la Etapa B.

**No se copia (errores detectados en esa referencia):**
- Entregar el token solo en cookie. La app móvil no maneja bien cookies `httpOnly`; aquí va en el encabezado `Authorization: Bearer`.
- No usar `Math.random` ni compararlo con `!==` (OTP): la Etapa B usa `secrets` y comparación en tiempo constante.
- Un cambio de contraseña sin identidad (IDOR): la Etapa A lo protege para médico y paciente.
- Mensajes distintos antes de verificar la contraseña (enumeración de cuentas) y devolver `error.message` crudo al cliente.
- El `loginPrueba` de `auth.controller.js` ignora el resultado de `bcrypt` (`isValid` nunca se comprueba): no usarlo como modelo.
- Ver también las debilidades listadas en RB-01 a RB-06.

## 3. Estado actual (hallazgos)

- `POST /api/login` verifica correo y contraseña, genera OTP (`random.randint`, en memoria) y lo envía. `POST /api/verify-otp` devuelve `{id_usuario, rol, id_rol}` **sin token**.
- `core/config.py` ya tiene `JWT_SECRET` (por defecto inseguro `"secret-key"`) y `JWT_ALGORITHM`, sin usarse.
- Ningún router tiene dependencias de autenticación; los ids viajan en la ruta (`/misPacientes/{idMedico}`, `/pacientes/perfil/{idPaciente}`…): **cualquier id se puede pedir** (IDOR).
- `registrar_auditoria` deduce los ids de la ruta o del cuerpo.
- App móvil: `services/sesion.ts` guarda solo `{id_usuario, id_rol, rol}` en `expo-secure-store`; `services/http.ts` tiene un cliente `fetch` y un camino `XMLHttpRequest` para FormData; no envía ningún encabezado de autenticación.
- Servicio NLP: ya trae el gancho `requerir_autenticacion` (`CHATBOT_REQUIRE_AUTH`, hoy devuelve 401 si se activa porque no hay token que validar) — TASK-014 y TASK-025a.
- El despliegue a Azure es **automático al fusionar a `main`** (ADR-0013). La app instalada **no se actualiza sola**: ver § 7.

## 4. Matriz de endpoints (a confirmar en la fase 0 con el código real)

> **La matriz vigente es la del [ADR-0014](adr/0014-autenticacion-jwt.md)** (confirmada en la Fase 0); la tabla de abajo es la propuesta original y está desactualizada.

| Grupo | Endpoints | Regla |
|---|---|---|
| **Públicos** (sin token) | `POST /api/login`, `POST /api/verify-otp`, `POST /api/medicos/registrar`, `POST /api/pacientes/registrarPaciente`, `GET /api/medicos/ver`, catálogos (`/api/general/momentos`, `niveles`, `enfermedades`, `tratamientos`, `especialidades`), `GET /health`, `GET /metrics` | Sin cambio. Siguen públicos porque se usan antes de iniciar sesión (registro) o son datos de catálogo |
| **Solo médico** | `GET /api/medicos/perfil/{idUsuario}`, `misPacientes/{idMedico}`, `alertasActivas/{idMedico}`, `alertasResueltas/{idMedico}`, `POST responder/alerta`, `POST registrar/glucosa`, `PUT actualizar/{id_medico}` | Token con `rol=medico` y el id de la ruta o del cuerpo **igual a su `id_rol`** (o a su `id_usuario` en `perfil`) |
| **Solo paciente** | `GET /api/pacientes/perfil/{idPaciente}`*, `registros/{idPaciente}`*, `POST registrarGlucosa`, `PUT actualizarPaciente/{id_usuario}`, `GET obtenerDatosEmbarazo/{id_paciente}`, `GET /api/registro/datosGlucosa/{idUsuario}`, `POST /api/registro/registrarAlerta` | Token con `rol=paciente` y el id igual al propio. (*) `perfil` y `registros` también los consulta el médico del paciente: ver abajo |
| **Médico o paciente** (recurso compartido) | `GET /api/pacientes/perfil/{idPaciente}`, `registros/{idPaciente}` | Paciente: solo el suyo. Médico: solo pacientes que **tiene asignados** (verificar la relación real en el esquema, p. ej. `paciente.id_medico`) |
| **Cambio de contraseña** | `PUT /usuario/{id_usuario}/password` | Si el usuario objetivo es médico o paciente: exige token con ese mismo `id_usuario`. Si es administrador: sin cambio (RB-07) |
| **PDF** | `POST /api/paciente/pdf` | La app no lo usa (genera el PDF en el dispositivo). Exigir token médico/paciente, o retirarlo (decidir en la fase 0) |
| **Administración** (sin token, fuera de alcance) | `/api/administradores/*`, `GET /api/general/auditoria` | Sin cambio (RB-07) |

Reglas de respuesta: sin token o token inválido/vencido, **401**; token válido de otro rol o de otro dueño del recurso, **403**; mensajes genéricos y en español, sin revelar si el recurso existe. Los contratos de éxito **no cambian** (solo se añade `token` y `expires_in` en la respuesta de `verify-otp` para médico y paciente).

## 5. Fases

### Fase 0 — Especificación, decisiones y verificación de solo lectura (sin código de producto)
1. Actualizar `design.md` (nueva sección "Autenticación y autorización"), `tasks.md` (TASK-014 desglosada: 014a emisión, 014b protección de rutas, 014c app móvil, 014d NLP), `docs/risks.md` (RB-01 y RB-03 pasan a "En curso"; nuevo RB-07) y escribir `docs/adr/0014-autenticacion-jwt.md` (esquema JWT, transporte, expiración, validación de claves, alcance por rol).
2. Verificar con **solo lecturas** cómo se relaciona médico y paciente en el Supabase real, y si existen las tablas `usuario_rol`, `rol_permiso` o `permiso`. Anotar el hallazgo en el ADR. **No inventar permisos finos** si no existen.
3. Confirmar la matriz de § 4 contra el código de cada router y proponer los ajustes.
4. Preguntarme las decisiones abiertas de § 8.

### Fase 1 — Emisión del token (backend, sin exigirlo todavía)
- `backend/app/core/auth_jwt.py`: `crear_token(id_usuario, rol, id_rol)` y `decodificar_token(token)` con **PyJWT** (versión fijada en `requirements.txt`; revisar `pip check` y la prueba de aislamiento de dependencias). Algoritmo `HS256` en esta etapa (§ 8, decisión 1).
- Claims: `sub` (id_usuario), `rol`, `id_rol`, `iat`, `exp`, `jti`. **Sin correo, sin nombre, sin datos clínicos.** Expiración configurable (`JWT_EXPIRE_MINUTES`, por defecto 300, igual que la referencia). Verificar siempre `exp` y exigir el algoritmo esperado (rechazar `none`).
- `JWT_SECRET`: **quitar el valor por defecto inseguro**. Si falta o es corto (menos de 32 caracteres) y `AUTH_REQUIRED=true`, el servicio **no arranca**. Actualizar `backend/.env.example` (sin valores reales).
- `POST /api/verify-otp`: para `medico` y `paciente` añade `token` y `expires_in` a la respuesta; para `administrador` responde **exactamente igual que hoy**.
- Bandera `AUTH_REQUIRED` (por defecto `false` en esta fase): permite fusionar y desplegar sin romper la app ya instalada (§ 7).
- Pruebas: emisión por rol, administrador sin token, token manipulado, expirado, algoritmo `none`, secreto ausente.

### Fase 2 — Protección de rutas (backend)
- `Depends` reutilizables en `core/auth_jwt.py`: `usuario_actual` (lee `Authorization: Bearer`, 401), `requerir_rol("medico")`, `requerir_rol("paciente")`, `requerir_medico_o_paciente`, y verificadores de propiedad (`mismo_id_rol`, `mismo_id_usuario`, `medico_de_paciente`).
- Aplicarlos según § 4. Si `AUTH_REQUIRED=false`, los `Depends` **dejan pasar** (compatibilidad); si `true`, exigen.
- `registrar_auditoria`: tomar `id_usuario` e `id_rol` **del token** cuando exista, en lugar de deducirlos de la ruta. Sin datos personales en el registro.
- No devolver textos técnicos en 5xx: ya hay manejadores genéricos, mantener.
- Pruebas por endpoint protegido: sin token (401), token inválido o vencido (401), rol equivocado (403), id ajeno (403), éxito (200), y que con `AUTH_REQUIRED=false` el comportamiento anterior se conserva. Ampliar `tests/conftest.py` con una fábrica de tokens de prueba. Ejecutar el job `aislamiento-compose` y las pruebas de `test_aislamiento.py`.

### Fase 3 — App móvil
- `services/sesion.ts`: guardar `token` junto a la sesión en `expo-secure-store`; validar su forma en `esSesionValida`; no registrar el token jamás (`enmascarar` ya oculta tokens largos, añadir prueba).
- `services/http.ts`: adjuntar `Authorization: Bearer <token>` en **todas** las peticiones al backend de negocio (también en el camino `XMLHttpRequest` de FormData) cuando haya sesión; **no** enviarlo a otros orígenes.
- 401 del servidor: borrar la sesión y volver al login con el mensaje "Tu sesión terminó. Inicia sesión de nuevo." (no mostrar el mensaje del servidor). 403: "No tienes permiso para esta acción."
- Ajustar `auth.ts` para leer `token` de `verify-otp`; **administrador** sigue iniciando sesión sin token y no se le añade encabezado.
- Mantener funcionando el modo simulado (`EXPO_PUBLIC_USE_MOCK`) sin red ni token.
- Pruebas (`node --test`): encabezado presente y ausente, 401 limpia la sesión, el token nunca aparece en logs, administrador sin token.
- Documentar en `mobile/README.md`. **Subir `versionCode` en `app.json`** y recompilar con EAS (el usuario ejecuta `eas build`).

### Fase 4 — Servicio NLP (chatbot)
- Implementar en `backend/nlp_service/app/auth.py` la verificación del mismo token (el gancho `requerir_autenticacion` ya existe), **sin importar código de `backend/app/`** (ADR-0006: sin código compartido). Con HS256 comparten `JWT_SECRET`; ver § 8, decisión 1.
- `CHATBOT_REQUIRE_AUTH=true` solo cuando la app móvil ya envíe el token en el chatbot. Aceptar roles `medico` y `paciente`.
- La app: añadir el encabezado en `services/chatbot.ts`.
- Pruebas del servicio NLP (`nlp_test`) y cierre de TASK-025a.

## 6. Verificación de la Etapa A (criterios de aceptación)

1. `docker compose --profile pruebas run --rm backend_test` (y `nlp_test`) en verde; `npm run typecheck` y `npm test` en `mobile/` en verde; el CI completo en verde.
2. Con `AUTH_REQUIRED=true`: una petición sin token a cada ruta de médico o paciente da **401**; con el token de otro rol da **403**; un paciente que pide el id de otro paciente da **403**; un médico que pide un paciente no asignado da **403**.
3. Los endpoints públicos de § 4 siguen respondiendo sin token (registro, catálogos, login, `/health`).
4. Los endpoints de administración se comportan como antes (RB-07 documentado).
5. En la app instalada: iniciar sesión como médico y como paciente, registrar una glucosa y ver el historial funcionan; al vencer o borrar el token la app vuelve al login.
6. Ni los logs del backend ni los de la app contienen tokens, secretos, correos ni datos clínicos.
7. `docs/risks.md`, `design.md`, `tasks.md` y el ADR-0014 están actualizados y coinciden con el código.

## 7. Orden de despliegue (importante: CI/CD automático)

Cada fusión a `main` despliega en Azure sola. Para no dejar a la app instalada sin acceso:

1. Fusionar las **Fases 0, 1 y 2** con `AUTH_REQUIRED=false` (el comportamiento no cambia; el backend ya emite token).
2. En la VM, añadir en `backend/.env`: `JWT_SECRET` (generado con `python3 -c "import secrets; print(secrets.token_urlsafe(48))"`, **nunca** en git ni en el chat) y mantener `AUTH_REQUIRED=false`. Recrear el contenedor: `docker compose up -d --force-recreate backend`.
3. Fusionar la **Fase 3** y **recompilar el APK** con EAS (versionCode mayor). Instalar la app nueva.
4. Con la app nueva funcionando, poner `AUTH_REQUIRED=true` en el `.env` de la VM y recrear el backend. A partir de ahí se exige el token.
5. Recién entonces, Fase 4 (NLP): `CHATBOT_REQUIRE_AUTH=true` en el `.env` de la VM y recrear `nlp_service`.

Reversión inmediata si algo falla: `AUTH_REQUIRED=false` y recrear el backend (no hace falta redesplegar código).

## 8. Decisiones abiertas (Opus debe preguntármelas en la fase 0)

1. **Algoritmo y claves:** `HS256` con un secreto compartido (simple; el servicio NLP podría falsificar tokens porque tiene el mismo secreto) o un algoritmo asimétrico (`RS256`/`ES256`: el backend firma, el NLP solo verifica con la clave pública; es la preferencia escrita en RT-01 y en el TODO de `nlp_service/app/auth.py`, que además pide devolver el id del usuario para limitar la tasa por usuario; implica manejar un par de claves en los `.env`). Recomendación: `HS256` en la Etapa A por simplicidad, dejando constancia en el ADR-0014 de que se aparta de la preferencia de RT-01, y pasar a asimétrico si el chatbot se endurece más. Si prefieres seguir RT-01 desde el inicio, se cambia solo `core/auth_jwt.py` y la verificación del NLP.
2. **Duración:** 5 horas sin renovación (como la referencia) o más corta con refresh token. Recomendación: 5 horas, sin refresh, y volver a iniciar sesión con OTP al vencer.
3. **Cierre de sesión:** solo borrar el token en el teléfono, o lista de tokens revocados (`jti`) en el servidor. Recomendación: borrar en el teléfono; la revocación llega con la Etapa B si hace falta.
4. **`POST /api/paciente/pdf`:** exigir token o retirarlo, ya que la app no lo usa.
5. **Relación médico–paciente** para autorizar al médico: confirmar la columna real del esquema.

## 9. Etapa B (después del token, fuera de este plan de ejecución)

Por orden de prioridad, cada una con su ADR o ampliación del ADR-0014 y sus pruebas:
1. **Inicio de sesión:** mensajes iguales para "correo no existe" y "contraseña incorrecta" (hoy el backend revela cuál); bloqueo tras 3 intentos fallidos (columnas `intentos_fallidos`/`estado` si existen en el esquema real); límite de tasa por IP y por usuario en `login` y `verify-otp`.
2. **OTP (RB-04):** `secrets.randbelow`, comparación en tiempo constante, máximo de intentos por código, y almacén compartido con caducidad (no en memoria del proceso).
3. **CORS (RB-02):** quitar `"*"` y leer los orígenes permitidos de una variable de entorno (la app móvil nativa no usa CORS).
4. **Cabeceras de seguridad** y `Content-Type`/`nosniff` (la referencia ya las tiene: HSTS, `X-Frame-Options`, `nosniff`).
5. **Registro de errores (RB-05):** quitar los `print()` de excepciones y avisar cuando la auditoría falle (hoy `except: pass`).
6. **Administradores:** incluirlos en el token y proteger `/api/administradores/*` y la auditoría (cierra RB-07).
7. **Vencimiento de contraseña a 3 meses** (en la referencia), si el equipo lo quiere.
8. **HTTPS** con proxy (queda junto al despliegue en Azure, fuera de este plan).
