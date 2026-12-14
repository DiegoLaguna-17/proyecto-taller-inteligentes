# Despliegue en Azure (maquina virtual, fase demo)

Alcance: una maquina virtual con Docker Compose, accesible por IP publica y HTTP (sin dominio ni HTTPS).
Solo para la exposicion de la materia, con datos de prueba. HTTPS con Caddy queda para una fase posterior.

## 1. Recursos en el portal de Azure
1. Grupo de recursos `glucotracker-rg` (al terminar la materia se borra entero y deja de cobrar todo).
2. Maquina virtual: Ubuntu Server 24.04 LTS, tamano `Standard_B2s` (2 vCPU, 4 GB), autenticacion con clave SSH
   (usuario `azureuser`; descargar el `.pem`), disco de 64 GB.
3. IP publica: en la pestana Redes, crear una IP publica con asignacion **Estatica** (SKU Standard).
4. Reglas de entrada del grupo de seguridad de red:
   - 22 (SSH): si es posible, solo desde tu IP.
   - 8000 (backend) y 8001 (chatbot): solo durante la transicion a HTTPS. **Cerrados el 2026-12-14** (seccion 10,
     paso e); una instalacion nueva no los necesita.
   - 80 y 443 (TCP, cualquier origen): Caddy, HTTPS con Let's Encrypt (ADR-0017, seccion 10).
   - NO abrir 8002 (ML), 9090 (Prometheus) ni 3000 (Grafana).

## 2. Preparar la VM
```bash
ssh -i clave.pem azureuser@IP_PUBLICA
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker $USER
exit   # volver a entrar por SSH para que el grupo aplique
```

## 3. Codigo y variables
```bash
git clone https://github.com/DiegoLaguna-17/proyecto-taller-inteligentes.git
```
Desde la PC (PowerShell), copiar el `.env` real sin pasarlo por git:
```powershell
scp -i clave.pem backend\.env azureuser@IP_PUBLICA:~/proyecto-taller-inteligentes/backend/.env
```
Revisar en ese `.env` que ninguna URL apunte a `localhost` ni a la IP de la PC.

## 4. Levantar
```bash
cd ~/proyecto-taller-inteligentes
docker compose up -d --build
docker compose run --rm ml_entrenar_demo
docker compose restart ml_service
docker compose ps
curl -s localhost:8000/health
curl -s localhost:8001/health
```

## 5. Comprobar desde fuera
En el navegador del telefono (con datos moviles): `http://IP_PUBLICA:8000/health`.

## 6. Monitoreo (opcional)
```bash
docker compose --env-file backend/.env -f docker-compose.yml -f docker-compose.monitoring.yml up -d --build
```
Grafana y Prometheus escuchan solo en la VM; verlos desde la PC con un tunel:
```powershell
ssh -i clave.pem -L 3000:localhost:3000 -L 9090:localhost:9090 azureuser@IP_PUBLICA
```
y abrir `http://localhost:3000` y `http://localhost:9090`.

## 7. App movil
Desde ADR-0017 la app usa HTTPS: `https://api.apiglucotracker.com` y `https://chatbot.apiglucotracker.com`, sin puerto,
y el APK ya no permite trafico en claro (sin `usesCleartextTraffic`). Pasos en la seccion 10, paso d.

## 8. Costos
- Detener (desasignar) la VM desde el portal cuando no se use: deja de cobrar el computo.
- Con IP estatica la direccion se conserva al desasignar; no hay que recompilar el APK.
- Al terminar la materia: borrar el grupo de recursos.

## 9. CI/CD con GitHub Actions (ADR-0013)
El workflow `.github/workflows/ci-cd.yml` prueba cada push y PR a `main` y, en push a `main`, despliega en la VM por SSH.

1. **Clave solo para el pipeline** (en la PC, en una carpeta fuera del repositorio):
   ```powershell
   ssh-keygen -t ed25519 -f ci_deploy -N '""' -C "github-actions"
   ```
   Se crean `ci_deploy` (privada) y `ci_deploy.pub` (publica).
2. **Autorizarla en la VM:** pegar el contenido de `ci_deploy.pub` como una linea nueva al final de `~/.ssh/authorized_keys`.
3. **Huella de la VM** (en la PC): `ssh-keyscan -t ed25519 IP_PUBLICA` y copiar la linea que imprime.
4. **GitHub, Settings, Environments:** crear el entorno `azure` (opcional: activar "Required reviewers" para aprobar cada despliegue).
5. **Secretos del entorno `azure`:**
   - `VM_HOST`: la IP publica de la VM.
   - `VM_USER`: `azureuser`.
   - `VM_SSH_KEY`: el contenido completo de `ci_deploy` (privada).
   - `VM_HOST_KEY`: la linea del paso 3.
