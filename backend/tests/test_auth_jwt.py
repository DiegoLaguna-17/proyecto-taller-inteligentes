"""
Emisión del token JWT (ADR-0014, TASK-014a): claims, verificación, configuración al arrancar y POST /api/verify-otp.

Herméticas: fijan JWT_SECRET, JWT_ALGORITHM, JWT_EXPIRE_MINUTES y AUTH_REQUIRED con monkeypatch, sin leer backend/.env.
El secreto de abajo es solo de prueba.
"""
import logging
from datetime import datetime, timedelta, timezone

import jwt
import pytest
from fastapi.testclient import TestClient

from app.core import auth_jwt
from app.core.auth_jwt import (
    ConfiguracionAuthInvalida,
    TokenInvalido,
    campos_de_sesion,
    crear_token,
    decodificar_token,
    verificar_configuracion,
)
from app.core.config import settings
from app.main import app
from app.services.otp_service import OtpCacheService
from tests.conftest import MockQueryBuilder

SECRETO_DE_PRUEBA = "secreto-de-prueba-solo-para-tests-" + "0123456789" * 3  # 64 caracteres
CLAVES_DE_ANTES = {"id_usuario", "rol", "id_rol", "message"}


@pytest.fixture
def config_jwt(monkeypatch):
    """Configuración válida con AUTH_REQUIRED=false; cada prueba cambia lo que necesita."""
    monkeypatch.setattr(settings, "JWT_SECRET", SECRETO_DE_PRUEBA)
    monkeypatch.setattr(settings, "JWT_ALGORITHM", "HS256")
    monkeypatch.setattr(settings, "JWT_EXPIRE_MINUTES", 300)
    monkeypatch.setattr(settings, "AUTH_REQUIRED", False)
    return settings


def _claims_validos(**cambios):
    ahora = datetime.now(timezone.utc)
    claims = {"sub": "20", "rol": "medico", "id_rol": 8, "iat": ahora, "exp": ahora + timedelta(minutes=5), "jti": "abc"}
    claims.update(cambios)
    return {k: v for k, v in claims.items() if v is not None}


def _firmar(claims, secreto=SECRETO_DE_PRUEBA, algoritmo="HS256"):
    return jwt.encode(claims, secreto, algorithm=algoritmo)


# ---- crear_token y decodificar_token ----

@pytest.mark.parametrize("rol,id_rol", [("medico", 8), ("paciente", 5)])
def test_crear_token_lleva_solo_los_claims_previstos(config_jwt, rol, id_rol):
    token, expira_en = crear_token(20, rol, id_rol)
    claims = decodificar_token(token)
    assert set(claims) == {"sub", "rol", "id_rol", "iat", "exp", "jti"}
    assert claims["sub"] == "20" and claims["rol"] == rol and claims["id_rol"] == id_rol
    assert expira_en == 300 * 60
    assert claims["exp"] - claims["iat"] == 300 * 60


def test_cada_token_tiene_un_jti_distinto(config_jwt):
    a, _ = crear_token(20, "medico", 8)
    b, _ = crear_token(20, "medico", 8)
    assert decodificar_token(a)["jti"] != decodificar_token(b)["jti"]


def test_la_duracion_sale_de_jwt_expire_minutes(config_jwt, monkeypatch):
    monkeypatch.setattr(settings, "JWT_EXPIRE_MINUTES", 10)
    _, expira_en = crear_token(20, "paciente", 5)
    assert expira_en == 600


def test_el_administrador_no_recibe_token(config_jwt):
    with pytest.raises(ValueError):
        crear_token(1, "administrador", 1)


def test_sin_secreto_valido_no_se_firma(config_jwt, monkeypatch):
    monkeypatch.setattr(settings, "JWT_SECRET", "x" * 31)
    with pytest.raises(ConfiguracionAuthInvalida):
        crear_token(20, "medico", 8)


