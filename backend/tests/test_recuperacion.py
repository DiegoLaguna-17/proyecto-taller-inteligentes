"""
Recuperación de contraseña (REQ-009, ADR-0015, TASK-072), con Supabase y el correo simulados y un reloj falso.

Correos, códigos y contraseñas de abajo son solo de prueba. Ninguna aserción imprime sus valores.
"""
import logging
import re
import smtplib

import pytest

from app.core.config import settings, verificar_forwarded
from app.core.security import hash_password, verify_password
from app.services import email_service
from app.services import reset_service as rs
from tests.conftest import MockMutationBuilder, MockQueryBuilder

SOLICITAR = "/api/password/solicitar-codigo"
VERIFICAR = "/api/password/verificar-codigo"
RESTABLECER = "/api/password/restablecer"
CORREO = "usuaria.prueba@ejemplo.test"
ACTUAL = "ClaveActual2026"
NUEVA = "NuevaClave2027x"
GENERICA = {"mensaje": rs.MENSAJE_SOLICITUD}


class Reloj:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    def avanzar(self, segundos):
        self.t += segundos


class TablaUsuario(MockQueryBuilder):
    """usuario: la misma fila para toda consulta; guarda lo que se actualiza."""

    def __init__(self, fila):
        super().__init__(data=fila)
        self.actualizaciones = []

    def update(self, datos, *args, **kwargs):
        self.actualizaciones.append(datos)
        if isinstance(self._data, dict):
            self._data = {**self._data, **datos}
        return MockMutationBuilder([self._data] if self._data else [])


class TablaAuditoria(MockQueryBuilder):
    def __init__(self):
        super().__init__(data=[])
        self.filas = []

    def insert(self, filas, *args, **kwargs):
        self.filas.extend(filas)
        return MockMutationBuilder([])


@pytest.fixture
def reloj(monkeypatch):
    r = Reloj()
    monkeypatch.setattr(rs, "almacen", rs.AlmacenRecuperacion(reloj=r))
    monkeypatch.setattr(settings, "PASSWORD_RESET_ENABLED", True)
    monkeypatch.setattr(settings, "PASSWORD_RESET_MAX_CORREOS_HORA", 30)
    monkeypatch.setattr(settings, "PASSWORD_RESET_LIMITE_IP", True)
    return r


@pytest.fixture
def correos(client, monkeypatch):
    """Correos enviados (destino, asunto, html), solo en memoria."""
    enviados = []

    async def falso(cls, to, subject, html):
        enviados.append((to, subject, html))
        return True

    monkeypatch.setattr(email_service.EmailService, "send_email", classmethod(falso))
    return enviados


def _usuario(mock_supabase, rol="paciente", estado=True, contrasena=None, existe=True):
    fila = {"id_usuario": 15, "rol": rol, "estado": estado, "correo": CORREO,
            "contrasena": contrasena if contrasena is not None else hash_password(ACTUAL)} if existe else None
    tabla = TablaUsuario(fila)
    mock_supabase.set_table_mock("usuario", tabla)
    return tabla


def _auditoria(mock_supabase):
    tabla = TablaAuditoria()
    mock_supabase.set_table_mock("auditoria_endpoints", tabla)
    return tabla


def _codigo_del_correo(correos):
    return re.search(r"<h2>(\d{6})</h2>", correos[-1][2]).group(1)


def _pedir_y_verificar(client, correos):
    assert client.post(SOLICITAR, json={"correo": CORREO}).json() == GENERICA
    resp = client.post(VERIFICAR, json={"correo": CORREO, "codigo": _codigo_del_correo(correos)})
    assert resp.status_code == 200
    return resp.json()["token_restablecimiento"]


def _es_invalido(resp):
    return resp.status_code == 400 and resp.json() == {"error": rs.MENSAJE_INVALIDO}


def _otro_codigo(codigo):
    return f"{(int(codigo) + 1) % 10**6:06d}"


# ---- flujo completo ----

