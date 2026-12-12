"""
Recuperación de contraseña (REQ-009, ADR-0015, TASK-072): almacén en memoria de códigos y tokens de
restablecimiento, límites en ventana deslizante, política de la contraseña y eventos anónimos.

- Código de 6 dígitos (secrets) guardado como HMAC-SHA256 con una clave aleatoria por arranque; 5 minutos,
  5 intentos fallidos, uno activo por usuario, se consume al verificarse.
- Token de restablecimiento (secrets.token_urlsafe(32)) guardado como SHA-256; 5 minutos, un solo uso, 3 envíos.
- Todo vive en la memoria del proceso (un solo proceso uvicorn): reiniciar anula códigos y tokens (RB-09).

Nunca se registran el correo, el código, el token ni la contraseña.
"""
import hashlib
import hmac
import logging
import secrets
import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import Callable, Optional

import app.core.supabase as sb

logger = logging.getLogger(__name__)

VIGENCIA_SEGUNDOS = 300
MAX_INTENTOS_CODIGO = 5
MAX_ENVIOS_TOKEN = 3
VENTANA_15_MIN = 15 * 60
VENTANA_HORA = 60 * 60
ESPERA_ENTRE_SOLICITUDES = 60
MAX_SOLICITUDES_POR_CORREO = 3
MAX_SOLICITUDES_POR_IP = 5
MAX_VERIFICACIONES_POR_IP = 10

ROLES_VALIDOS = ("paciente", "medico", "administrador")
LONGITUD_MINIMA = 12
MAX_BYTES = 72  # bcrypt

MENSAJE_SOLICITUD = "Si el correo está registrado, te enviamos un código."
MENSAJE_INVALIDO = "Código incorrecto o vencido."
MENSAJE_CORREO_INVALIDO = "Escribe un correo válido."
MENSAJE_LIMITE = "Demasiados intentos. Espera un momento e intenta de nuevo."
MENSAJE_ACTUALIZADA = "Contraseña actualizada."
MENSAJE_ERROR = "Ocurrió un error. Intenta de nuevo más tarde."
REGLA_LONGITUD = "La contraseña debe tener al menos 12 caracteres."
REGLA_BYTES = "La contraseña es demasiado larga (máximo 72 bytes)."
REGLA_LETRA_NUMERO = "La contraseña debe incluir al menos una letra y un número."
REGLA_DISTINTA = "La contraseña nueva debe ser distinta de la actual."


class LimiteSuperado(Exception):
    def __init__(self, espera: float):
        super().__init__("límite superado")
        self.espera = max(1, int(espera + 0.999))


def validar_politica(contrasena) -> Optional[str]:
    """Primera regla incumplida (sin la de «distinta de la actual», que necesita el hash guardado), o None."""
    if not isinstance(contrasena, str) or len(contrasena) < LONGITUD_MINIMA:
        return REGLA_LONGITUD
    if len(contrasena.encode("utf-8")) > MAX_BYTES:
        return REGLA_BYTES
    if not any(c.isalpha() for c in contrasena) or not any(c.isdecimal() for c in contrasena):
        return REGLA_LETRA_NUMERO
    return None


@dataclass
class _Codigo:
    id_usuario: int
    huella: bytes
    expira: float
    intentos: int = 0


@dataclass
class _Token:
    id_usuario: int
    expira: float
    envios: int = 0


