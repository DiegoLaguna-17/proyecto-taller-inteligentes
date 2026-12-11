"""
Dependencia de autenticación del servicio NLP (D3, ADR-0006, ADR-0014, TASK-014d).

Verifica localmente el JWT de sesión que emite el backend, sin llamarlo ni
importar su código: HS256 exacto con JWT_SECRET (el mismo valor que el de
backend/.env, al menos 32 caracteres), exp obligatorio y rol medico o
paciente. Rechaza "none", tokens manipulados, vencidos o firmados con otro
secreto.

- CHATBOT_REQUIRE_AUTH=false (por defecto): deja pasar sin token.
- CHATBOT_REQUIRE_AUTH=true: exige un token válido (401) y el servicio no
  arranca sin un JWT_SECRET válido (verificar_configuracion, en el lifespan).

Devuelve el id de usuario (`sub`) del token cuando es válido, para que el
límite de tasa sea por usuario. Nunca registra el token ni el texto de la
consulta.
"""
import logging
from typing import Optional

import jwt
from fastapi import Depends, HTTPException, Request, status

from app.config import Settings, obtener_settings

logger = logging.getLogger(__name__)

ALGORITMO = "HS256"
LONGITUD_MINIMA_SECRETO = 32
ROLES_ACEPTADOS = ("medico", "paciente")
CLAIMS_OBLIGATORIOS = ["sub", "rol", "id_rol", "iat", "exp", "jti"]

MENSAJE_NO_AUTENTICADO = "Tu sesión no es válida o terminó. Inicia sesión de nuevo."


class ConfiguracionAuthInvalida(RuntimeError):
    """JWT_SECRET ausente o corto con CHATBOT_REQUIRE_AUTH=true. El mensaje nunca incluye el valor."""


def secreto_valido(settings: Settings) -> bool:
    return len(settings.jwt_secret or "") >= LONGITUD_MINIMA_SECRETO


def verificar_configuracion(settings: Settings) -> None:
    """Al arrancar: con CHATBOT_REQUIRE_AUTH=true exige un JWT_SECRET válido; con false solo avisa."""
    if secreto_valido(settings):
        return
    if settings.chatbot_require_auth:
        raise ConfiguracionAuthInvalida(
            "CHATBOT_REQUIRE_AUTH=true exige JWT_SECRET de al menos 32 caracteres: el servicio no arranca."
        )
    logger.warning(
        "JWT_SECRET ausente o con menos de 32 caracteres: no se verifican tokens "
        "(el límite de tasa es por IP)."
    )


def _es_id(valor) -> bool:
    return isinstance(valor, int) and not isinstance(valor, bool) and valor > 0


def usuario_del_token(token: str, settings: Settings) -> Optional[str]:
    """`sub` del token si es válido; None en cualquier otro caso (sin detalle)."""
    if not token or not secreto_valido(settings):
        return None
    try:
        claims = jwt.decode(
            token, settings.jwt_secret, algorithms=[ALGORITMO], options={"require": CLAIMS_OBLIGATORIOS}
        )
    except jwt.PyJWTError:
        return None
    sub = claims.get("sub")
    if (
        claims.get("rol") not in ROLES_ACEPTADOS
        or not _es_id(claims.get("id_rol"))
        or not isinstance(sub, str)
        or not sub.isdigit()
        or int(sub) <= 0
    ):
        return None
    return sub


def _token_del_encabezado(request: Request) -> Optional[str]:
    esquema, _, token = (request.headers.get("authorization") or "").partition(" ")
    if esquema.lower() != "bearer" or not token.strip():
        return None
    return token.strip()


def requerir_autenticacion(request: Request, settings: Settings = Depends(obtener_settings)) -> Optional[str]:
    token = _token_del_encabezado(request)
    usuario = usuario_del_token(token, settings) if token else None
    if not settings.chatbot_require_auth:
        return usuario
    if usuario is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=MENSAJE_NO_AUTENTICADO,
            headers={"WWW-Authenticate": "Bearer"},
        )
    return usuario
