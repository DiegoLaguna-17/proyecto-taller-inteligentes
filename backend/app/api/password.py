"""
Recuperación de contraseña (REQ-009, ADR-0015, TASK-072): tres endpoints PÚBLICOS (sin JWT).

1. POST /api/password/solicitar-codigo {correo}: siempre la misma respuesta; la búsqueda y el envío van en una
   tarea en segundo plano.
2. POST /api/password/verificar-codigo {correo, codigo}: consume el código y devuelve un token de restablecimiento.
3. POST /api/password/restablecer {token_restablecimiento, contrasena_nueva}: cambia la contraseña del usuario del
   token (nunca de un id enviado por el cliente).

El cuerpo se lee a mano: un cuerpo que no es JSON responde el 400 del paso, nunca el 422 de FastAPI (repetiría lo
enviado). Nada de correo, código, token ni contraseña en logs, auditoría ni errores. No usa registrar_auditoria.
"""
import asyncio
import logging
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Request
from fastapi.responses import JSONResponse

import app.core.supabase as sb
from app.core.config import settings
from app.core.security import hash_password, verify_password
from app.services import reset_service as rs
from app.services.email_service import EmailService, get_reset_aviso_template, get_reset_template

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/password", tags=["password"])

RUTA_SOLICITAR = "/api/password/solicitar-codigo"
RUTA_VERIFICAR = "/api/password/verificar-codigo"
RUTA_RESTABLECER = "/api/password/restablecer"


def _apagado() -> Optional[JSONResponse]:
    # Igual que una ruta inexistente
    return None if settings.PASSWORD_RESET_ENABLED else JSONResponse(status_code=404, content={"detail": "Not Found"})


def _error(estado: int, mensaje: str, **cabeceras) -> JSONResponse:
    return JSONResponse(status_code=estado, content={"error": mensaje}, headers=cabeceras or None)


def _limite(err: rs.LimiteSuperado, ruta: str) -> JSONResponse:
    rs.registrar_evento("limite_superado", False, 429, ruta)
    return _error(429, rs.MENSAJE_LIMITE, **{"Retry-After": str(err.espera)})


async def _cuerpo(request: Request) -> dict:
    try:
        datos = await request.json()
    except Exception:
        return {}
    return datos if isinstance(datos, dict) else {}


def _ip(request: Request) -> Optional[str]:
    return request.client.host if request.client else None


def _texto(valor) -> Optional[str]:
    return valor.strip() if isinstance(valor, str) else None


# ---- trabajo en segundo plano (FastAPI ejecuta estas funciones síncronas en su grupo de hilos) ----

def _cuenta_valida(correo: str) -> Optional[int]:
    """id_usuario si el correo (exacto, como en el login) es de un paciente, médico o administrador activo."""
    try:
        res = sb.supabase.from_("usuario").select("id_usuario, rol, estado").eq("correo", correo).maybe_single().execute()
        fila = res.data if res is not None else None
    except Exception as err:
        logger.warning("Búsqueda de la cuenta de recuperación fallida (%s).", type(err).__name__)
        return None
    if not isinstance(fila, dict) or fila.get("rol") not in rs.ROLES_VALIDOS or fila.get("estado") is not True:
        return None
    id_usuario = fila.get("id_usuario")
    return id_usuario if isinstance(id_usuario, int) else None


def _enviar(destino: str, plantilla: dict) -> None:
    try:
        asyncio.run(EmailService.send_email(destino, plantilla["subject"], plantilla["html"]))
    except Exception as err:
        logger.warning("Correo de recuperación sin enviar (%s).", type(err).__name__)


def procesar_solicitud(correo: str) -> None:
    almacen = rs.obtener_almacen()
    id_usuario = _cuenta_valida(correo)
    codigo = almacen.generar_codigo(correo, id_usuario)  # mismo trabajo exista o no; solo se guarda si existe
    if codigo is None:
        return
    almacen.registrar_envio()
    _enviar(correo, get_reset_template({"codigo": codigo}))


def enviar_aviso(id_usuario: int) -> None:
    try:
        res = sb.supabase.from_("usuario").select("correo").eq("id_usuario", id_usuario).maybe_single().execute()
        correo = (res.data or {}).get("correo") if res is not None else None
    except Exception as err:
        logger.warning("Aviso de contraseña cambiada sin enviar (%s).", type(err).__name__)
        return
    if isinstance(correo, str) and correo:
        rs.obtener_almacen().registrar_envio()
        _enviar(correo, get_reset_aviso_template())