6. **Puerto 22 en Azure:** los servidores de GitHub tienen IP variables, asi que la regla de SSH debe aceptar cualquier origen (la proteccion es la clave). Para revocar el acceso, borrar la linea de `authorized_keys`.
7. **La VM debe poder hacer `git fetch`:** si el repositorio es privado, guardar credenciales de solo lectura en la VM.
8. Borrar `ci_deploy` y `ci_deploy.pub` de la PC cuando ya esten cargadas.

## 10. HTTPS con Caddy (ADR-0017, TASK-079a)
Caddy (servicio `caddy` del compose, perfil `https`, configuracion en `deploy/caddy/Caddyfile`) termina TLS con
certificados de Let's Encrypt que pide y renueva solo, y los guarda en el volumen `caddy_datos`, asi que recrear el
contenedor no los vuelve a pedir.
- `api.apiglucotracker.com` reenvia a `backend:8000`.
- `chatbot.apiglucotracker.com` reenvia a `nlp_service:8001`.
- `/metrics` devuelve 404 en los dos hosts. Prometheus lo sigue leyendo por la red interna.
- El servicio de ML no pasa por Caddy.

**Cloudflare:** los registros A de `api` y `chatbot` apuntan a la IP publica de la VM con la nube **gris** (solo DNS,
sin proxy). Con la nube naranja, Let's Encrypt no llega a la VM y el certificado no se emite.

**Mientras 8000 y 8001 sigan abiertos:** se sigue aceptando HTTP plano por esos puertos (lo usa el APK `versionCode` 4),
`/metrics` es alcanzable por ahi y los limites por IP de ese trafico ven la IP de Docker, no la del cliente (RB-12).

Hazlo en este orden exacto.

### a. Antes del merge (en la VM)
```bash
cd ~/proyecto-taller-inteligentes
hostname -I                                   # esperar: ninguna direccion 10.250.250.x
ip route | grep -c '10\.250\.250\.' || true   # esperar: 0
grep -c '^COMPOSE_PROFILES=' backend/.env      # esperar: 0 (si da 1, revisar ese valor a mano sin imprimir el archivo)
echo 'COMPOSE_PROFILES=https' >> backend/.env
grep -c '^COMPOSE_PROFILES=https$' backend/.env   # esperar: 1
sudo ss -ltnp | grep -E ':(80|443) ' || echo libres   # esperar: libres (nada mas escucha en 80/443)
```
Si `hostname -I` o `ip route` muestran `10.250.250.x`, detente: hay que elegir otra subred (cambia el compose, el
Caddyfile no) antes del merge.

Si el monitoreo esta levantado, su `--env-file backend/.env` tambien activara el perfil: es lo esperado.

### b. Merge del PR (el CI despliega)
El CI ejecuta `docker compose --env-file backend/.env ... up -d --build --remove-orphans`. Con el perfil activo
arranca tambien `caddy`, que pide los dos certificados en los primeros segundos. La comprobacion del CI sigue
siendo `localhost:8000/health` y `localhost:8001/health`, asi que no depende de Caddy.

Logs de Caddy, sin datos sensibles: Caddy no registra accesos (no hay `log` en el Caddyfile), asi que no aparecen
IPs de clientes ni rutas. Para ver solo la emision y los errores:
```bash
docker compose --env-file backend/.env logs --no-log-prefix caddy 2>&1 \
  | grep -E 'certificate obtained|"level":"(warn|error)"' | tail -20
```
Que esperar: una linea `certificate obtained successfully` por cada host (`api.` y `chatbot.`).

Errores comunes:
| Sintoma en el log | Causa | Arreglo |
|---|---|---|
| `Timeout during connect (likely firewall problem)` | Puerto 80 cerrado en Azure (o en el firewall de la VM) | Abrir 80/TCP en el NSG; Caddy reintenta solo |
| `unauthorized` / `Invalid response from` con IPs que no son la VM | Registro en nube naranja (proxy de Cloudflare) o A apuntando a otra IP | Poner la nube gris; `dig +short api.apiglucotracker.com` debe dar la IP de la VM |
| `NXDOMAIN` / `no valid A records` | Registro DNS ausente o mal escrito | Crear el registro A en Cloudflare |
| `rateLimited` | Demasiados intentos fallidos o emisiones | Esperar (Caddy reintenta con espera; no borrar el volumen `caddy_datos`) |
| `address already in use` en 80 o 443 | Otro proceso en la VM usa el puerto | Detenerlo (`sudo ss -ltnp`) y `docker compose --env-file backend/.env up -d caddy` |

