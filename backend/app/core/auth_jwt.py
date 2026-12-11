"""
Token JWT de sesión para médicos y pacientes (ADR-0014, TASK-014a).

- HS256 firmado con JWT_SECRET (sin valor por defecto, al menos 32 caracteres).
- Claims: sub (id_usuario, texto), rol, id_rol (id del médico o del paciente), iat, exp y jti.
  Sin correo, nombre ni datos clínicos.
- El administrador no recibe token (RB-07).
- Con AUTH_REQUIRED=false y un secreto inválido, el backend arranca y no emite tokens; con AUTH_REQUIRED=true,
  no arranca (verificar_configuracion, llamada desde el lifespan de app/main.py).
- Protección de rutas (TASK-014b): dependencias de rol y verificadores de propiedad, abajo.

Nunca se registran el token ni el secreto.
"""
import logging
import uuid
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import jwt
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import app.core.supabase as sb
from app.core.config import Settings, settings

logger = logging.getLogger(__name__)

ALGORITMO = "HS256"
LONGITUD_MINIMA_SECRETO = 32
ROLES_CON_TOKEN = ("medico", "paciente")


class ConfiguracionAuthInvalida(RuntimeError):
    """Secreto JWT ausente o corto, o algoritmo distinto de HS256. El mensaje nunca incluye el valor."""


class TokenInvalido(Exception):
    """Token ausente, manipulado, vencido o con claims inválidos (sin detalle para el cliente)."""


def secreto_valido(cfg: Settings = settings) -> bool:
    return len(cfg.JWT_SECRET or "") >= LONGITUD_MINIMA_SECRETO and cfg.JWT_ALGORITHM == ALGORITMO


def verificar_configuracion(cfg: Settings = settings) -> None:
    """Al arrancar: con AUTH_REQUIRED=true exige un secreto válido; con false solo avisa."""
    if secreto_valido(cfg):
        return
    if cfg.AUTH_REQUIRED:
        raise ConfiguracionAuthInvalida(
            "AUTH_REQUIRED=true exige JWT_SECRET de al menos 32 caracteres y JWT_ALGORITHM=HS256: el backend no arranca."
        )
    logger.warning(
        "JWT_SECRET ausente o con menos de 32 caracteres (o JWT_ALGORITHM distinto de HS256): "
        "POST /api/verify-otp responde sin token."
    )


def _id_positivo(valor) -> int | None:
    if isinstance(valor, bool):
        return None
    try:
        n = int(valor)
    except (TypeError, ValueError):
        return None
    return n if n > 0 else None


def crear_token(id_usuario, rol: str, id_rol, cfg: Settings = settings) -> tuple[str, int]:
    """Devuelve (token, expires_in en segundos). Solo para los roles medico y paciente."""
    if rol not in ROLES_CON_TOKEN:
        raise ValueError("rol sin token")
    usuario, propio = _id_positivo(id_usuario), _id_positivo(id_rol)
    if usuario is None or propio is None:
        raise ValueError("ids inválidos")
    if not secreto_valido(cfg):
        raise ConfiguracionAuthInvalida("JWT_SECRET no válido: no se puede firmar el token.")
    expira_en = cfg.JWT_EXPIRE_MINUTES * 60
    ahora = datetime.now(timezone.utc)
    claims = {
        "sub": str(usuario),
        "rol": rol,
        "id_rol": propio,
        "iat": ahora,
        "exp": ahora + timedelta(seconds=expira_en),
        "jti": uuid.uuid4().hex,
    }
    return jwt.encode(claims, cfg.JWT_SECRET, algorithm=ALGORITMO), expira_en


def decodificar_token(token: str, cfg: Settings = settings) -> dict:
    """Verifica firma, algoritmo (solo HS256), exp y claims. Lanza TokenInvalido sin detalle."""
    if not token or not secreto_valido(cfg):
        raise TokenInvalido()
    try:
        claims = jwt.decode(
            token,
            cfg.JWT_SECRET,
            algorithms=[ALGORITMO],
            options={"require": ["sub", "rol", "id_rol", "iat", "exp", "jti"]},
        )
    except jwt.PyJWTError:
        raise TokenInvalido() from None
    if (
        claims.get("rol") not in ROLES_CON_TOKEN
        or not isinstance(claims.get("id_rol"), int)
        or _id_positivo(claims.get("id_rol")) is None
        or not isinstance(claims.get("sub"), str)
        or _id_positivo(claims["sub"]) is None
    ):
        raise TokenInvalido()
    return claims


