"""
Verificación del token de sesión en el servicio NLP (ADR-0014, TASK-014d), con FakeProvider y sin red.

Token válido, sin token, inválido, vencido, firmado con otro secreto, "none", otro algoritmo, otro rol, límite de tasa
por usuario y arranque con y sin JWT_SECRET. El secreto de abajo es solo de prueba.
"""
import logging
from datetime import datetime, timedelta, timezone

import jwt
import pytest
from fastapi.testclient import TestClient

from app.auth import (
    MENSAJE_NO_AUTENTICADO,
    ConfiguracionAuthInvalida,
    usuario_del_token,
    verificar_configuracion,
)
from app.config import load_settings
from app.main import app

URL = "/api/chatbot/consulta"
TEXTO = "Consulta privada de prueba: mi glucosa marca 64 mg/dL"
SECRETO = "secreto-de-prueba-solo-para-tests-" + "0123456789" * 3  # 64 caracteres


def _token(secreto=SECRETO, algoritmo="HS256", **cambios):
    ahora = datetime.now(timezone.utc)
    claims = {"sub": "20", "rol": "medico", "id_rol": 8, "iat": ahora, "exp": ahora + timedelta(hours=5), "jti": "abc"}
    claims.update(cambios)
    claims = {k: v for k, v in claims.items() if v is not None}
    return jwt.encode(claims, secreto, algorithm=algoritmo)


def _bearer(token):
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def con_auth(monkeypatch):
    monkeypatch.setenv("NLP_PROVIDER", "fake")
    monkeypatch.setenv("CHATBOT_REQUIRE_AUTH", "true")
    monkeypatch.setenv("JWT_SECRET", SECRETO)


@pytest.fixture
def cliente():
    return TestClient(app)


def _es_401(respuesta):
    return (respuesta.status_code == 401 and respuesta.json() == {"detail": MENSAJE_NO_AUTENTICADO}
            and respuesta.headers.get("WWW-Authenticate") == "Bearer")


# ---- con CHATBOT_REQUIRE_AUTH=true ----

@pytest.mark.parametrize("rol,id_rol", [("medico", 8), ("paciente", 7)])
def test_token_valido_200(con_auth, cliente, rol, id_rol):
    assert cliente.post(URL, json={"texto": TEXTO}, headers=_bearer(_token(rol=rol, id_rol=id_rol))).status_code == 200


def test_sin_token_401(con_auth, cliente):
    assert _es_401(cliente.post(URL, json={"texto": TEXTO}))


@pytest.mark.parametrize("encabezado", ["Bearer no-es-un-token", "Bearer ", "Basic dXN1YXJpbzpjbGF2ZQ==", "Bearer a.b.c"])
def test_token_invalido_401(con_auth, cliente, encabezado):
    assert _es_401(cliente.post(URL, json={"texto": TEXTO}, headers={"Authorization": encabezado}))


def test_token_manipulado_401(con_auth, cliente):
    cabecera, _, firma = _token().split(".")
    otro_cuerpo = _token(sub="99").split(".")[1]
    assert _es_401(cliente.post(URL, json={"texto": TEXTO}, headers=_bearer(f"{cabecera}.{otro_cuerpo}.{firma}")))


def test_token_vencido_401(con_auth, cliente):
    pasado = datetime.now(timezone.utc) - timedelta(hours=6)
    vencido = _token(iat=pasado, exp=pasado + timedelta(hours=5))
    assert _es_401(cliente.post(URL, json={"texto": TEXTO}, headers=_bearer(vencido)))


def test_firmado_con_otro_secreto_401(con_auth, cliente):
    otro = _token(secreto="otro-secreto-de-prueba-" + "abcdef0123" * 5)
    assert _es_401(cliente.post(URL, json={"texto": TEXTO}, headers=_bearer(otro)))


def test_algoritmo_none_401(con_auth, cliente):
    ahora = datetime.now(timezone.utc)
    sin_firma = jwt.encode({"sub": "20", "rol": "medico", "id_rol": 8, "iat": ahora, "exp": ahora + timedelta(hours=1),
                            "jti": "x"}, None, algorithm="none")
    assert _es_401(cliente.post(URL, json={"texto": TEXTO}, headers=_bearer(sin_firma)))


@pytest.mark.parametrize("algoritmo", ["HS384", "HS512"])
def test_otro_algoritmo_401(con_auth, cliente, algoritmo):
    assert _es_401(cliente.post(URL, json={"texto": TEXTO}, headers=_bearer(_token(algoritmo=algoritmo))))


@pytest.mark.parametrize("cambios", [
    {"rol": "administrador"}, {"rol": None}, {"id_rol": None}, {"id_rol": 0}, {"id_rol": "8"},
    {"sub": None}, {"sub": "abc"}, {"exp": None}, {"jti": None},
])
def test_otro_rol_o_claims_invalidos_401(con_auth, cliente, cambios):
    assert _es_401(cliente.post(URL, json={"texto": TEXTO}, headers=_bearer(_token(**cambios))))


def test_la_auth_va_antes_que_la_entrada_y_el_limite(con_auth, cliente, monkeypatch):
    monkeypatch.setenv("CHATBOT_RATE_LIMIT_PER_MINUTE", "1")
    for _ in range(3):
        assert _es_401(cliente.post(URL, json={"texto": ""}))


# ---- con CHATBOT_REQUIRE_AUTH=false (por defecto) ----