def test_token_manipulado_es_invalido(config_jwt):
    token, _ = crear_token(20, "paciente", 5)
    cabecera, _, firma = token.split(".")
    otro_cuerpo = _firmar(_claims_validos(rol="paciente", id_rol=6)).split(".")[1]
    with pytest.raises(TokenInvalido):
        decodificar_token(f"{cabecera}.{otro_cuerpo}.{firma}")


def test_token_firmado_con_otro_secreto_es_invalido(config_jwt):
    with pytest.raises(TokenInvalido):
        decodificar_token(_firmar(_claims_validos(), secreto="otro-secreto-de-prueba-" + "abcdef0123" * 5))


def test_token_vencido_es_invalido(config_jwt):
    pasado = datetime.now(timezone.utc) - timedelta(hours=6)
    with pytest.raises(TokenInvalido):
        decodificar_token(_firmar(_claims_validos(iat=pasado, exp=pasado + timedelta(hours=5))))


def test_algoritmo_none_es_invalido(config_jwt):
    sin_firma = jwt.encode(_claims_validos(), None, algorithm="none")
    with pytest.raises(TokenInvalido):
        decodificar_token(sin_firma)


@pytest.mark.parametrize("algoritmo", ["HS384", "HS512"])
def test_otro_algoritmo_con_el_mismo_secreto_es_invalido(config_jwt, algoritmo):
    with pytest.raises(TokenInvalido):
        decodificar_token(_firmar(_claims_validos(), algoritmo=algoritmo))


@pytest.mark.parametrize("cambios", [
    {"rol": "administrador"},
    {"rol": None},
    {"id_rol": None},
    {"id_rol": 0},
    {"id_rol": "8"},
    {"sub": None},
    {"sub": "abc"},
    {"jti": None},
    {"exp": None},
])
def test_claims_invalidos_o_faltantes(config_jwt, cambios):
    with pytest.raises(TokenInvalido):
        decodificar_token(_firmar(_claims_validos(**cambios)))


def test_texto_que_no_es_un_jwt_es_invalido(config_jwt):
    for token in ("", "no-es-un-token", "a.b.c"):
        with pytest.raises(TokenInvalido):
            decodificar_token(token)


def test_sin_secreto_valido_ningun_token_es_valido(config_jwt, monkeypatch):
    token, _ = crear_token(20, "medico", 8)
    monkeypatch.setattr(settings, "JWT_SECRET", "")
    with pytest.raises(TokenInvalido):
        decodificar_token(token)


# ---- verificar_configuracion y arranque ----

@pytest.mark.parametrize("secreto,algoritmo", [("", "HS256"), ("x" * 31, "HS256"), (SECRETO_DE_PRUEBA, "RS256")])
def test_con_auth_required_un_secreto_invalido_impide_arrancar(config_jwt, monkeypatch, secreto, algoritmo):
    monkeypatch.setattr(settings, "AUTH_REQUIRED", True)
    monkeypatch.setattr(settings, "JWT_SECRET", secreto)
    monkeypatch.setattr(settings, "JWT_ALGORITHM", algoritmo)
    with pytest.raises(ConfiguracionAuthInvalida) as error:
        verificar_configuracion()
    assert secreto == "" or secreto not in str(error.value)


def test_con_auth_required_y_secreto_valido_arranca(config_jwt, monkeypatch):
    monkeypatch.setattr(settings, "AUTH_REQUIRED", True)
    verificar_configuracion()


@pytest.mark.parametrize("secreto", ["", "corto-de-prueba"])
def test_sin_auth_required_un_secreto_invalido_solo_avisa_sin_el_valor(config_jwt, monkeypatch, caplog, secreto):
    monkeypatch.setattr(settings, "JWT_SECRET", secreto)
    with caplog.at_level(logging.WARNING, logger=auth_jwt.__name__):
        verificar_configuracion()
    assert "JWT_SECRET" in caplog.text
    assert secreto == "" or secreto not in caplog.text


def test_el_backend_no_arranca_con_auth_required_y_sin_secreto(config_jwt, monkeypatch, mock_supabase, mock_email):
    monkeypatch.setattr(settings, "AUTH_REQUIRED", True)
    monkeypatch.setattr(settings, "JWT_SECRET", "")
    with pytest.raises(ConfiguracionAuthInvalida):
        with TestClient(app):
            pass