class AlmacenRecuperacion:
    """Estado en memoria protegido con un lock (la tarea en segundo plano corre en otro hilo)."""

    def __init__(self, reloj: Callable[[], float] = time.monotonic):
        self._reloj = reloj
        self._lock = threading.Lock()
        self._clave = secrets.token_bytes(32)  # por arranque; nunca se escribe ni se registra
        self._codigos: dict[str, _Codigo] = {}  # por correo (exacto, sin espacios al borde)
        self._tokens: dict[str, _Token] = {}  # por SHA-256 del token
        self._ventanas: dict[str, deque] = {}
        self._ultima_solicitud: dict[str, float] = {}
        self._envios: deque = deque()

    # ---- límites ----

    def _registrar(self, clave: str, limite: int, ventana: float, ahora: float) -> float:
        marcas = self._ventanas.setdefault(clave, deque())
        while marcas and ahora - marcas[0] >= ventana:
            marcas.popleft()
        if len(marcas) >= limite:
            return ventana - (ahora - marcas[0])
        marcas.append(ahora)
        return 0.0

    def comprobar_solicitud(self, correo_minusculas: str, ip: Optional[str], limite_ip: bool, max_por_hora: int) -> bool:
        """Paso 1. True = generar y enviar; False = dentro de la espera de 60 s (frase genérica sin enviar).
        Lanza LimiteSuperado (429) por IP, por el tope global o por correo."""
        with self._lock:
            ahora = self._reloj()
            if limite_ip and ip:
                espera = self._registrar(f"solicitud-ip:{ip}", MAX_SOLICITUDES_POR_IP, VENTANA_15_MIN, ahora)
                if espera:
                    raise LimiteSuperado(espera)
            while self._envios and ahora - self._envios[0] >= VENTANA_HORA:
                self._envios.popleft()
            if len(self._envios) >= max_por_hora:
                raise LimiteSuperado(VENTANA_HORA - (ahora - self._envios[0]))
            ultima = self._ultima_solicitud.get(correo_minusculas)
            if ultima is not None and ahora - ultima < ESPERA_ENTRE_SOLICITUDES:
                return False
            espera = self._registrar(f"solicitud-correo:{correo_minusculas}", MAX_SOLICITUDES_POR_CORREO, VENTANA_15_MIN, ahora)
            if espera:
                raise LimiteSuperado(espera)
            self._ultima_solicitud[correo_minusculas] = ahora
            return True

    def comprobar_verificacion(self, ip: Optional[str], limite_ip: bool) -> None:
        """Pasos 2 y 3: 10 cada 15 minutos por IP (contador compartido)."""
        if not (limite_ip and ip):
            return
        with self._lock:
            espera = self._registrar(f"verificacion-ip:{ip}", MAX_VERIFICACIONES_POR_IP, VENTANA_15_MIN, self._reloj())
        if espera:
            raise LimiteSuperado(espera)

    def registrar_envio(self) -> None:
        with self._lock:
            self._envios.append(self._reloj())

    # ---- códigos ----

    def _huella(self, id_usuario: Optional[int], codigo: str) -> bytes:
        return hmac.new(self._clave, f"{id_usuario}:{codigo}".encode(), hashlib.sha256).digest()

    def _anular_usuario(self, id_usuario: int) -> None:
        for correo in [c for c, v in self._codigos.items() if v.id_usuario == id_usuario]:
            del self._codigos[correo]
        for huella in [h for h, t in self._tokens.items() if t.id_usuario == id_usuario]:
            del self._tokens[huella]

    def anular_usuario(self, id_usuario: int) -> None:
        with self._lock:
            self._anular_usuario(id_usuario)

    def generar_codigo(self, correo: str, id_usuario: Optional[int]) -> Optional[str]:
        """Siempre genera y hashea un código (mismo trabajo exista o no la cuenta); solo lo guarda y lo devuelve
        si hay una cuenta válida. Anula el código y los tokens pendientes de ese usuario."""
        codigo = f"{secrets.randbelow(10**6):06d}"
        huella = self._huella(id_usuario, codigo)
        if id_usuario is None:
            return None
        with self._lock:
            self._anular_usuario(id_usuario)
            self._codigos[correo] = _Codigo(id_usuario, huella, self._reloj() + VIGENCIA_SEGUNDOS)
        return codigo

    def verificar_codigo(self, correo: str, codigo: str) -> Optional[str]:
        """Token de restablecimiento si el código es correcto (y lo consume); None en cualquier otro caso."""
        with self._lock:
            ahora = self._reloj()
            entrada = self._codigos.get(correo)
            if entrada is None:
                hmac.compare_digest(self._huella(None, codigo), self._huella(None, "000000"))  # mismo trabajo
                return None
            if ahora >= entrada.expira:
                del self._codigos[correo]
                return None
            if not hmac.compare_digest(self._huella(entrada.id_usuario, codigo), entrada.huella):
                entrada.intentos += 1
                if entrada.intentos >= MAX_INTENTOS_CODIGO:
                    del self._codigos[correo]
                return None
            self._anular_usuario(entrada.id_usuario)
            token = secrets.token_urlsafe(32)
            self._tokens[hashlib.sha256(token.encode()).hexdigest()] = _Token(entrada.id_usuario, ahora + VIGENCIA_SEGUNDOS)
            return token

    # ---- tokens de restablecimiento ----

    def usuario_del_token(self, token: str) -> Optional[int]:
        """id_usuario del token si sigue vigente (no lo consume)."""
        with self._lock:
            huella = hashlib.sha256(token.encode()).hexdigest()
            entrada = self._tokens.get(huella)
            if entrada is None:
                return None
            if self._reloj() >= entrada.expira:
                del self._tokens[huella]
                return None
            return entrada.id_usuario

    def fallo_de_politica(self, token: str) -> None:
        """La contraseña no cumplió la política: el token no se consume, pero a los 3 envíos se anula."""
        with self._lock:
            huella = hashlib.sha256(token.encode()).hexdigest()
            entrada = self._tokens.get(huella)
            if entrada is not None:
                entrada.envios += 1
                if entrada.envios >= MAX_ENVIOS_TOKEN:
                    del self._tokens[huella]

    def consumir_token(self, token: str) -> Optional[int]:
        """Consume el token de forma atómica (dos peticiones a la vez: solo una gana)."""
        with self._lock:
            entrada = self._tokens.pop(hashlib.sha256(token.encode()).hexdigest(), None)
            if entrada is None or self._reloj() >= entrada.expira:
                return None
            return entrada.id_usuario


almacen = AlmacenRecuperacion()


def obtener_almacen() -> AlmacenRecuperacion:
    return almacen


def registrar_evento(evento: str, exito: bool, codigo_http: int, endpoint: str, metodo: str = "POST") -> None:
    """Una línea de log y una fila anónima en auditoria_endpoints: solo el tipo de evento y el resultado.
    Sin correo, código, token, contraseña, ids ni IP."""
    logger.info("recuperacion evento=%s exito=%s codigo_http=%s", evento, exito, codigo_http)
    if not sb.supabase:
        return
    try:
        sb.supabase.from_("auditoria_endpoints").insert([{
            "id_usuario": None,
            "rol": "recuperacion",
            "id_rol": None,
            "endpoint": endpoint,
            "operacion": metodo,
            "exito": exito,
            "codigo_http": codigo_http,
            "ip_origen": None,
        }]).execute()
    except Exception as err:
        logger.warning("Auditoría de la recuperación sin registrar (%s).", type(err).__name__)