@pytest.mark.parametrize("rol", ["paciente", "medico", "administrador"])
def test_flujo_completo_para_los_tres_roles(client, mock_supabase, correos, reloj, rol):
    tabla = _usuario(mock_supabase, rol=rol)
    token = _pedir_y_verificar(client, correos)
    resp = client.post(RESTABLECER, json={"token_restablecimiento": token, "contrasena_nueva": NUEVA})
    assert resp.status_code == 200 and resp.json() == {"mensaje": rs.MENSAJE_ACTUALIZADA}
    nuevo_hash = tabla.actualizaciones[-1]["contrasena"]
    assert nuevo_hash.startswith("$2") and verify_password(NUEVA, nuevo_hash) and not verify_password(ACTUAL, nuevo_hash)
    assert correos[-1][1] == "Tu contraseña fue cambiada"
    assert NUEVA not in correos[-1][2] and _codigo_del_correo(correos[:1]) not in correos[-1][2]


def test_la_respuesta_del_paso_2_trae_token_y_vencimiento(client, mock_supabase, correos, reloj):
    _usuario(mock_supabase)
    client.post(SOLICITAR, json={"correo": CORREO})
    datos = client.post(VERIFICAR, json={"correo": CORREO, "codigo": _codigo_del_correo(correos)}).json()
    assert set(datos) == {"token_restablecimiento", "expira_en"} and datos["expira_en"] == 300
    assert len(datos["token_restablecimiento"]) >= 40


def test_el_correo_lleva_el_codigo_y_la_vigencia(client, mock_supabase, correos, reloj):
    _usuario(mock_supabase)
    client.post(SOLICITAR, json={"correo": "  " + CORREO + "  "})  # espacios al borde, como el login
    destino, asunto, html = correos[0]
    assert destino == CORREO and "restablecer" in asunto
    assert re.search(r"<h2>\d{6}</h2>", html) and "5 minutos" in html and "ignora este correo" in html


# ---- anti-enumeración ----

@pytest.mark.parametrize("cuenta", [
    {"existe": False}, {"rol": "soporte"}, {"rol": "medico_supervisor"}, {"rol": "pendiente"}, {"estado": False},
])
def test_paso_1_identico_con_cuentas_invalidas_y_sin_enviar(client, mock_supabase, correos, reloj, cuenta):
    _usuario(mock_supabase)
    valida = client.post(SOLICITAR, json={"correo": CORREO})
    reloj.avanzar(61)
    _usuario(mock_supabase, **cuenta)
    invalida = client.post(SOLICITAR, json={"correo": "otra." + CORREO})
    assert (valida.status_code, valida.json()) == (invalida.status_code, invalida.json()) == (200, GENERICA)
    assert len(correos) == 1  # solo la cuenta válida recibió correo


def test_paso_2_identico_para_correo_inexistente_codigo_mal_y_vencido(client, mock_supabase, correos, reloj):
    _usuario(mock_supabase)
    client.post(SOLICITAR, json={"correo": CORREO})
    codigo = _codigo_del_correo(correos)
    respuestas = [
        client.post(VERIFICAR, json={"correo": "nadie@ejemplo.test", "codigo": codigo}),
        client.post(VERIFICAR, json={"correo": CORREO, "codigo": _otro_codigo(codigo)}),
        client.post(VERIFICAR, json={"correo": CORREO, "codigo": "12ab56"}),
        client.post(VERIFICAR, json={"correo": CORREO}),
        client.post(VERIFICAR, content=b"no es json", headers={"content-type": "application/json"}),
    ]
    reloj.avanzar(301)
    respuestas.append(client.post(VERIFICAR, json={"correo": CORREO, "codigo": codigo}))
    assert all(_es_invalido(r) for r in respuestas)


def test_el_correo_se_compara_exacto_como_en_el_login(client, mock_supabase, correos, reloj):
    _usuario(mock_supabase)
    client.post(SOLICITAR, json={"correo": CORREO})
    assert _es_invalido(client.post(VERIFICAR, json={"correo": CORREO.upper(), "codigo": _codigo_del_correo(correos)}))


