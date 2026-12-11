# 14. Autenticación con JWT para médicos y pacientes

* **Estado:** Aceptado
* **Fecha de decisión:** 2026-12-04
* **Autores:** Equipo GlucoTracker

## Contexto y Problema
El backend de negocio (`backend/app/`) no autentica ninguna petición (RB-01). `POST /api/login` verifica la contraseña y envía un OTP por correo; `POST /api/verify-otp` devuelve `{id_usuario, rol, id_rol}` **sin token**. Los ids viajan en la ruta o en el cuerpo (`/misPacientes/{idMedico}`, `/pacientes/registros/{idPaciente}`…), así que cualquier cliente puede leer o escribir los datos de cualquier paciente con solo cambiar un número (IDOR). `core/config.py` ya tenía `JWT_SECRET` con un valor por defecto inseguro (`"secret-key"`, RB-03) que nunca se usó. El backend se despliega solo al fusionar a `main` (ADR-0013) y la app instalada no se actualiza sola.

El equipo decidió empezar la seguridad por el token (plan en `docs/plan-seguridad.md`, Etapa A) y **solo para los roles `medico` y `paciente`**. El administrador queda igual por ahora (RB-07). CORS, el endurecimiento del OTP y del login quedan para la Etapa B.

**Verificación de solo lectura en el Supabase real (2026-12-04, Fase 0):**
* La relación médico–paciente es la columna **`paciente.id_medico`** (la usan ya `misPacientes` y `registrarAlerta`). Una alerta se liga a su paciente por `alertas.id_registro` → `registro_glucosa.id_paciente`.
* **Las tablas de permisos finos existen y tienen datos**, heredadas del backend de referencia en Node: `usuario_rol` (24 filas; `id_usuario`, `id_rol`, `activo`, `fecha_inicio`, `fecha_fin`), `rol_permiso` (61; `id_rol`, `id_permiso`, `activo`), `permiso` (16; `id_permiso`, `nombre`) y `roles` (11; `id_rol`, `nombre_rol`, `activo`). **El código FastAPI no las usa**: decide el rol con `usuario.rol`, que solo tiene tres valores. Ojo: el `id_rol` de esas tablas es el id de un rol de la tabla `roles`, mientras que el `id_rol` de la sesión de la app es el id del médico o del paciente (`medico.id_medico`, `paciente.id_paciente`).
* La ruta `GET /api/registro/datosGlucosa/{idUsuario}` se llama así, pero el código filtra por `id_paciente`: el parámetro es el id del paciente.
* La app del médico llama también a `GET /api/registro/datosGlucosa/{id}` y a `POST /api/registro/registrarAlerta` (registro de glucosa por el médico, TASK-067); no usa `PUT /usuario/{id}/password` ni `POST /api/paciente/pdf`.

## Alternativas Consideradas
1. **Supabase Auth:** sesiones y renovación ya resueltas, pero obliga a migrar las cuentas y las contraseñas bcrypt de la tabla `usuario`, y el OTP propio por correo dejaría de tener sentido. Demasiado cambio para esta etapa.
2. **JWT propio firmado con HS256 (elegida):** un secreto (`JWT_SECRET`) en el `.env`, una librería (PyJWT) y verificación local en cada petición. El servicio NLP lo verifica con el mismo secreto.
3. **JWT propio con algoritmo asimétrico (RS256/ES256):** el backend firma con la clave privada y el NLP solo verifica con la pública, que es la preferencia escrita en RT-01. Más seguro entre servicios, pero exige manejar un par de claves en los `.env` y su rotación.
4. **Sesión en el servidor o cookie `httpOnly` (como la referencia en Node):** la app nativa no maneja bien las cookies `httpOnly` y una sesión en memoria no sobrevive a reinicios ni escala a varias instancias.

## Decisión Tomada
**Esquema:** JWT firmado con **HS256** (PyJWT con versión exacta en `backend/requirements.txt`). Se aparta a propósito de la preferencia de RT-01 por simplicidad; se pasa a un algoritmo asimétrico si el chatbot se endurece más (solo cambian `core/auth_jwt.py` y la verificación del NLP).

