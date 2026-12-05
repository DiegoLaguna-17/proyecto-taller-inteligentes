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
   - 8000 (backend) y 8001 (chatbot): TCP, cualquier origen.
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
Actualizar las variables de EAS con la IP publica (`http://IP:8000` y `http://IP:8001`), subir `versionCode`
en `mobile/app.json` y ejecutar `eas build --platform android --profile preview`.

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