@pytest.mark.parametrize("encabezados", [{}, {"Authorization": "Bearer no-es-un-token"}], ids=["sin_token", "token_invalido"])
def test_sin_auth_requerida_deja_pasar_como_antes(cliente, monkeypatch, encabezados):
    monkeypatch.setenv("NLP_PROVIDER", "fake")
    monkeypatch.setenv("JWT_SECRET", SECRETO)
    assert cliente.post(URL, json={"texto": TEXTO}, headers=encabezados).status_code == 200


# ---- límite de tasa por usuario ----

def test_limite_por_usuario_con_token(con_auth, cliente, monkeypatch):
    monkeypatch.setenv("CHATBOT_RATE_LIMIT_PER_MINUTE", "2")
    usuario_a, usuario_b = _bearer(_token(sub="20")), _bearer(_token(sub="21", rol="paciente", id_rol=7))
    assert [cliente.post(URL, json={"texto": TEXTO}, headers=usuario_a).status_code for _ in range(3)] == [200, 200, 429]
    # Misma IP (TestClient), otro usuario: tiene su propio cupo
    assert cliente.post(URL, json={"texto": TEXTO}, headers=usuario_b).status_code == 200


def test_limite_por_ip_sin_token(cliente, monkeypatch):
    monkeypatch.setenv("NLP_PROVIDER", "fake")
    monkeypatch.setenv("CHATBOT_RATE_LIMIT_PER_MINUTE", "2")
    assert [cliente.post(URL, json={"texto": TEXTO}).status_code for _ in range(3)] == [200, 200, 429]


def test_sin_auth_requerida_un_token_valido_tambien_limita_por_usuario(cliente, monkeypatch):
    monkeypatch.setenv("NLP_PROVIDER", "fake")
    monkeypatch.setenv("JWT_SECRET", SECRETO)
    monkeypatch.setenv("CHATBOT_RATE_LIMIT_PER_MINUTE", "1")
    assert cliente.post(URL, json={"texto": TEXTO}, headers=_bearer(_token(sub="20"))).status_code == 200
    assert cliente.post(URL, json={"texto": TEXTO}).status_code == 200  # sin token: cupo de la IP, aparte
    assert cliente.post(URL, json={"texto": TEXTO}, headers=_bearer(_token(sub="20"))).status_code == 429


# ---- usuario_del_token ----

def test_usuario_del_token_devuelve_el_sub():
    settings = load_settings({"JWT_SECRET": SECRETO})
    assert usuario_del_token(_token(sub="20"), settings) == "20"
    assert usuario_del_token(_token(sub="20"), load_settings({})) is None  # sin secreto no se verifica nada


# ---- arranque ----

@pytest.mark.parametrize("secreto", [None, "corto-de-prueba", "x" * 31])
def test_con_auth_requerida_y_sin_secreto_valido_no_arranca(monkeypatch, secreto):
    monkeypatch.setenv("CHATBOT_REQUIRE_AUTH", "true")
    if secreto:
        monkeypatch.setenv("JWT_SECRET", secreto)
    with pytest.raises(ConfiguracionAuthInvalida) as error:
        with TestClient(app):
            pass
    assert not secreto or secreto not in str(error.value)


def test_con_auth_requerida_y_secreto_valido_arranca(con_auth):
    with TestClient(app) as c:
        assert c.get("/health").status_code == 200


@pytest.mark.parametrize("secreto", [None, "corto-de-prueba"])
def test_sin_auth_requerida_y_sin_secreto_arranca_y_avisa_sin_valores(monkeypatch, caplog, secreto):
    monkeypatch.setenv("NLP_PROVIDER", "fake")
    if secreto:
        monkeypatch.setenv("JWT_SECRET", secreto)
    with caplog.at_level(logging.WARNING, logger="app.auth"):
        with TestClient(app) as c:
            assert c.get("/health").status_code == 200
            assert c.post(URL, json={"texto": TEXTO}).status_code == 200
    assert "JWT_SECRET" in caplog.text
    assert not secreto or secreto not in caplog.text


def test_verificar_configuracion_directa():
    verificar_configuracion(load_settings({"CHATBOT_REQUIRE_AUTH": "true", "JWT_SECRET": SECRETO}))
    with pytest.raises(ConfiguracionAuthInvalida):
        verificar_configuracion(load_settings({"CHATBOT_REQUIRE_AUTH": "true"}))


# ---- nada sensible en logs, errores ni métricas ----

def test_ni_token_ni_texto_en_logs_errores_ni_metricas(con_auth, cliente, caplog):
    token = _token(sub="20")
    vencido = _token(sub="20", iat=datetime.now(timezone.utc) - timedelta(hours=6),
                     exp=datetime.now(timezone.utc) - timedelta(hours=1))
    with caplog.at_level(logging.DEBUG):
        ok = cliente.post(URL, json={"texto": TEXTO}, headers=_bearer(token))
        rechazada = cliente.post(URL, json={"texto": TEXTO}, headers=_bearer(vencido))
    assert ok.status_code == 200 and _es_401(rechazada)
    for texto in (token, vencido, TEXTO, "64 mg/dL"):
        assert texto not in caplog.text
        assert texto not in rechazada.text
    metricas = cliente.get("/metrics").text
    for texto in (token, TEXTO, 'usuario="20"', "usuario:20", SECRETO):
        assert texto not in metricas
