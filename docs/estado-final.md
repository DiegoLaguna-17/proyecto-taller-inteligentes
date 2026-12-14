# Estado final de GlucoTracker

> Cierre del proyecto: **2026-12-14**. El sistema quedó desplegado y verificado ese día; después se apaga y no habrá más desarrollo. Las fuentes de verdad siguen siendo `requirements.md`, `design.md` (1.24.0), `tasks.md` y `docs/risks.md`.

## Arquitectura desplegada

| Pieza | Dónde y cómo |
|---|---|
| Backend de negocio (FastAPI, `backend/app/`) | Máquina virtual de Azure (Ubuntu), contenedor de Docker Compose. Público solo por **HTTPS** en `https://api.apiglucotracker.com` |
| Chatbot NLP (FastAPI, `backend/nlp_service/`) | Misma VM, contenedor propio. Público solo por **HTTPS** en `https://chatbot.apiglucotracker.com`; proveedor LLM externo (Gemini) |
| Servicio de ML (`backend/ml_service/`) | Misma VM, **sin puertos publicados**, solo en la red interna `red_ml`; lo llama el backend. Modelo informativo |
| Caddy (ADR-0017) | Termina TLS con Let's Encrypt (80 → 443) y reenvía por `red_proxy`. `/metrics` → 404 por HTTPS |
| Base de datos | Supabase (PostgreSQL gestionado); solo el backend accede |
| Monitoreo (ADR-0012) | Prometheus, blackbox y Grafana en la VM, sin puertos públicos; se consultan por túnel SSH |
| CI/CD (ADR-0013) | GitHub Actions: pruebas en cada PR y push; en push a `main`, despliegue por SSH a la VM con comprobación de salud |
| App móvil | React Native (Expo), APK Android compilado con **EAS Build** (`versionCode` 5, solo HTTPS) |
| DNS | Cloudflare, solo DNS (sin proxy), registros A de `api` y `chatbot` |

En Azure quedan abiertos solo 22 (SSH), 80 y 443. 8000 y 8001 se cerraron el 2026-12-14.

## Qué quedó construido y verificado
Verificado por el usuario en dispositivo (tablet y teléfono) y en la VM el 2026-12-14:
- **Login con OTP** para los tres roles, con **JWT** para médicos y pacientes (ADR-0014). En la VM están `AUTH_REQUIRED=true` y `CHATBOT_REQUIRE_AUTH=true`: sin token, 401; también se probó la sesión vencida.
- **Paciente:** inicio, registro de tomas con clasificación y alerta, historial, perfil y edición.
- **Médico:** pacientes, detalle, registro de tomas, alertas con respuesta, reportes y PDF, perfil.
- **Administrador:** solicitudes, activación de cuentas, usuarios y auditoría.
- **Chatbot educativo** con token, límites y aviso médico.
- **Recuperación de contraseña** (ADR-0015): código por correo, límites (también por IP real) y aviso de cambio.
- **Teclado y botón «atrás» de Android** (ADR-0016).
- **HTTPS con Caddy:** certificados válidos, redirección 308, `/metrics` → 404 y la IP real del cliente en los límites.
- **Monitoreo:** objetivos en UP y alerta de caída en FIRING al simular una caída.
- **CI/CD:** CI en verde; un PR con una prueba rota queda en rojo; un push a `main` despliega.
- **Pruebas automáticas** (últimas ejecuciones): backend 482, chatbot 134, app 300, y aislamiento de Compose y Caddy 23.

## Qué NO se hizo y por qué
Cada punto está en tasks.md con estado `[-]` (fuera de alcance al cierre) y su motivo.
- **Etapa B de seguridad** (TASK-079, salvo HTTPS): no hubo tiempo antes del cierre. Incluye login con bloqueo, OTP robusto, CORS, cabeceras, logs, administradores con token y la limpieza de contraseñas sin hash.
- **Migraciones del esquema** (TASK-005 a 009): el esquema de Supabase se creó fuera del repositorio. TASK-029 lo documentó (design.md § Contrato reconciliado), pero no hay migraciones versionadas.
- **Detalles del contrato:** el historial no se filtra por fechas en el servidor (TASK-019; la app filtra), el PDF del backend admite médico y paciente (TASK-020) y el alta no se restringe al administrador con token (TASK-015).
- **Clasificación ADA y alertas en el backend** (TASK-012a, 012): las hace la app.
- **Modelo de ML** (TASK-010, 011, 017 y subtareas): no supera el azar con los datos disponibles; queda experimental e informativo.
- **Evaluación del chatbot** (TASK-013f, 013g) y corpus de emergencias (TASK-013h, post-v1).
- **Auditorías y pruebas finales:** auditoría completa (TASK-025, 025b), prueba de carga (TASK-027) y prueba de usabilidad con personas (TASK-028).

## Limitaciones conocidas
1. **Administración sin token:** las rutas `/api/administradores/*` y la auditoría no exigen autenticación (RB-07, aceptado al cierre). El tráfico va cifrado por HTTPS, pero cualquiera que conozca las rutas puede llamarlas.
2. **Etapa B sin ejecutar:**
   - el OTP se genera con `random.randint` y vive en memoria (RB-04);
   - CORS es permisivo (RB-02);
   - quedan `print()` de errores y la IP de origen en los logs de uvicorn (RB-05);
   - no hay cabeceras de seguridad;
   - el token no se revoca al cambiar la contraseña (RB-08).
3. **Modelo de ML informativo:** muestra una probabilidad al médico, sin calibrar y sin validez clínica; no dispara alertas (ML-D5, RIA-01).
4. **TalkBack sin verificar:** no se probó la app con lector de pantalla (RT-07).
5. **Contraseñas sin hash identificadas:** dos filas de `usuario` guardan la contraseña sin bcrypt. Están identificadas y no se limpiaron (RB-11); esos usuarios pueden fijar una nueva con la recuperación de contraseña.

## Cómo reconstruir el sistema desde cero
1. **Código y configuración:** clonar el repositorio. Crear cada `.env` a partir de su `.env.example` (`backend/.env.example`, `backend/nlp_service/.env.example`, `backend/ml_service/.env.example` y, en la app, `mobile/.env.example`). Los secretos nunca van al repositorio.
2. **Base de datos:** un proyecto de Supabase con las tablas de design.md § Contrato reconciliado (no hay migraciones: hay que crearlas a mano) y sus credenciales en `backend/.env`.
3. **Local:** `docker compose up -d --build`, luego generar el modelo de ML en el volumen y correr las pruebas. Ver el [README de la raíz](../README.md), § «Levantar todo con Docker».
4. **Azure:** VM, reglas de red, Cloudflare (solo DNS), `COMPOSE_PROFILES=https`, Caddy, monitoreo por túnel SSH y CI/CD. Ver [docs/despliegue-azure.md](despliegue-azure.md), secciones 1 a 10.
5. **App:** variables de EAS con las URL https y `eas build --platform android --profile preview`. Ver [mobile/README.md](../mobile/README.md) y docs/despliegue-azure.md § 10, paso d.
6. **Servicios:** [backend/nlp_service/README.md](../backend/nlp_service/README.md) y [backend/ml_service/README.md](../backend/ml_service/README.md).