@pytest.mark.parametrize("secreto", ["", "x" * 31])
def test_sin_auth_required_y_sin_secreto_arranca_y_verify_otp_responde_como_antes(
    config_jwt, monkeypatch, mock_supabase, mock_email, secreto
):
    monkeypatch.setattr(settings, "JWT_SECRET", secreto)
    OtpCacheService.set_otp(30, "111222", 50000)
    mock_supabase.set_table_mock("usuario", MockQueryBuilder(data={"id_usuario": 30, "rol": "paciente"}))
    mock_supabase.set_table_mock("paciente", MockQueryBuilder(data={"id_paciente": 5}))
    with TestClient(app) as cliente:  # ejecuta el lifespan: el arranque no falla
        assert cliente.get("/health").status_code == 200
        resp = cliente.post("/api/verify-otp", json={"id_usuario": 30, "codigo": "111222"})
    assert resp.status_code == 200
    assert resp.json() == {"id_usuario": 30, "rol": "paciente", "id_rol": 5, "message": "Login exitoso"}


# ---- POST /api/verify-otp ----

def _verify_otp(client, mock_supabase, id_usuario, rol, tabla, fila):
    OtpCacheService.set_otp(id_usuario, "654321", 50000)
    mock_supabase.set_table_mock("usuario", MockQueryBuilder(data={"id_usuario": id_usuario, "rol": rol}))
    mock_supabase.set_table_mock(tabla, MockQueryBuilder(data=fila))
    return client.post("/api/verify-otp", json={"id_usuario": id_usuario, "codigo": "654321"})


@pytest.mark.parametrize("rol,tabla,fila,id_rol", [
    ("medico", "medico", {"id_medico": 8}, 8),
    ("paciente", "paciente", {"id_paciente": 5}, 5),
])
def test_verify_otp_emite_token_para_medico_y_paciente(config_jwt, client, mock_supabase, rol, tabla, fila, id_rol):
    resp = _verify_otp(client, mock_supabase, 20, rol, tabla, fila)
    assert resp.status_code == 200
    data = resp.json()
    assert set(data) == CLAVES_DE_ANTES | {"token", "expires_in"}
    assert data["expires_in"] == 300 * 60
    claims = decodificar_token(data["token"])
    assert (claims["sub"], claims["rol"], claims["id_rol"]) == ("20", rol, id_rol)


def test_verify_otp_del_administrador_responde_como_antes(config_jwt, client, mock_supabase):
    resp = _verify_otp(client, mock_supabase, 1, "administrador", "administrador", {"id_admin": 1})
    assert resp.status_code == 200
    assert resp.json() == {"id_usuario": 1, "rol": "administrador", "id_rol": 1, "message": "Login exitoso"}


def test_verify_otp_sin_fila_del_rol_no_emite_token(config_jwt, client, mock_supabase):
    resp = _verify_otp(client, mock_supabase, 20, "paciente", "paciente", None)
    assert resp.status_code == 200
    assert set(resp.json()) == CLAVES_DE_ANTES


def test_el_token_no_lleva_datos_personales(config_jwt, client, mock_supabase):
    data = _verify_otp(client, mock_supabase, 20, "paciente", "paciente", {"id_paciente": 5}).json()
    cuerpo = jwt.decode(data["token"], options={"verify_signature": False})
    assert set(cuerpo) == {"sub", "rol", "id_rol", "iat", "exp", "jti"}


def test_campos_de_sesion_vacios_cuando_no_corresponde(config_jwt, monkeypatch):
    assert campos_de_sesion(1, "administrador", 1) == {}
    assert campos_de_sesion(20, "paciente", 0) == {}
    assert campos_de_sesion(None, "paciente", 5) == {}
    monkeypatch.setattr(settings, "JWT_SECRET", "")
    assert campos_de_sesion(20, "paciente", 5) == {}