### c. Verificacion (desde la PC, PowerShell)
```powershell
curl.exe -sS https://api.apiglucotracker.com/health          # esperar: 200 y el JSON de salud, sin avisos de certificado
curl.exe -sS https://chatbot.apiglucotracker.com/health      # esperar: lo mismo
curl.exe -sS -o NUL -w "%{http_code} %{redirect_url}`n" http://api.apiglucotracker.com/health      # esperar: 308 https://api.apiglucotracker.com/health
curl.exe -sS -o NUL -w "%{http_code}`n" https://api.apiglucotracker.com/metrics       # esperar: 404
curl.exe -sS -o NUL -w "%{http_code}`n" https://chatbot.apiglucotracker.com/metrics   # esperar: 404
curl.exe -sS -o NUL -w "%{http_code}`n" http://IP_PUBLICA:8000/health                 # esperar: 200 (compatibilidad con el APK actual)
```
El certificado lo valida `curl.exe` por defecto: si no es valido, falla con un error de SSL. En el navegador, el
candado debe mostrar un certificado emitido por Let's Encrypt.

**IP real en los limites por IP (recuperacion de contrasena).** El paso 1 permite 5 solicitudes por IP cada 15 minutos.
La prueba usa correos inexistentes del dominio `.invalid`, asi que no se envia ningun correo y solo se escriben filas
anonimas de auditoria.
1. Desde la PC, repite 6 veces el paso 1 por HTTPS cambiando el correo (`n1@ejemplo.invalid` a `n6@ejemplo.invalid`):
   ```powershell
   1..6 | % { curl.exe -sS -o NUL -w "%{http_code}`n" -X POST https://api.apiglucotracker.com/api/password/solicitar-codigo -H "Content-Type: application/json" -d "{\"correo\":\"n$_@ejemplo.invalid\"}" }
   ```
   Esperar: cinco `200` y un `429`.
2. Enseguida, desde el telefono con datos moviles (otra IP), pide un codigo en la app nueva (o con el mismo `curl`):
   esperar `200`. Si tambien diera `429`, el backend no ve la IP real: revisa que `caddy` tenga `10.250.250.2`:
   ```bash
   docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}} {{end}}' $(docker compose ps -q caddy)
   ```
3. Opcional, con el rol administrador: en la pantalla de Auditoria, las llamadas que llegan por HTTPS muestran la IP
   publica del cliente (enmascarada) y no una `172.x` de Docker.

### d. App: variables de EAS y APK `versionCode` 5 (desde `mobile/`)
```powershell
npx eas env:update --environment preview --variable-name EXPO_PUBLIC_API_URL --value https://api.apiglucotracker.com --non-interactive
npx eas env:update --environment preview --variable-name EXPO_PUBLIC_NLP_URL --value https://chatbot.apiglucotracker.com --non-interactive
npx eas env:list --environment preview        # comprobar las dos URL (https, sin puerto)
npx eas build --platform android --profile preview
```
`mobile/app.json` ya trae `versionCode` 5 y no tiene `usesCleartextTraffic`, asi que el APK nuevo solo habla HTTPS.
Instalalo encima del anterior: la sesion guardada se conserva.

Pruebalo en la tablet y en el telefono:
- login de los tres roles;
- chatbot;
- registro de una toma y PDF;
- recuperacion de contrasena.

### e. Solo despues de probar el APK nuevo: cerrar 8000 y 8001
1. Comprobar que nadie usa ya el APK `versionCode` 4: ese APK deja de funcionar al cerrar los puertos.
2. En el portal de Azure, borra las reglas de entrada de 8000 y 8001 (deja 22, 80 y 443).
3. Comprobacion desde la PC: `curl.exe -m 5 http://IP_PUBLICA:8000/health` debe fallar por tiempo agotado. El CI
   sigue en verde, porque comprueba `localhost` dentro de la VM.
4. Segundo paso, en otra entrega (no ahora): publicar 8000 y 8001 solo en `127.0.0.1` en el compose
   (`"127.0.0.1:8000:8000"`). Asi quedan cerrados aunque se reabra una regla en Azure, y el CI sigue comprobando
   `localhost`.
Con el paso e terminado, RB-12 pasa a mitigado y TASK-002, 002a y 025a (HTTPS) se pueden cerrar.