def campos_de_sesion(id_usuario, rol: str, id_rol, cfg: Settings = settings) -> dict:
    """`{token, expires_in}` para la respuesta de verify-otp, o `{}` si no corresponde (administrador, secreto
    inválido o ids inválidos): en ese caso la respuesta queda exactamente como antes."""
    if rol not in ROLES_CON_TOKEN or not secreto_valido(cfg):
        return {}
    if _id_positivo(id_usuario) is None or _id_positivo(id_rol) is None:
        return {}
    token, expira_en = crear_token(id_usuario, rol, id_rol, cfg)
    return {"token": token, "expires_in": expira_en}


# ---- Protección de rutas (TASK-014b): matriz de design.md § Autenticación y autorización ----
# Con AUTH_REQUIRED=false todo deja pasar como antes (un token válido solo se usa para la auditoría).
# Con true: sin token o token inválido -> 401; otro rol, otro dueño o recurso inexistente -> 403.

MENSAJE_NO_AUTENTICADO = "Tu sesión no es válida o terminó. Inicia sesión de nuevo."
MENSAJE_SIN_PERMISO = "No tienes permiso para esta acción."

# Plantilla de la ruta en curso (p. ej. /api/pacientes/registros/{idPaciente}, sin ids) para el log de las
# comprobaciones de propiedad que fallan en la base. La fija la dependencia de rol (async: comparte el contexto).
_ruta_en_curso: ContextVar[str] = ContextVar("ruta_en_curso", default="desconocida")


def _fijar_ruta(request: Request) -> None:
    _ruta_en_curso.set(getattr(request.scope.get("route"), "path", None) or "desconocida")


@dataclass(frozen=True)
class Sesion:
    id_usuario: int
    rol: str
    id_rol: int


class NoAutenticado(Exception):
    """-> 401 con mensaje genérico."""


class SinPermiso(Exception):
    """-> 403 con mensaje genérico (no revela si el recurso existe)."""


def instalar_manejadores(aplicacion: FastAPI) -> None:
    """401 y 403 con la forma {"error": ...} que ya lee la app."""

    @aplicacion.exception_handler(NoAutenticado)
    async def _no_autenticado(_request: Request, _exc: NoAutenticado):
        return JSONResponse(
            status_code=401, content={"error": MENSAJE_NO_AUTENTICADO}, headers={"WWW-Authenticate": "Bearer"}
        )

    @aplicacion.exception_handler(SinPermiso)
    async def _sin_permiso(_request: Request, _exc: SinPermiso):
        return JSONResponse(status_code=403, content={"error": MENSAJE_SIN_PERMISO})


def _token_del_encabezado(request: Request) -> str | None:
    valor = request.headers.get("authorization") or ""
    esquema, _, token = valor.partition(" ")
    if esquema.lower() != "bearer" or not token.strip():
        return None
    return token.strip()


def sesion_opcional(request: Request) -> Sesion | None:
    """Sesión del token si es válido; None si falta o no vale. La deja en request.state para la auditoría."""
    sesion = None
    token = _token_del_encabezado(request)
    if token:
        try:
            claims = decodificar_token(token)
            sesion = Sesion(int(claims["sub"]), claims["rol"], claims["id_rol"])
        except TokenInvalido:
            sesion = None
    request.state.sesion = sesion
    return sesion


def requerir_rol(*roles: str):
    """Dependencia: exige token válido con uno de `roles` (solo con AUTH_REQUIRED=true)."""

    async def dependencia(request: Request) -> Sesion | None:
        _fijar_ruta(request)
        sesion = sesion_opcional(request)
        if not settings.AUTH_REQUIRED:
            return sesion
        if sesion is None:
            raise NoAutenticado()
        if sesion.rol not in roles:
            raise SinPermiso()
        return sesion

    return dependencia


solo_medico = requerir_rol("medico")
solo_paciente = requerir_rol("paciente")
requerir_medico_o_paciente = requerir_rol(*ROLES_CON_TOKEN)
usuario_actual = requerir_medico_o_paciente


def _exigiendo(sesion: Sesion | None) -> Sesion | None:
    """La sesión a comprobar, o None si no hay que comprobar nada (AUTH_REQUIRED=false)."""
    if not settings.AUTH_REQUIRED:
        return None
    if sesion is None:  # las dependencias ya lo impiden; defensa por si se llama sin ellas
        raise NoAutenticado()
    return sesion