# ---- endpoints ----

@router.post("/solicitar-codigo")
async def solicitar_codigo(request: Request, tareas: BackgroundTasks):
    apagado = _apagado()
    if apagado:
        return apagado
    correo = _texto((await _cuerpo(request)).get("correo"))
    if not correo or len(correo) > 254:
        return _error(400, rs.MENSAJE_CORREO_INVALIDO)
    try:
        enviar = rs.obtener_almacen().comprobar_solicitud(
            correo.lower(), _ip(request), settings.PASSWORD_RESET_LIMITE_IP, settings.PASSWORD_RESET_MAX_CORREOS_HORA
        )
    except rs.LimiteSuperado as err:
        return _limite(err, RUTA_SOLICITAR)
    if enviar:
        tareas.add_task(procesar_solicitud, correo)
    rs.registrar_evento("codigo_solicitado", True, 200, RUTA_SOLICITAR)
    return {"mensaje": rs.MENSAJE_SOLICITUD}


@router.post("/verificar-codigo")
async def verificar_codigo(request: Request):
    apagado = _apagado()
    if apagado:
        return apagado
    almacen = rs.obtener_almacen()
    try:
        almacen.comprobar_verificacion(_ip(request), settings.PASSWORD_RESET_LIMITE_IP)
    except rs.LimiteSuperado as err:
        return _limite(err, RUTA_VERIFICAR)
    cuerpo = await _cuerpo(request)
    correo, codigo = _texto(cuerpo.get("correo")), _texto(cuerpo.get("codigo"))
    token = None
    if correo and codigo and len(codigo) == 6 and codigo.isdigit() and codigo.isascii():
        token = almacen.verificar_codigo(correo, codigo)
    if token is None:
        rs.registrar_evento("verificacion_fallida", False, 400, RUTA_VERIFICAR)
        return _error(400, rs.MENSAJE_INVALIDO)
    rs.registrar_evento("verificacion_correcta", True, 200, RUTA_VERIFICAR)
    return {"token_restablecimiento": token, "expira_en": rs.VIGENCIA_SEGUNDOS}


@router.post("/restablecer")
async def restablecer(request: Request, tareas: BackgroundTasks):
    apagado = _apagado()
    if apagado:
        return apagado
    almacen = rs.obtener_almacen()
    try:
        almacen.comprobar_verificacion(_ip(request), settings.PASSWORD_RESET_LIMITE_IP)
    except rs.LimiteSuperado as err:
        return _limite(err, RUTA_RESTABLECER)
    cuerpo = await _cuerpo(request)
    token, contrasena = cuerpo.get("token_restablecimiento"), cuerpo.get("contrasena_nueva")
    id_usuario = almacen.usuario_del_token(token) if isinstance(token, str) and token else None
    if id_usuario is None:
        rs.registrar_evento("verificacion_fallida", False, 400, RUTA_RESTABLECER)
        return _error(400, rs.MENSAJE_INVALIDO)
    try:
        regla = rs.validar_politica(contrasena)
        if regla is None:
            res = sb.supabase.from_("usuario").select("contrasena").eq("id_usuario", id_usuario).maybe_single().execute()
            guardada = ((res.data or {}).get("contrasena") if res is not None else None) or ""
            # verify_password devuelve False ante un valor que no es un hash bcrypt válido (RB-11): no coincide
            if verify_password(contrasena, guardada):
                regla = rs.REGLA_DISTINTA
        if regla is not None:
            almacen.fallo_de_politica(token)
            rs.registrar_evento("contrasena_restablecida", False, 400, RUTA_RESTABLECER)
            return _error(400, regla)
        if almacen.consumir_token(token) is None:
            rs.registrar_evento("verificacion_fallida", False, 400, RUTA_RESTABLECER)
            return _error(400, rs.MENSAJE_INVALIDO)
        sb.supabase.from_("usuario").update({"contrasena": hash_password(contrasena)}).eq("id_usuario", id_usuario).execute()
    except Exception as err:
        logger.warning("Restablecimiento de contraseña fallido (%s).", type(err).__name__)
        rs.registrar_evento("contrasena_restablecida", False, 500, RUTA_RESTABLECER)
        return _error(500, rs.MENSAJE_ERROR)
    almacen.anular_usuario(id_usuario)
    tareas.add_task(enviar_aviso, id_usuario)
    rs.registrar_evento("contrasena_restablecida", True, 200, RUTA_RESTABLECER)
    return {"mensaje": rs.MENSAJE_ACTUALIZADA}
