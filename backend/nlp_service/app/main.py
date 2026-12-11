"""
GlucoTracker — Servicio NLP (chatbot educativo).

Servicio FastAPI independiente del backend principal (ADR-0006): tiene su
propia configuración y dependencias y no importa nada de él. Ver
design.md § Servicio NLP (chatbot) Design antes de agregar lógica.

Se ejecuta desde backend/nlp_service/:
    uvicorn app.main:app --env-file .env --port 8001
"""
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api import chatbot
from app.auth import verificar_configuracion
from app.config import load_settings
from app.errors import ConfiguracionInvalida
from app.metricas import instalar_metricas


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # ADR-0014: con CHATBOT_REQUIRE_AUTH=true y un JWT_SECRET inválido el servicio no arranca; con false solo avisa.
    # Una variable con valor inválido no impide arrancar: cada consulta responde 503 (comportamiento previo).
    try:
        settings = load_settings()
    except ConfiguracionInvalida:
        settings = None
    if settings is not None:
        verificar_configuracion(settings)
    yield


app = FastAPI(
    lifespan=lifespan,
    title="GlucoTracker NLP Service",
    version="0.1.0",
    description="Chatbot educativo sobre diabetes tipo 2 (REQ-006).",
)


# Métricas Prometheus en GET /metrics (ADR-0012); se apagan con METRICS_ENABLED=false
instalar_metricas(app)


@app.get("/health")
def health_check():
    """Endpoint de salud — usado por el monitoreo de uptime (TASK-026a)."""
    return {"status": "ok", "service": "glucotracker-nlp"}


# POST /api/chatbot/consulta y manejadores de error genéricos (TASK-018).
chatbot.registrar(app)