def _fila(datos) -> dict:
    if isinstance(datos, list):
        datos = datos[0] if datos else None
    return datos if isinstance(datos, dict) else {}


def _consultar(tabla: str, columnas: str, campo: str, valor) -> dict:
    """Una fila por clave, o {} si no existe o la consulta falla (-> 403, sin revelar nada)."""
    try:
        res = sb.supabase.from_(tabla).select(columnas).eq(campo, valor).maybe_single().execute()
        return _fila(res.data if res is not None else None)
    except Exception as err:
        # Solo la clase de la excepción y la plantilla de la ruta: nunca el mensaje (puede llevar valores o ids)
        logger.warning(
            "Comprobación de propiedad sin respuesta de la base (%s) en %s: se responde 403.",
            type(err).__name__, _ruta_en_curso.get(),
        )
        return {}


def _medico_asignado(id_paciente: int) -> int | None:
    return _id_positivo(_consultar("paciente", "id_medico", "id_paciente", id_paciente).get("id_medico"))


def exigir_mismo_id_rol(sesion: Sesion | None, valor) -> None:
    """El id de la ruta o del cuerpo es el id propio del médico o del paciente."""
    s = _exigiendo(sesion)
    if s is not None and _id_positivo(valor) != s.id_rol:
        raise SinPermiso()


def exigir_mismo_usuario(sesion: Sesion | None, valor) -> None:
    """El id de la ruta es el id_usuario propio."""
    s = _exigiendo(sesion)
    if s is not None and _id_positivo(valor) != s.id_usuario:
        raise SinPermiso()


def exigir_paciente_accesible(sesion: Sesion | None, id_paciente) -> None:
    """Paciente: solo el suyo. Médico: solo pacientes con paciente.id_medico = su id_rol."""
    s = _exigiendo(sesion)
    if s is None:
        return
    paciente = _id_positivo(id_paciente)
    if paciente is None:
        raise SinPermiso()
    if s.rol == "paciente":
        if paciente != s.id_rol:
            raise SinPermiso()
    elif _medico_asignado(paciente) != s.id_rol:
        raise SinPermiso()


def exigir_registro_accesible(sesion: Sesion | None, id_registro, id_medico) -> None:
    """registrarAlerta: el registro es del paciente propio (paciente) o de uno asignado (médico), y el id_medico del
    cuerpo es el médico asignado a ese paciente."""
    s = _exigiendo(sesion)
    if s is None:
        return
    registro = _id_positivo(id_registro)
    paciente = _id_positivo(_consultar("registro_glucosa", "id_paciente", "id_registro", registro).get("id_paciente")) if registro else None
    if paciente is None:
        raise SinPermiso()
    asignado = _medico_asignado(paciente)
    if asignado is None or _id_positivo(id_medico) != asignado:
        raise SinPermiso()
    if (s.rol == "paciente" and paciente != s.id_rol) or (s.rol == "medico" and asignado != s.id_rol):
        raise SinPermiso()


def exigir_alerta_del_medico(sesion: Sesion | None, id_alerta) -> None:
    """responder/alerta: la alerta es de un paciente asignado al médico de la sesión."""
    s = _exigiendo(sesion)
    if s is None:
        return
    alerta = _id_positivo(id_alerta)
    registro = _id_positivo(_consultar("alertas", "id_registro", "id_alerta", alerta).get("id_registro")) if alerta else None
    paciente = _id_positivo(_consultar("registro_glucosa", "id_paciente", "id_registro", registro).get("id_paciente")) if registro else None
    if paciente is None or _medico_asignado(paciente) != s.id_rol:
        raise SinPermiso()


def exigir_cambio_de_contrasena(request: Request, id_usuario) -> None:
    """PUT /usuario/{id}/password: si el usuario es médico o paciente, exige su propio token. Si es administrador
    o no existe, sin cambio (RB-07): responde lo de siempre."""
    if not settings.AUTH_REQUIRED:
        sesion_opcional(request)
        return
    _fijar_ruta(request)
    rol = _consultar("usuario", "rol", "id_usuario", _id_positivo(id_usuario)).get("rol") if _id_positivo(id_usuario) else None
    if rol not in ROLES_CON_TOKEN:
        return
    sesion = sesion_opcional(request)
    if sesion is None:
        raise NoAutenticado()
    if sesion.id_usuario != _id_positivo(id_usuario):
        raise SinPermiso()
