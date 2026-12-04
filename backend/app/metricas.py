"""
Métricas Prometheus del servicio (ADR-0012, design.md § Observabilidad).

Expone `GET /metrics` en formato Prometheus. Reglas de privacidad (NFR-001):
- La etiqueta `ruta` es la PLANTILLA de la ruta (`/api/pacientes/{id}`), nunca la ruta real; una ruta que no existe
  se cuenta como `no_encontrada`. Así ningún identificador ni dato personal entra en las etiquetas.
- Ninguna etiqueta lleva valores de entrada, cuerpos de petición ni mensajes de error.
- `/health` y `/metrics` no se cuentan: el sondeo de disponibilidad ya mide `/health`.
Se apaga con METRICS_ENABLED=false (entonces `/metrics` responde 404).
"""
import os
import time

from fastapi import FastAPI, Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest

RUTAS_NO_MEDIDAS = frozenset({"/health", "/metrics"})
RUTA_DESCONOCIDA = "no_encontrada"
METODOS = frozenset({"GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"})

PETICIONES = Counter(
    "glucotracker_http_requests_total",
    "Peticiones HTTP atendidas, por método, plantilla de ruta y código de estado.",
    ["metodo", "ruta", "estado"],
)
DURACION = Histogram(
    "glucotracker_http_request_duration_seconds",
    "Duración de las peticiones HTTP, en segundos.",
    ["metodo", "ruta"],
    buckets=(0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 20.0, 30.0),
)


# --- Integración backend -> ML (ADR-0011): una cuenta por cálculo; el motivo y la causa son códigos fijos ---------
ML_CALCULOS = Counter(
    "glucotracker_ml_calculos_total",
    "Cálculos del riesgo de ML pedidos desde el registro del médico, por resultado (calculado o motivo de no cálculo).",
    ["resultado"],
)
ML_FALLOS = Counter(
    "glucotracker_ml_fallos_total",
    "Llamadas al servicio de ML que fallaron, por causa (nombre de la excepción o código HTTP).",
    ["causa"],
)


def contar_calculo_ml(resultado: str, causa=None) -> None:
    """Nunca lanza: medir no puede afectar el registro del médico."""
    try:
        ML_CALCULOS.labels(resultado or "calculado").inc()
        if causa:
            ML_FALLOS.labels(str(causa)).inc()
    except Exception:  # noqa: BLE001
        pass


def metricas_habilitadas() -> bool:
    return os.getenv("METRICS_ENABLED", "true").strip().lower() not in {"0", "false", "no", "off"}


def _plantilla_de_ruta(router, scope) -> str:
    """Plantilla de la ruta atendida (p. ej. `/api/pacientes/{id}`); nunca la ruta con valores reales."""
    plantilla = getattr(scope.get("route"), "path", None)
    if plantilla:
        return plantilla
    for candidata in router.routes:
        try:
            coincidencia, _ = candidata.matches(scope)
        except Exception:  # noqa: BLE001 - una ruta rara no debe romper la medición
            continue
        if getattr(coincidencia, "name", None) == "FULL":
            return getattr(candidata, "path", None) or RUTA_DESCONOCIDA
    return RUTA_DESCONOCIDA


class MetricasMiddleware:
    """Middleware ASGI puro: cuenta y cronometra cada petición HTTP sin leer su cuerpo."""

    def __init__(self, app, router):
        self.app = app
        self.router = router

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope.get("path") in RUTAS_NO_MEDIDAS:
            await self.app(scope, receive, send)
            return
        inicio = time.perf_counter()
        estado = 500

        async def enviar(mensaje):
            nonlocal estado
            if mensaje["type"] == "http.response.start":
                estado = mensaje["status"]
            await send(mensaje)

        try:
            await self.app(scope, receive, enviar)
        finally:
            try:
                metodo = scope.get("method", "GET")
                metodo = metodo if metodo in METODOS else "OTRO"
                ruta = _plantilla_de_ruta(self.router, scope)
                PETICIONES.labels(metodo, ruta, str(estado)).inc()
                DURACION.labels(metodo, ruta).observe(time.perf_counter() - inicio)
            except Exception:  # noqa: BLE001 - medir jamás puede romper una petición
                pass


def instalar_metricas(aplicacion: FastAPI) -> bool:
    """Añade el middleware y `GET /metrics`. Devuelve False si METRICS_ENABLED lo apaga."""
    if not metricas_habilitadas():
        return False
    aplicacion.add_middleware(MetricasMiddleware, router=aplicacion.router)

    @aplicacion.get("/metrics", include_in_schema=False)
    def metricas() -> Response:
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    return True
