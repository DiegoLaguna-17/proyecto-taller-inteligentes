# 13. CI/CD con GitHub Actions

* **Estado:** Aceptado
* **Fecha de decisión:** 2026-12-04
* **Autores:** Equipo GlucoTracker

## Contexto y Problema
El backend ya corre en una máquina virtual de Azure con Docker Compose (ADR-0003, ADR-0010) y la app móvil se compila con EAS Build. Hasta ahora las pruebas se corrían a mano y el despliegue consistía en entrar por SSH, traer los cambios y reconstruir. Eso es lento y fácil de olvidar o de hacer con código sin probar. Se necesita que cada cambio en `main` se pruebe solo y, si pasa, llegue a Azure sin pasos manuales.

Es una demostración para la materia, no producción real ni público (ADR-0003).

## Alternativas Consideradas
1. **Seguir manual:** sin trabajo nuevo, pero depende de que alguien recuerde probar y desplegar.
2. **GitHub Actions con despliegue por SSH a la VM (elegida):** el repositorio ya está en GitHub, no hay servicios nuevos que mantener y reutiliza el Compose existente.
3. **Registro de imágenes (ACR) y despliegue por imagen:** más cercano a producción, pero añade un recurso de Azure con costo y más piezas para una demostración.

## Decisión Tomada
Un solo workflow, `.github/workflows/ci-cd.yml`:
* **CI** (en cada push y pull request a `main`): valida los dos archivos de Compose; ejecuta `backend_test`, `nlp_test` y `ml_test` (perfil `pruebas`, etapa `test` de cada Dockerfile, ADR-0010); y en `mobile/` corre `npm run typecheck` y `npm test`.
* **CD** (solo push a `main` o ejecución manual, y solo si el CI pasó): se conecta por SSH a la VM, hace `git merge --ff-only` del commit probado, `docker compose up -d --build` (suma el archivo de monitoreo si ya está levantado) y comprueba `GET /health` del backend y del NLP. Si no responden, el trabajo falla.
* **Secretos** (en el entorno `azure` de GitHub): `VM_HOST`, `VM_USER`, `VM_SSH_KEY` (clave dedicada al pipeline) y `VM_HOST_KEY` (huella de la VM, para no aceptar un servidor falso). Nada de esto va en el repositorio. El `backend/.env` real sigue viviendo solo en la VM.
* **Privacidad y modelo de ML:** el despliegue no toca `backend/.env` ni el volumen `ml_artefactos`, así que el modelo entrenado sobrevive a cada reconstrucción.
* **Fuera de alcance:** la compilación del APK (sigue con EAS, manual, porque su URL cambia pocas veces) y las correcciones de seguridad pendientes (RB-01 a RB-06).

## Consecuencias
* **Positivas:** ningún cambio llega a Azure sin pasar las pruebas; el despliegue es repetible y deja registro en la pestaña Actions.
* **Negativas / riesgos:** el puerto 22 de la VM debe aceptar conexiones desde los servidores de GitHub (IP variables), protegido solo por clave; la VM debe poder hacer `git fetch` del repositorio (público, o con credenciales guardadas en la VM); el despliegue reconstruye en la propia VM, con una breve interrupción de los servicios.
* **Mitigaciones:** clave SSH solo para el pipeline y revocable (se quita de `authorized_keys`); entorno `azure` con aprobación manual opcional; verificación de huella del servidor.
