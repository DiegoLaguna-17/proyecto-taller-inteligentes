# 0017. HTTPS con Caddy delante del backend y del chatbot

* **Estado:** Aceptado (preguntas abiertas respondidas por el usuario el 2026-12-14; implementación en TASK-079a)
* **Fecha de decisión:** 2026-12-14
* **Autores:** Equipo GlucoTracker

## Contexto y Problema
NFR-001 y design.md § Security Design exigen que el tráfico entre la app y los servicios viaje cifrado. Hoy el backend (8000) y el chatbot NLP (8001) se publican por HTTP plano en la VM de Azure (`docs/despliegue-azure.md`). El APK lleva `usesCleartextTraffic: true` para poder hablar con ellos, así que el token JWT, las contraseñas, los códigos OTP y de recuperación, y los datos clínicos viajan en claro (RB-12). Es el punto 7 de la Etapa B (`docs/plan-seguridad.md` § 9, TASK-079).

Datos del entorno:
* Dominio en Cloudflare, **solo DNS** (nube gris, sin proxy). Registros A hacia la IP pública de la VM: `api.apiglucotracker.com` (backend) y `chatbot.apiglucotracker.com` (chatbot).
* En Azure ya están abiertos 80 y 443. 8000 y 8001 siguen abiertos porque el APK instalado los usa.
* El despliegue es `docker compose --env-file backend/.env ... up -d --build --remove-orphans` desde el CI (ADR-0013), y la comprobación de salud usa `localhost:8000` y `localhost:8001` dentro de la VM.
* El servicio de ML no se publica (ADR-0008) y no debe pasar por ningún proxy.

## Alternativas Consideradas
1. **Caddy en la VM, con certificados de Let's Encrypt** (elegida). Un contenedor más en el compose. Emite y renueva los certificados solo y redirige HTTP a HTTPS. La configuración (`Caddyfile`) son pocas líneas versionadas en el repositorio.
   * Pros: sin pasos manuales de certificados; el cifrado llega hasta la VM; no depende de Cloudflare más allá del DNS.
   * Contras: un servicio más que operar. Los certificados deben persistir en un volumen por los límites de emisión de Let's Encrypt.
2. **Proxy de Cloudflare (nube naranja) en modo Flexible.** Cloudflare termina TLS y habla HTTP con la VM.
   * Contras: el tramo Cloudflare → VM va en claro, así que no cumple NFR-001 de punta a punta, y Cloudflare ve todo el tráfico (datos clínicos). Además, la IP real del cliente llega en una cabecera de Cloudflare, en la que habría que confiar.