**Emisión (TASK-014a):**
* `POST /api/verify-otp` añade `token` y `expires_in` (segundos) a la respuesta **solo para `medico` y `paciente`**. Para `administrador` la respuesta es exactamente la de antes. Tampoco se emite token si el `id_rol` no es válido (hoy llega `0` cuando falta la fila del médico o del paciente). El resto del contrato no cambia.
* Claims: `sub` (id_usuario, como texto), `rol`, `id_rol` (id del médico o del paciente), `iat`, `exp` y `jti`. **Sin correo, nombre ni datos clínicos.**
* Duración `JWT_EXPIRE_MINUTES` (por defecto 300, es decir, 5 horas), **sin refresh token**: al vencer se vuelve a iniciar sesión con OTP.
* `JWT_SECRET` **sin valor por defecto**. Válido solo si tiene al menos 32 caracteres. Con `AUTH_REQUIRED=true` y un secreto ausente o corto, el backend **no arranca**. Con `AUTH_REQUIRED=false` y sin secreto válido, arranca, `verify-otp` responde como antes (sin token) y el log avisa sin mostrar el valor. Así se puede fusionar y desplegar antes de configurar el secreto en la VM.
* Al verificar: se exige el algoritmo HS256 (se rechaza `none` y cualquier otro), la firma y `exp`, y que `rol` sea `medico` o `paciente` con `sub` e `id_rol` presentes.

**Transporte:** encabezado `Authorization: Bearer <token>`. La app lo guarda en `expo-secure-store` junto a la sesión y nunca lo registra.

**Protección de rutas (TASK-014b):** dependencias reutilizables en `backend/app/core/auth_jwt.py`. Primero se autentica y después se autoriza **por rol y por propiedad del recurso**. **No se usan las tablas de permisos finos** en esta etapa: su relación con los tres roles de `usuario.rol` no está documentada y no hace falta para cerrar el IDOR. Quedan anotadas para cuando se incluya al administrador.

| Grupo | Endpoints | Regla |
|---|---|---|
| Públicos (sin token) | `POST /api/login`, `POST /api/verify-otp`, `POST /api/medicos/registrar`, `POST /api/pacientes/registrarPaciente`, `GET /api/medicos/ver`, `GET /api/general/{momentos, niveles, enfermedades, tratamientos, especialidades}`, `GET /health`, `GET /metrics` | Sin cambio |
| Solo médico, id propio | `GET /api/medicos/perfil/{idUsuario}` (= `sub`); `GET misPacientes/{idMedico}`, `alertasActivas/{idMedico}`, `alertasResueltas/{idMedico}` y `PUT actualizar/{id_medico}` (= `id_rol`) | `rol = medico` y el id igual al propio |
| Solo médico, con propiedad | `POST /api/medicos/registrar/glucosa` | `id_medico` del cuerpo = `id_rol` **y** el paciente del cuerpo tiene `paciente.id_medico = id_rol` |
| | `POST /api/medicos/responder/alerta` | `id_medico` del cuerpo = `id_rol` **y** la alerta es de un paciente con `paciente.id_medico = id_rol` |
| Solo paciente, id propio | `POST /api/pacientes/registrarGlucosa` (`id_paciente` del cuerpo = `id_rol`); `PUT actualizarPaciente/{id_usuario}` (= `sub`); `GET obtenerDatosEmbarazo/{id_paciente}` (= `id_rol`) | `rol = paciente` y el id igual al propio |
| Médico o paciente | `GET /api/pacientes/perfil/{idPaciente}`, `GET /api/pacientes/registros/{idPaciente}`, `GET /api/registro/datosGlucosa/{idUsuario}` (el parámetro es el id del paciente) | Paciente: solo el suyo. Médico: solo pacientes con `paciente.id_medico = id_rol` |
| | `POST /api/registro/registrarAlerta` | El registro (`id_registro`) es de un paciente que es el propio (paciente) o uno asignado (médico), y el `id_medico` del cuerpo es el médico asignado a ese paciente |
| | `POST /api/paciente/pdf` | Solo rol (médico o paciente): el cuerpo no se liga a un id guardado. La app no lo usa |
| Cambio de contraseña | `PUT /usuario/{id_usuario}/password` | Si el usuario es médico o paciente: token con ese mismo `sub`. Si es administrador: sin cambio (RB-07) |
| Administración (fuera de alcance) | `/api/administradores/*`, `GET /api/general/auditoria` | Sin cambio (RB-07) |

