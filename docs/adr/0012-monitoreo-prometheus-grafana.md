# 12. Monitoreo con Prometheus y Grafana

* **Estado:** Aceptado
* **Fecha de decisión:** 2026-11-28
* **Autores:** Equipo GlucoTracker (propuesta y aprobada en la fase de monitoreo)

## Contexto y Problema
NFR-002 exige un uptime del 95 % y las tareas TASK-026, TASK-026a y TASK-026b piden monitoreo propio de cada servicio, con alertas independientes. Hoy los tres servicios (backend de negocio, NLP y ML) tienen `GET /health`, pero nadie los consulta ni se ve cómo se comportan (peticiones, errores, latencia, estado del modelo de ML, fallos del proveedor LLM). El ML, además, no publica ningún puerto (ADR-0008) y una caída suya pasaría inadvertida en el flujo del backend.

El despliegue previsto es una demostración en Azure para la exposición de la materia: no es producción real ni recibe público (ADR-0003). El monitoreo debe correr con Docker Compose, igual que el resto (ADR-0010), y no puede romper las reglas de privacidad del proyecto (NFR-001: ni datos clínicos ni datos personales fuera de donde corresponde).

## Alternativas Consideradas
1. **Azure Monitor / Application Insights:**
   * Pros: ya está en Azure y es lo que menciona NFR-002.
   * Contras: no se puede probar en local, depende de la cuenta de Azure y no enseña la instrumentación que pide el Taller.
2. **Solo sondeos de `/health` con un servicio externo de uptime:**
   * Pros: casi nada que mantener.
   * Contras: no ve el ML (red interna), no mide errores ni latencia y no muestra el estado del modelo.
3. **Prometheus + Grafana con Docker Compose (elegida):**
   * Pros: estándar abierto, se levanta en local y en una máquina virtual de Azure con el mismo archivo, dashboards y alertas como código, y alcanza al ML desde dentro de la red interna.
   * Contras: dos o tres contenedores más y una dependencia nueva (`prometheus-client`) en cada servicio.

## Decisión Tomada
Se elige la **alternativa 3**, en un archivo aparte (`docker-compose.monitoring.yml`) que se suma al compose principal sin cambiarlo.
* **Instrumentación:** cada servicio expone `GET /metrics` con `prometheus-client` (versión fijada). Un middleware ASGI propio por servicio cuenta y cronometra las peticiones; no se comparte código entre servicios (ADR-0006, ADR-0008). Se apaga con `METRICS_ENABLED=false`.
* **Privacidad (NFR-001):** la etiqueta `ruta` es la plantilla de la ruta (`/api/pacientes/{id}`), nunca la ruta real; las rutas inexistentes se agrupan como `no_encontrada`. Ninguna etiqueta lleva valores de entrada, cuerpos, textos de consulta, mensajes de error ni datos clínicos. `/health` y `/metrics` no se cuentan.
* **Métricas propias:** ML (`modelo_cargado` y predicciones por resultado), NLP (consultas por resultado) y backend (cálculos de riesgo y fallos de la llamada al ML por causa). Todas con etiquetas de valores fijos.
* **Disponibilidad:** un *blackbox exporter* sondea `GET /health` de los tres servicios y, en el ML, exige además `"modelo_cargado": true`. Esto cubre TASK-026, 026a y 026b.
* **Red:** Prometheus y el blackbox se unen a `publica` y a `red_ml` (interna) para alcanzar al ML por su nombre; el ML sigue sin puertos publicados ni salida a Internet. Prometheus se publica solo en `127.0.0.1`. Grafana usa una red `monitoreo` aparte.
* **Todo como código:** `monitoring/` contiene la configuración de Prometheus, las reglas de alerta, el blackbox y la provisión de Grafana (fuente de datos y dos dashboards: Disponibilidad y Servicios).
* **Secretos:** la contraseña de Grafana va en `backend/.env`, donde vive todo el `.env` del proyecto, y se pasa a Compose con `--env-file backend/.env` (obligatoria; Compose falla si falta) y nunca se versiona.
* **Alertas sin Alertmanager:** las reglas se ven en Prometheus y en un panel de Grafana. No hay notificaciones por correo ni mensajería: para la exposición basta con que pasen a FIRING.
* **Sin cAdvisor:** las métricas de CPU y memoria por contenedor suelen fallar en Docker Desktop para Windows; se usan las del propio proceso de cada servicio.

## Consecuencias
* **Positivas:**
  * Disponibilidad, errores, latencia y estado del modelo visibles en un tablero, con alertas de caída independientes por servicio.
  * El mismo `docker-compose.monitoring.yml` sirve en local y en una máquina virtual de Azure.
  * El arranque normal (`docker compose up`) no cambia.
* **Negativas / Riesgos asumidos:**
  * `/metrics` queda en los mismos puertos que ya se publican (8000 y 8001). Es información operativa sin datos personales, pero en Azure conviene bloquear esa ruta en el ingreso. Queda como pendiente del despliegue, no como arreglo de seguridad de esta fase.
  * Sin Alertmanager nadie recibe un aviso si no mira el tablero.
  * El modelo de ML se mide solo si está cargado; la API sigue sin distinguir el modelo real del de demostración (ADR-0009).
  * Prometheus y Grafana guardan sus datos en volúmenes: `docker compose down -v` los borra.