# ---- código ----

def test_codigo_vencido_a_los_5_minutos(client, mock_supabase, correos, reloj):
    _usuario(mock_supabase)
    client.post(SOLICITAR, json={"correo": CORREO})
    reloj.avanzar(300)
    assert _es_invalido(client.post(VERIFICAR, json={"correo": CORREO, "codigo": _codigo_del_correo(correos)}))


def test_codigo_no_sirve_dos_veces(client, mock_supabase, correos, reloj):
    _usuario(mock_supabase)
    client.post(SOLICITAR, json={"correo": CORREO})
    codigo = _codigo_del_correo(correos)
    assert client.post(VERIFICAR, json={"correo": CORREO, "codigo": codigo}).status_code == 200
    assert _es_invalido(client.post(VERIFICAR, json={"correo": CORREO, "codigo": codigo}))


def test_codigo_agotado_tras_5_intentos_fallidos(client, mock_supabase, correos, reloj):
    _usuario(mock_supabase)
    client.post(SOLICITAR, json={"correo": CORREO})
    codigo = _codigo_del_correo(correos)
    for _ in range(5):
        assert _es_invalido(client.post(VERIFICAR, json={"correo": CORREO, "codigo": _otro_codigo(codigo)}))
    assert _es_invalido(client.post(VERIFICAR, json={"correo": CORREO, "codigo": codigo}))


def test_4_fallos_no_agotan_el_codigo(client, mock_supabase, correos, reloj):
    _usuario(mock_supabase)
    client.post(SOLICITAR, json={"correo": CORREO})
    codigo = _codigo_del_correo(correos)
    for _ in range(4):
        client.post(VERIFICAR, json={"correo": CORREO, "codigo": _otro_codigo(codigo)})
    assert client.post(VERIFICAR, json={"correo": CORREO, "codigo": codigo}).status_code == 200


def test_pedir_otro_codigo_anula_el_anterior_y_los_tokens(client, mock_supabase, correos, reloj):
    _usuario(mock_supabase)
    token = _pedir_y_verificar(client, correos)
    reloj.avanzar(61)
    client.post(SOLICITAR, json={"correo": CORREO})
    primero = _codigo_del_correo(correos)
    reloj.avanzar(61)
    client.post(SOLICITAR, json={"correo": CORREO})
    segundo = _codigo_del_correo(correos)
    if primero != segundo:
        assert _es_invalido(client.post(VERIFICAR, json={"correo": CORREO, "codigo": primero}))
    assert _es_invalido(client.post(RESTABLECER, json={"token_restablecimiento": token, "contrasena_nueva": NUEVA}))
    assert client.post(VERIFICAR, json={"correo": CORREO, "codigo": segundo}).status_code == 200


def test_el_codigo_tiene_6_digitos_con_ceros_a_la_izquierda(monkeypatch, reloj):
    monkeypatch.setattr(rs.secrets, "randbelow", lambda n: 42)
    assert rs.almacen.generar_codigo(CORREO, 15) == "000042"


def test_el_codigo_no_se_guarda_en_claro(reloj):
    codigo = rs.almacen.generar_codigo(CORREO, 15)
    assert codigo.encode() not in repr(rs.almacen._codigos).encode() and codigo not in repr(rs.almacen._codigos)


# ---- token de restablecimiento ----

def test_token_no_sirve_dos_veces(client, mock_supabase, correos, reloj):
    _usuario(mock_supabase)
    token = _pedir_y_verificar(client, correos)
    cuerpo = {"token_restablecimiento": token, "contrasena_nueva": NUEVA}
    assert client.post(RESTABLECER, json=cuerpo).status_code == 200
    assert _es_invalido(client.post(RESTABLECER, json=dict(cuerpo, contrasena_nueva="OtraClave20280")))


def test_token_vencido_a_los_5_minutos(client, mock_supabase, correos, reloj):
    _usuario(mock_supabase)
    token = _pedir_y_verificar(client, correos)
    reloj.avanzar(300)
    assert _es_invalido(client.post(RESTABLECER, json={"token_restablecimiento": token, "contrasena_nueva": NUEVA}))


