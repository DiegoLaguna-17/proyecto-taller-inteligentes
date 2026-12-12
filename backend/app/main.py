"""
GlucoTracker — Backend de negocio (FastAPI)
Monolito modular (ADR-0001). El modelo de ML (ADR-0008) y el chatbot (ADR-0006) son servicios
independientes: este backend no los incluye ni los importa.

Punto de entrada de la aplicación. Ver /requirements.md, /design.md y
/tasks.md en la raíz del proyecto antes de agregar cualquier lógica:
este proyecto sigue Spec Driven Development.

"""
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

# Routers portados del backend
from app.api import auth, medicos, pacientes, administradores, registro, general, pdf, password
from app.metricas import instalar_metricas
from app.core.auth_jwt import instalar_manejadores, verificar_configuracion
from app.core.config import verificar_forwarded


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # ADR-0014: con AUTH_REQUIRED=true y un JWT_SECRET inválido el backend no arranca; con false solo avisa
    verificar_configuracion()
    # ADR-0015: FORWARDED_ALLOW_IPS nunca "*" (se podría falsificar X-Forwarded-For y saltarse los límites por IP)
    verificar_forwarded()
    yield


app = FastAPI(
    lifespan=lifespan,
    title="GlucoTracker API",
    version="1.0.0",
    description="Backend de GlucoTracker: autenticación, médicos, pacientes, "
                "administradores, registros de glucosa, alertas y auditoría.",
)

# Configuración de CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:4200", "*"],
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization"],
)

# 401 y 403 de la autenticación (ADR-0014) con la forma {"error": ...}
instalar_manejadores(app)

# Endpoint de salud
@app.get("/health", tags=["sistema"])
def health_check():
    """Endpoint de salud — usado para verificar TASK-002/TASK-003."""
    return {"status": "ok", "service": "glucotracker-backend"}

# Métricas Prometheus en GET /metrics (ADR-0012); se apagan con METRICS_ENABLED=false
instalar_metricas(app)

# Registro de routers
app.include_router(auth.router)
app.include_router(medicos.router)
app.include_router(pacientes.router)
app.include_router(administradores.router)
app.include_router(registro.router)
app.include_router(general.router)
app.include_router(pdf.router)
app.include_router(password.router)  # recuperación de contraseña, pública (ADR-0015)