**Respuestas:** sin token, o con token inválido, manipulado o vencido, **401** («Tu sesión no es válida o terminó. Inicia sesión de nuevo.») con `WWW-Authenticate: Bearer`. Con token válido de otro rol o de otro dueño, **403** («No tienes permiso para esta acción.»). Si el recurso no existe en una comprobación de propiedad, también **403**, para no revelar si existe. Mensajes genéricos en español, con la forma `{"error": ...}` que ya lee la app. Los contratos de éxito no cambian. Se aparta de la referencia en Node, que respondía 403 al token vencido.

**Bandera `AUTH_REQUIRED`** (por defecto `false`): con `false`, las dependencias **dejan pasar** como antes, aunque falte el token o sea inválido. Si llega un token válido, la auditoría lo usa. Con `true`, se exige todo lo de la tabla. Reversión inmediata: volver a `false` y recrear el contenedor del backend, sin redesplegar código.

**Auditoría:** `registrar_auditoria` toma `id_usuario`, `rol` e `id_rol` del token cuando existe, en lugar de deducirlos de la ruta o del cuerpo. No registra el token ni datos personales.

**App móvil (TASK-014c):** guarda el token con la sesión; lo envía solo a `API_BASE_URL` (también en el camino `XMLHttpRequest` de los FormData) y nunca a otros orígenes. Un 401 borra la sesión y vuelve al login con «Tu sesión terminó. Inicia sesión de nuevo.»; un 403 muestra «No tienes permiso para esta acción.». El administrador inicia sesión sin token y sin encabezado. El modo simulado sigue sin red ni token. Cerrar sesión solo borra el token del teléfono.

**Servicio NLP (TASK-014d):** `app/auth.py` verifica el mismo token con el mismo `JWT_SECRET` en su propio `.env` y su propia copia de la verificación (no importa nada de `backend/app/`, ADR-0006). Acepta los roles `medico` y `paciente`; otro rol cuenta como token inválido (401). Devuelve el `sub` para que el límite de tasa sea por usuario (por IP sin token). **`CHATBOT_REQUIRE_AUTH` pasa a `false` por defecto** (decisión del usuario en la Fase 4; antes `true`), para que el NLP arranque siempre; con `true` y sin un `JWT_SECRET` válido no arranca. El secreto **no** se comparte por Compose: `backend/nlp_service/.env` lleva una copia del mismo valor que `backend/.env`, copiada a mano sin pasar por git ni por el chat; las dos copias se rotan juntas. `CHATBOT_REQUIRE_AUTH=true` solo cuando la app ya envía el token al chatbot.

**Orden de despliegue** (§ 7 del plan): fusionar emisión y protección con `AUTH_REQUIRED=false`; poner `JWT_SECRET` en el `backend/.env` de la VM (generado allí, nunca en git ni en el chat) y recrear el backend; publicar la app nueva (con `versionCode` mayor); poner `AUTH_REQUIRED=true`; copiar en la VM el mismo `JWT_SECRET` al `backend/nlp_service/.env` y, **solo después**, poner `CHATBOT_REQUIRE_AUTH=true` y recrear `nlp_service`.

## Consecuencias
* **Positivas:** se cierra el IDOR de médicos y pacientes (RB-01) y se retira el secreto por defecto (RB-03). La auditoría registra la identidad real. La bandera permite desplegar por partes y revertir sin tocar código. Incluir al administrador después es añadir su rol a la tabla y emitirle token.
* **Negativas / riesgos asumidos:**
  * Con HS256, el servicio NLP tiene el mismo secreto que el backend y podría **falsificar** tokens. Se aparta de la preferencia de RT-01; si el NLP se compromete, hay que rotar `JWT_SECRET` en ambos.
  * **Sin revocación:** un token robado sirve hasta que vence (como mucho 5 horas). Cerrar sesión no lo invalida en el servidor. La lista de `jti` revocados queda para la Etapa B si hace falta.
  * **El administrador sigue sin autenticación** (RB-07): activar cuentas, leer la auditoría y cambiar la contraseña de un administrador siguen abiertos.
  * Las comprobaciones de propiedad añaden una consulta a Supabase en algunas rutas del médico.
  * Las tablas de permisos finos del Supabase real quedan sin usar, aunque existen.
  * El login y el OTP siguen con sus debilidades (enumeración de cuentas, `random.randint`, en memoria: RB-04) hasta la Etapa B.