def test_token_desconocido_o_ausente(client, mock_supabase, correos, reloj):
    _usuario(mock_supabase)
    for cuerpo in ({"token_restablecimiento": "x" * 43, "contrasena_nueva": NUEVA}, {"contrasena_nueva": NUEVA}, {}):
        assert _es_invalido(client.post(RESTABLECER, json=cuerpo))


def test_fallo_de_politica_no_consume_el_token_hasta_3_envios(client, mock_supabase, correos, reloj):
    tabla = _usuario(mock_supabase)
    token = _pedir_y_verificar(client, correos)
    corta = {"token_restablecimiento": token, "contrasena_nueva": "corta1"}
    assert client.post(RESTABLECER, json=corta).json() == {"error": rs.REGLA_LONGITUD}
    assert client.post(RESTABLECER, json={"token_restablecimiento": token, "contrasena_nueva": NUEVA}).status_code == 200
    assert len(tabla.actualizaciones) == 1


def test_el_tercer_fallo_de_politica_anula_el_token(client, mock_supabase, correos, reloj):
    tabla = _usuario(mock_supabase)
    token = _pedir_y_verificar(client, correos)
    for _ in range(3):
        assert client.post(RESTABLECER, json={"token_restablecimiento": token, "contrasena_nueva": "corta1"}).status_code == 400
    assert _es_invalido(client.post(RESTABLECER, json={"token_restablecimiento": token, "contrasena_nueva": NUEVA}))
    assert tabla.actualizaciones == []


# ---- política ----

@pytest.mark.parametrize("contrasena,regla", [
    ("abcdefghi12", rs.REGLA_LONGITUD),  # 11 caracteres
    (None, rs.REGLA_LONGITUD),
    (12345678901234, rs.REGLA_LONGITUD),
    ("ñ" * 37 + "1", rs.REGLA_BYTES),  # 38 caracteres, 75 bytes
    ("abcdefghijkl", rs.REGLA_LETRA_NUMERO),
    ("123456789012", rs.REGLA_LETRA_NUMERO),
])
def test_politica_rechaza(client, mock_supabase, correos, reloj, contrasena, regla):
    tabla = _usuario(mock_supabase)
    token = _pedir_y_verificar(client, correos)
    resp = client.post(RESTABLECER, json={"token_restablecimiento": token, "contrasena_nueva": contrasena})
    assert resp.status_code == 400 and resp.json() == {"error": regla}
    assert tabla.actualizaciones == []


@pytest.mark.parametrize("contrasena", ["abcdefghij12", "ñandú segura 9", "a1" + "x" * 70])  # 12, con espacios, 72 bytes
def test_politica_acepta(client, mock_supabase, correos, reloj, contrasena):
    _usuario(mock_supabase)
    token = _pedir_y_verificar(client, correos)
    assert client.post(RESTABLECER, json={"token_restablecimiento": token, "contrasena_nueva": contrasena}).status_code == 200


def test_igual_a_la_actual_se_rechaza(client, mock_supabase, correos, reloj):
    tabla = _usuario(mock_supabase)
    token = _pedir_y_verificar(client, correos)
    resp = client.post(RESTABLECER, json={"token_restablecimiento": token, "contrasena_nueva": ACTUAL})
    assert resp.status_code == 400 and resp.json() == {"error": rs.REGLA_DISTINTA}
    assert tabla.actualizaciones == []


@pytest.mark.parametrize("guardado", ["valor-que-no-es-bcrypt", NUEVA, "", "$2b$10$corto"])
def test_valor_guardado_que_no_es_bcrypt_cuenta_como_distinto(client, mock_supabase, correos, reloj, guardado):
    # RB-11: un valor sin hash (incluso igual a la contraseña nueva) no coincide; sin 500 ni mensaje distinto
    tabla = _usuario(mock_supabase, contrasena=guardado)
    token = _pedir_y_verificar(client, correos)
    resp = client.post(RESTABLECER, json={"token_restablecimiento": token, "contrasena_nueva": NUEVA})
    assert resp.status_code == 200 and resp.json() == {"mensaje": rs.MENSAJE_ACTUALIZADA}
    assert verify_password(NUEVA, tabla.actualizaciones[-1]["contrasena"])