3. **Proxy de Cloudflare en modo Full / Full (strict).** Cifra los dos tramos, pero exige igual un certificado en la VM (de origen de Cloudflare o de Let's Encrypt), así que no ahorra el proxy local.
   * Contras: suma un tercero que descifra el tráfico clínico. Para los límites por IP habría que confiar en los rangos de Cloudflare. Los subdominios de segundo nivel y el tamaño de las subidas quedan sujetos a sus límites. Se puede añadir más adelante si hace falta protección DDoS.
4. **Nginx + certbot.** Equivalente en resultado, pero con renovación y recarga manuales (cron o *timer*) y más configuración.
5. **Sin HTTPS** (seguir con 8000/8001 en HTTP). Incumple NFR-001 y obliga a mantener `usesCleartextTraffic`. Descartada.
6. **TLS en uvicorn directamente.** Habría que gestionar los certificados a mano en cada servicio y renovarlos fuera de banda. Descartada.

## Decisión Tomada
Caddy (imagen oficial `caddy` con versión fijada) como **servicio del compose principal**, en el perfil `https`, que la VM activa con `COMPOSE_PROFILES=https` en su `backend/.env`. Compose lee `COMPOSE_PROFILES` del `--env-file`, así que el CI no cambia. En los equipos de desarrollo Caddy no arranca: no ocupa 80/443 ni intenta pedir certificados de un dominio que no apunta a ellos.

* **Publica** 80 (TCP: reto ACME y redirección a HTTPS) y 443 (TCP). Solo HTTP/1.1 y HTTP/2: no se anuncia HTTP/3, porque Azure solo tiene abierto 443/TCP.
* **Volúmenes con nombre** `caddy_datos` (`/data`: certificados y cuenta ACME) y `caddy_config` (`/config`). Recrear el contenedor no vuelve a pedir certificados. `restart: unless-stopped`.
* **`deploy/caddy/Caddyfile`**, montado en solo lectura, con dos bloques por nombre de host:
  * `api.apiglucotracker.com` → `reverse_proxy backend:8000`
  * `chatbot.apiglucotracker.com` → `reverse_proxy nlp_service:8001`
  * En ambos, `/metrics` y `/metrics/*` → **404** (Prometheus sigue leyéndolo por la red interna).
  * Sin registro de accesos (no se escriben IPs ni rutas, NFR-001), sin secretos y sin correo ACME en el archivo (pregunta abierta 3).
* **Redes.** Una red nueva, `red_proxy`, con subred fija, para Caddy, backend y `nlp_service`. Caddy tiene una IP fija ahí y **no** está en `red_ml` ni en `publica`. La red `publica` y `red_ml` no cambian. Como la red es nueva, el despliegue no tiene que recrear redes existentes.
* **IP real del cliente.** Caddy, por defecto, ignora el `X-Forwarded-For` que manda el cliente (sin `trusted_proxies`) y escribe el suyo con la IP de la conexión. El backend y el NLP siguen con `--proxy-headers` y `FORWARDED_ALLOW_IPS`, que debe incluir **la IP fija de Caddy** (nunca `*`).
  * El uvicorn del backend (0.30.6) compara IPs exactas: **no acepta redes CIDR**. El del NLP (0.54.0) sí las acepta. Por eso se usa la IP fija de Caddy y no la subred, y vale igual en los dos.
  * Por 8000 y 8001 directos las peticiones llegan desde la puerta de enlace de Docker, que no es de confianza, así que un `X-Forwarded-For` falso se ignora.
* **ML.** Sin cambios: sin puertos, solo en `red_ml`, ningún bloque del Caddyfile apunta a él.
* **8000 y 8001 siguen publicados** en esta entrega (compatibilidad con el APK `versionCode` 4). Después de instalar el APK nuevo (solo HTTPS), el usuario cierra sus reglas en Azure. En un segundo paso se publican solo en `127.0.0.1`, que es lo que usa la comprobación del CI.
* **App.** El APK nuevo apunta a `https://api.apiglucotracker.com` y `https://chatbot.apiglucotracker.com` (variables de EAS), sin `usesCleartextTraffic` y con `versionCode` 5. No hay cambios de código.

## Consecuencias
* **Positivas:**
  * Tráfico cifrado de punta a punta con certificados válidos que se renuevan solos.
  * `/metrics` deja de ser público por los hosts HTTPS.
  * Los límites por IP (recuperación de contraseña y chatbot) ven la IP real del cliente detrás de Caddy.
  * El CI no cambia.
* **Negativas / Riesgos asumidos:**
  * Mientras 8000 y 8001 sigan abiertos, el HTTP plano y `/metrics` siguen alcanzables por esos puertos, y los límites por IP de ese tráfico ven la puerta de enlace de Docker (RB-12 sigue «En curso» hasta cerrarlos).
  * Si el DNS no apunta a la VM o 80/443 están cerrados, Caddy no obtiene el certificado: reintenta con espera y no afecta a 8000/8001 ni a la comprobación del CI.
  * Un servicio más que mantener (actualizar la versión fijada de la imagen).
  * La subred fija de `red_proxy` no debe chocar con la red de la VM ni con otras redes de Docker.

## Preguntas abiertas (Fase 0) — resueltas el 2026-12-14
1. **Perfil:** `https`, activado con `COMPOSE_PROFILES=https` en el `backend/.env` de la VM.
2. **`FORWARDED_ALLOW_IPS`:** opción (a), valor fijo `127.0.0.1,10.250.250.2` en el `environment` del compose para `backend` y `nlp_service`. `environment` gana a `env_file`, así que un `.env` no lo cambia; lo comprueba `test_aislamiento.py` con `docker compose config`. El backend sigue sin arrancar con `*`.
3. **Correo ACME:** ninguno.
4. **Subred:** `10.250.250.0/29`, con Caddy en `10.250.250.2`. Las IP automáticas salen de `ip_range` `10.250.250.4/30`, así que ningún otro contenedor puede ocupar la de Caddy. `red_proxy` solo tiene a Caddy, al backend y a `nlp_service`. El usuario comprueba en la VM que no se solapa (`hostname -I`).

## Implementación (Fase 1, 2026-12-14)
* Imagen `caddy:2.11.9-alpine`. `caddy validate` y `caddy fmt` del `Caddyfile` con esa imagen: válido y con formato correcto.
* Prueba de comportamiento con una copia en HTTP y servicios de eco:
  * `/health` se reenvía al servicio de cada host.
  * `/metrics`, `/metrics/`, `/METRICS` y `/metrics/x` devuelven 404.
  * Un `X-Forwarded-For: 1.2.3.4` enviado por el cliente se descarta y el servicio recibe la IP de la conexión.
* Sin HSTS ni otras cabeceras (otro bloque de TASK-079).