def test_validar_politica_pura():
    assert rs.validar_politica("abcdefghij12") is None
    assert rs.validar_politica("a1" + "x" * 70) is None  # exactamente 72 bytes
    assert rs.validar_politica("a1" + "x" * 71) == rs.REGLA_BYTES


# ---- límites ----

def test_paso_1_espera_de_60_s_responde_generica_sin_enviar(client, mock_supabase, correos, reloj):
    _usuario(mock_supabase)
    assert client.post(SOLICITAR, json={"correo": CORREO}).json() == GENERICA
    reloj.avanzar(30)
    assert client.post(SOLICITAR, json={"correo": CORREO}).json() == GENERICA
    assert len(correos) == 1


def test_paso_1_por_correo_3_cada_15_minutos(client, mock_supabase, correos, reloj, monkeypatch):
    monkeypatch.setattr(settings, "PASSWORD_RESET_LIMITE_IP", False)
    _usuario(mock_supabase)
    for _ in range(3):
        assert client.post(SOLICITAR, json={"correo": CORREO}).status_code == 200
        reloj.avanzar(61)
    resp = client.post(SOLICITAR, json={"correo": CORREO.upper()})  # mismo correo en mayúsculas: mismo contador
    assert resp.status_code == 429 and resp.json() == {"error": rs.MENSAJE_LIMITE} and int(resp.headers["Retry-After"]) > 0
    reloj.avanzar(15 * 60)
    assert client.post(SOLICITAR, json={"correo": CORREO}).status_code == 200


def test_paso_1_por_correo_inexistente_tambien_cuenta(client, mock_supabase, correos, reloj, monkeypatch):
    monkeypatch.setattr(settings, "PASSWORD_RESET_LIMITE_IP", False)
    _usuario(mock_supabase, existe=False)
    for _ in range(3):
        client.post(SOLICITAR, json={"correo": CORREO})
        reloj.avanzar(61)
    assert client.post(SOLICITAR, json={"correo": CORREO}).status_code == 429


def test_paso_1_por_ip_5_cada_15_minutos(client, mock_supabase, correos, reloj):
    _usuario(mock_supabase)
    for i in range(5):
        assert client.post(SOLICITAR, json={"correo": f"c{i}.{CORREO}"}).status_code == 200
    resp = client.post(SOLICITAR, json={"correo": "c9." + CORREO})
    assert resp.status_code == 429 and "Retry-After" in resp.headers


def test_paso_1_tope_global_de_correos_por_hora(client, mock_supabase, correos, reloj, monkeypatch):
    monkeypatch.setattr(settings, "PASSWORD_RESET_MAX_CORREOS_HORA", 2)
    monkeypatch.setattr(settings, "PASSWORD_RESET_LIMITE_IP", False)
    _usuario(mock_supabase)
    for i in range(2):
        assert client.post(SOLICITAR, json={"correo": f"c{i}.{CORREO}"}).status_code == 200
    assert client.post(SOLICITAR, json={"correo": "c5." + CORREO}).status_code == 429
    assert len(correos) == 2
    reloj.avanzar(3600)
    assert client.post(SOLICITAR, json={"correo": "c6." + CORREO}).status_code == 200


def test_pasos_2_y_3_por_ip_10_cada_15_minutos(client, mock_supabase, correos, reloj):
    _usuario(mock_supabase)
    for _ in range(6):
        client.post(VERIFICAR, json={"correo": CORREO, "codigo": "000000"})
    for _ in range(4):
        client.post(RESTABLECER, json={"token_restablecimiento": "x", "contrasena_nueva": NUEVA})
    assert client.post(VERIFICAR, json={"correo": CORREO, "codigo": "000000"}).status_code == 429
    assert client.post(RESTABLECER, json={"token_restablecimiento": "x", "contrasena_nueva": NUEVA}).status_code == 429


def test_limite_por_ip_se_puede_apagar(client, mock_supabase, correos, reloj, monkeypatch):
    monkeypatch.setattr(settings, "PASSWORD_RESET_LIMITE_IP", False)
    for _ in range(12):
        assert client.post(VERIFICAR, json={"correo": CORREO, "codigo": "000000"}).status_code == 400


# ---- interruptor y entrada inválida ----

def test_password_reset_enabled_false_apaga_los_tres(client, mock_supabase, correos, reloj, monkeypatch):
    monkeypatch.setattr(settings, "PASSWORD_RESET_ENABLED", False)
    for ruta in (SOLICITAR, VERIFICAR, RESTABLECER):
        resp = client.post(ruta, json={"correo": CORREO})
        assert resp.status_code == 404 and resp.json() == {"detail": "Not Found"}
    assert correos == []


@pytest.mark.parametrize("cuerpo", [{}, {"correo": ""}, {"correo": "   "}, {"correo": 5}, {"correo": "a" * 255}, []])
def test_paso_1_correo_invalido_400(client, mock_supabase, correos, reloj, cuerpo):
    resp = client.post(SOLICITAR, json=cuerpo)
    assert resp.status_code == 400 and resp.json() == {"error": rs.MENSAJE_CORREO_INVALIDO}


def test_cuerpo_que_no_es_json_no_da_422(client, mock_supabase, correos, reloj):
    resp = client.post(SOLICITAR, content=b"correo=x", headers={"content-type": "application/json"})
    assert resp.status_code == 400


# ---- correo fallido, JWT y AUTH_REQUIRED ----

def test_si_falla_el_envio_responde_igual_y_solo_registra_la_clase(client, mock_supabase, reloj, monkeypatch, caplog):
    _usuario(mock_supabase)

    async def falla(cls, to, subject, html):
        raise smtplib.SMTPRecipientsRefused({to: (550, b"rechazado")})

    monkeypatch.setattr(email_service.EmailService, "send_email", classmethod(falla))
    with caplog.at_level(logging.DEBUG):
        resp = client.post(SOLICITAR, json={"correo": CORREO})
    assert (resp.status_code, resp.json()) == (200, GENERICA)
    assert "SMTPRecipientsRefused" in caplog.text and CORREO not in caplog.text


def test_send_email_imprime_solo_la_clase(monkeypatch, capsys):
    import asyncio

    class SmtpQueFalla:
        def __init__(self, *a, **k):
            raise smtplib.SMTPRecipientsRefused({CORREO: (550, b"rechazado")})

    monkeypatch.setattr(settings, "EMAIL_USER", "emisor.prueba@ejemplo.test")
    monkeypatch.setattr(settings, "EMAIL_PASS", "clave-de-prueba")
    monkeypatch.setattr(email_service.smtplib, "SMTP", SmtpQueFalla)
    with pytest.raises(smtplib.SMTPRecipientsRefused):
        asyncio.run(email_service.EmailService.send_email(CORREO, "asunto", "<p>x</p>"))
    salida = capsys.readouterr().out
    assert "SMTPRecipientsRefused" in salida and CORREO not in salida and "550" not in salida


def test_funciona_sin_token_con_auth_required(client, mock_supabase, correos, reloj, auth_requerida):
    _usuario(mock_supabase)
    token = _pedir_y_verificar(client, correos)
    assert client.post(RESTABLECER, json={"token_restablecimiento": token, "contrasena_nueva": NUEVA}).status_code == 200


def test_forwarded_allow_ips_con_asterisco_impide_arrancar(monkeypatch):
    for valor in ("*", "10.0.0.1,*"):
        monkeypatch.setattr(settings, "FORWARDED_ALLOW_IPS", valor)
        with pytest.raises(RuntimeError):
            verificar_forwarded()
    for valor in ("", "127.0.0.1", "10.0.0.5"):
        monkeypatch.setattr(settings, "FORWARDED_ALLOW_IPS", valor)
        verificar_forwarded()


# ---- nada sensible en logs, auditoría, métricas ni errores ----

def test_ni_correo_ni_codigo_ni_token_ni_contrasena_en_logs_auditoria_metricas(client, mock_supabase, correos, reloj, caplog):
    _usuario(mock_supabase)
    auditoria = _auditoria(mock_supabase)
    with caplog.at_level(logging.DEBUG):
        client.post(SOLICITAR, json={"correo": CORREO})
        codigo = _codigo_del_correo(correos)
        fallo = client.post(VERIFICAR, json={"correo": CORREO, "codigo": _otro_codigo(codigo)})
        token = client.post(VERIFICAR, json={"correo": CORREO, "codigo": codigo}).json()["token_restablecimiento"]
        politica = client.post(RESTABLECER, json={"token_restablecimiento": token, "contrasena_nueva": "corta1"})
        client.post(RESTABLECER, json={"token_restablecimiento": token, "contrasena_nueva": NUEVA})
    metricas = client.get("/metrics").text
    sensibles = (CORREO, codigo, token, NUEVA, ACTUAL, "corta1")
    for texto in sensibles:
        assert texto not in caplog.text
        assert texto not in str(auditoria.filas)
        assert texto not in fallo.text and texto not in politica.text
        # /metrics está lleno de números (duraciones): el código de 6 dígitos podría aparecer por azar
        if texto != codigo:
            assert texto not in metricas
    assert "/api/password/" in metricas and "solicitar-codigo" in metricas
    eventos = re.findall(r"evento=(\w+)", caplog.text)
    assert {"codigo_solicitado", "verificacion_fallida", "verificacion_correcta", "contrasena_restablecida"} <= set(eventos)
    assert auditoria.filas and all(
        f["rol"] == "recuperacion" and f["id_usuario"] is None and f["id_rol"] is None and f["ip_origen"] is None
        for f in auditoria.filas
    )


class AuditoriaQueFalla(MockQueryBuilder):
    def insert(self, *args, **kwargs):
        raise RuntimeError(f"violación de restricción con {CORREO}")


def test_un_fallo_de_auditoria_nunca_rompe_ni_cambia_la_respuesta(client, mock_supabase, correos, reloj, caplog):
    tabla = _usuario(mock_supabase)
    mock_supabase.set_table_mock("auditoria_endpoints", AuditoriaQueFalla())
    with caplog.at_level(logging.WARNING):
        uno = client.post(SOLICITAR, json={"correo": CORREO})
        codigo = _codigo_del_correo(correos)
        mal = client.post(VERIFICAR, json={"correo": CORREO, "codigo": _otro_codigo(codigo)})
        dos = client.post(VERIFICAR, json={"correo": CORREO, "codigo": codigo})
        tres = client.post(RESTABLECER, json={"token_restablecimiento": dos.json()["token_restablecimiento"], "contrasena_nueva": NUEVA})
    assert (uno.status_code, uno.json()) == (200, GENERICA)
    assert _es_invalido(mal)
    assert dos.status_code == 200 and set(dos.json()) == {"token_restablecimiento", "expira_en"}
    assert (tres.status_code, tres.json()) == (200, {"mensaje": rs.MENSAJE_ACTUALIZADA})
    assert verify_password(NUEVA, tabla.actualizaciones[-1]["contrasena"])
    assert "RuntimeError" in caplog.text and CORREO not in caplog.text


def test_el_limite_superado_queda_como_evento(client, mock_supabase, correos, reloj, caplog, monkeypatch):
    monkeypatch.setattr(settings, "PASSWORD_RESET_LIMITE_IP", False)
    auditoria = _auditoria(mock_supabase)
    _usuario(mock_supabase)
    with caplog.at_level(logging.INFO):
        for _ in range(4):
            client.post(SOLICITAR, json={"correo": CORREO})
            reloj.avanzar(61)
    assert "evento=limite_superado" in caplog.text
    assert any(f["codigo_http"] == 429 for f in auditoria.filas)
