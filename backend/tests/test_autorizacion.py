"""
Protección de rutas (ADR-0014, TASK-014b): matriz de design.md § Autenticación y autorización.

Por cada endpoint protegido: sin token, token inválido, token vencido, rol equivocado e id ajeno con AUTH_REQUIRED=true,
éxito con el rol correcto, y con AUTH_REQUIRED=false el comportamiento anterior (sin token, o con un token cualquiera).
Supabase simulado; la configuración de prueba sale de conftest.py (config_auth_de_prueba).
"""
import io
import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

import jwt
import pytest

from app.core.auth_jwt import MENSAJE_NO_AUTENTICADO, MENSAJE_SIN_PERMISO
from tests.conftest import SECRETO_DE_PRUEBA, MockMutationBuilder, MockQueryBuilder

# Identidades de prueba: médico (usuario 20, id_medico 8) y paciente (usuario 15, id_paciente 7), asignado al médico 8
MEDICO = ("medico", 20, 8)
PACIENTE = ("paciente", 15, 7)
AJENO = {"medico": ("medico", 99, 99), "paciente": ("paciente", 99, 99)}

PACIENTE_FILA = {
    "id_paciente": 7, "id_medico": 8, "id_usuario": 15, "embarazo": False, "genero": "Femenino", "altura": "1.65",
    "peso": "60", "nombre_emergencia": "Mama", "numero_emergencia": "78912345", "foto_perfil": "https://url.com/f",
    "usuario": {"id_usuario": 15, "nombre_completo": "Lucia Mendez", "fecha_nac": "1995-10-20", "teléfono": "71122334",
                "correo": "lucia@test.com", "fecha_registro": "2026-01-01"},
    "nivel_actividad_fisica": {"descripcion": "Moderada"},
    "medico": {"usuario": {"nombre_completo": "Dr. House"}},
    "administrador": {"usuario": {"nombre_completo": "Super Admin"}},
    "paciente_enfermedad": [{"enfermedades_base": {"nombre_enfermedad": "Diabetes Tipo 2"}}],
    "tratamiento_enfermedad": [], "seguimiento_embarazo": [],
}
PDF_PACIENTE = {
    "id": 105, "nombre": "Carlos Perez", "ci": "1234567 LP", "fechaNac": "1990-05-20", "genero": "Masculino",
    "peso": "72", "altura": "1.75", "actividadFisica": "Moderada", "telefono": "78965412", "Correo": "carlos@test.com",
    "historial": [{"fecha": "2026-06-10", "registros": [{"hora": "08:00", "momento": "Ayunas", "glucosa": "95", "alerta": None}]}],
}


@dataclass
class Caso:
    nombre: str
    metodo: str
    ruta: str
    roles: tuple  # roles que la matriz permite
    tablas: dict = field(default_factory=dict)  # tabla -> datos de MockQueryBuilder para el caso de éxito
    json: dict | None = None
    data: dict | None = None
    con_propiedad: bool = True  # False solo para el PDF (solo rol)

    def enviar(self, client, headers=None):
        kwargs = {"headers": headers or {}}
        if self.json is not None:
            kwargs["json"] = self.json
        if self.data is not None:
            kwargs["data"] = self.data
        return client.request(self.metodo, self.ruta, **kwargs)


CASOS = [
    Caso("medico_perfil", "GET", "/api/medicos/perfil/20", ("medico",), {"medico": {
        "id_medico": 8, "especialidad": {"nombre": "Endocrinología"},
        "usuario": {"nombre_completo": "Dr. Juan", "correo": "juan@h.com", "fecha_nac": "1980-05-15", "teléfono": "71234567"},
        "administrador": {"usuario": {"nombre_completo": "Admin"}}}}),
    Caso("mis_pacientes", "GET", "/api/medicos/misPacientes/8", ("medico",), {"paciente": []}),
    Caso("alertas_activas", "GET", "/api/medicos/alertasActivas/8", ("medico",), {"alertas": []}),
    Caso("alertas_resueltas", "GET", "/api/medicos/alertasResueltas/8", ("medico",), {"alertas": []}),
    Caso("responder_alerta", "POST", "/api/medicos/responder/alerta", ("medico",),
         {"alertas": {"id_registro": 22}, "registro_glucosa": {"id_paciente": 7}, "paciente": {"id_medico": 8}},
         json={"id_medico": 8, "fecha_registro": "2026-06-10", "mensaje": "Revisado", "alertas_id_alerta": 101}),
    Caso("registrar_glucosa_medico", "POST", "/api/medicos/registrar/glucosa", ("medico",),
         {"registro_glucosa": [{"id_registro": 5}], "paciente": {"id_medico": 8}},
         json={"fecha": "2026-06-10", "hora": "10:00:00", "id_medico": 8, "id_momento": 1, "id_paciente": 7, "nivel_glucosa": 100}),
    Caso("actualizar_medico", "PUT", "/api/medicos/actualizar/8", ("medico",), {"medico": {"id_usuario": 20}},
         data={"telefono": "78945612"}),
    Caso("perfil_paciente", "GET", "/api/pacientes/perfil/7", ("medico", "paciente"), {"paciente": PACIENTE_FILA}),
    Caso("registros_paciente", "GET", "/api/pacientes/registros/7", ("medico", "paciente"),
         {"registro_glucosa": [], "paciente": {"id_medico": 8}}),
    Caso("registrar_glucosa_paciente", "POST", "/api/pacientes/registrarGlucosa", ("paciente",),
         {"registro_glucosa": [{"id_registro": 42, "id_paciente": 7}]},
         json={"fecha": "2026-06-10", "hora": "12:00:00", "id_momento": 1, "id_paciente": 7, "nivel_glucosa": 105}),
    Caso("actualizar_paciente", "PUT", "/api/pacientes/actualizarPaciente/15", ("paciente",),
         {"paciente": {"id_paciente": 7}, "usuario": {"id_usuario": 15}},
         json={"nombre": "Lucia", "altura": 1.65, "peso": 60, "telefono": "71122334", "correo": "lucia@test.com",
               "nombre_emergencia": "Mama", "numero_emergencia": "78912345"}),
    Caso("datos_embarazo", "GET", "/api/pacientes/obtenerDatosEmbarazo/7", ("paciente",), {"paciente": {"embarazo": False}}),
    Caso("datos_glucosa", "GET", "/api/registro/datosGlucosa/7", ("medico", "paciente"), {"paciente": PACIENTE_FILA}),
    Caso("registrar_alerta", "POST", "/api/registro/registrarAlerta", ("medico", "paciente"),
         {"alertas": [{"id_alerta": 1}], "registro_glucosa": {"id_paciente": 7, "nivel_glucosa": 50, "fecha": "2026-06-10",
                                                               "hora": "10:00", "observaciones": "Mareos"},
          "paciente": {"id_usuario": 15, "id_medico": 8}, "medico": {"id_usuario": 20},
          "usuario": {"correo": "medico@test.com", "nombre_completo": "Dr. Mario"}},
         json={"id_tipo_alerta": 1, "id_registro": 22, "id_medico": 8, "fecha_alerta": "2026-06-10 10:05:00"}),
    Caso("pdf", "POST", "/api/paciente/pdf", ("medico", "paciente"), json=PDF_PACIENTE, con_propiedad=False),
]
IDS = [c.nombre for c in CASOS]
IDENTIDAD = {"medico": MEDICO, "paciente": PACIENTE}


def _preparar(mock_supabase, caso):
    for tabla, datos in caso.tablas.items():
        mock_supabase.set_table_mock(tabla, MockQueryBuilder(data=datos))


def _token_vencido(rol, id_usuario, id_rol):
    pasado = datetime.now(timezone.utc) - timedelta(hours=6)
    claims = {"sub": str(id_usuario), "rol": rol, "id_rol": id_rol, "iat": pasado, "exp": pasado + timedelta(hours=5), "jti": "x"}
    return {"Authorization": "Bearer " + jwt.encode(claims, SECRETO_DE_PRUEBA, algorithm="HS256")}


def _es_401(resp):
    return (resp.status_code == 401 and resp.json() == {"error": MENSAJE_NO_AUTENTICADO}
            and resp.headers.get("www-authenticate") == "Bearer")


def _es_403(resp):
    return resp.status_code == 403 and resp.json() == {"error": MENSAJE_SIN_PERMISO}


# ---- AUTH_REQUIRED=true ----

@pytest.mark.parametrize("caso", CASOS, ids=IDS)
def test_sin_token_401(client, mock_supabase, auth_requerida, caso):
    _preparar(mock_supabase, caso)
    assert _es_401(caso.enviar(client))


@pytest.mark.parametrize("encabezado", [
    "Bearer no-es-un-token",
    "Bearer " + jwt.encode({"sub": "20", "rol": "medico", "id_rol": 8, "iat": 1, "exp": 4102444800, "jti": "x"},
                           "otro-secreto-" + "z" * 60, algorithm="HS256"),
    "Basic dXN1YXJpbzpjbGF2ZQ==",
    "Bearer ",
])
@pytest.mark.parametrize("caso", CASOS, ids=IDS)
def test_token_invalido_401(client, mock_supabase, auth_requerida, caso, encabezado):
    _preparar(mock_supabase, caso)
    assert _es_401(caso.enviar(client, {"Authorization": encabezado}))


@pytest.mark.parametrize("caso", CASOS, ids=IDS)
def test_token_vencido_401(client, mock_supabase, auth_requerida, caso):
    _preparar(mock_supabase, caso)
    assert _es_401(caso.enviar(client, _token_vencido(*IDENTIDAD[caso.roles[0]])))


@pytest.mark.parametrize("caso", [c for c in CASOS if len(c.roles) == 1], ids=[c.nombre for c in CASOS if len(c.roles) == 1])
def test_rol_equivocado_403(client, mock_supabase, auth_requerida, token_de, caso):
    _preparar(mock_supabase, caso)
    otro = "paciente" if caso.roles == ("medico",) else "medico"
    assert _es_403(caso.enviar(client, token_de(*IDENTIDAD[otro])))


CASOS_POR_ROL = [(c, r) for c in CASOS for r in c.roles]
IDS_POR_ROL = [f"{c.nombre}-{r}" for c, r in CASOS_POR_ROL]


@pytest.mark.parametrize("caso,rol", [(c, r) for c, r in CASOS_POR_ROL if c.con_propiedad],
                         ids=[i for (c, _), i in zip(CASOS_POR_ROL, IDS_POR_ROL) if c.con_propiedad])
def test_id_ajeno_403(client, mock_supabase, auth_requerida, token_de, caso, rol):
    _preparar(mock_supabase, caso)
    assert _es_403(caso.enviar(client, token_de(*AJENO[rol])))


@pytest.mark.parametrize("caso,rol", CASOS_POR_ROL, ids=IDS_POR_ROL)
def test_exito_con_el_rol_y_dueno_correctos(client, mock_supabase, auth_requerida, token_de, caso, rol):
    _preparar(mock_supabase, caso)
    resp = caso.enviar(client, token_de(*IDENTIDAD[rol]))
    assert resp.status_code == 200, resp.text


# ---- AUTH_REQUIRED=false: comportamiento anterior ----

@pytest.mark.parametrize("encabezados", [None, {"Authorization": "Bearer no-es-un-token"}], ids=["sin_token", "token_invalido"])
@pytest.mark.parametrize("caso", CASOS, ids=IDS)
def test_sin_auth_required_todo_sigue_como_antes(client, mock_supabase, caso, encabezados):
    _preparar(mock_supabase, caso)
    assert caso.enviar(client, encabezados).status_code == 200


@pytest.mark.parametrize("caso", [c for c in CASOS if c.con_propiedad], ids=[c.nombre for c in CASOS if c.con_propiedad])
def test_sin_auth_required_un_token_ajeno_no_bloquea(client, mock_supabase, token_de, caso):
    _preparar(mock_supabase, caso)
    assert caso.enviar(client, token_de(*AJENO[caso.roles[0]])).status_code == 200


# ---- Propiedad de segundo nivel (paciente asignado, alerta del médico, médico de la alerta) ----

def test_medico_no_registra_glucosa_de_un_paciente_no_asignado(client, mock_supabase, auth_requerida, token_de):
    caso = next(c for c in CASOS if c.nombre == "registrar_glucosa_medico")
    _preparar(mock_supabase, caso)
    mock_supabase.set_table_mock("paciente", MockQueryBuilder(data={"id_medico": 9}))
    assert _es_403(caso.enviar(client, token_de(*MEDICO)))


def test_medico_no_registra_glucosa_de_un_paciente_inexistente(client, mock_supabase, auth_requerida, token_de):
    caso = next(c for c in CASOS if c.nombre == "registrar_glucosa_medico")
    _preparar(mock_supabase, caso)
    mock_supabase.set_table_mock("paciente", MockQueryBuilder(data=None))
    assert _es_403(caso.enviar(client, token_de(*MEDICO)))


def test_medico_no_responde_alertas_de_pacientes_ajenos(client, mock_supabase, auth_requerida, token_de):
    caso = next(c for c in CASOS if c.nombre == "responder_alerta")
    _preparar(mock_supabase, caso)
    mock_supabase.set_table_mock("paciente", MockQueryBuilder(data={"id_medico": 9}))
    assert _es_403(caso.enviar(client, token_de(*MEDICO)))


def test_alerta_inexistente_da_403_sin_revelar_nada(client, mock_supabase, auth_requerida, token_de):
    caso = next(c for c in CASOS if c.nombre == "responder_alerta")
    _preparar(mock_supabase, caso)
    mock_supabase.set_table_mock("alertas", MockQueryBuilder(data=None))
    assert _es_403(caso.enviar(client, token_de(*MEDICO)))


def test_alerta_dirigida_a_un_medico_que_no_es_el_asignado(client, mock_supabase, auth_requerida, token_de):
    caso = next(c for c in CASOS if c.nombre == "registrar_alerta")
    _preparar(mock_supabase, caso)
    cuerpo = dict(caso.json, id_medico=9)
    assert _es_403(client.post(caso.ruta, json=cuerpo, headers=token_de(*PACIENTE)))


def test_medico_no_ve_pacientes_no_asignados(client, mock_supabase, auth_requerida, token_de):
    mock_supabase.set_table_mock("paciente", MockQueryBuilder(data={"id_medico": 9}))
    for ruta in ("/api/pacientes/registros/7", "/api/pacientes/perfil/7", "/api/registro/datosGlucosa/7"):
        assert _es_403(client.get(ruta, headers=token_de(*MEDICO))), ruta


def test_fallo_de_la_base_en_la_comprobacion_da_403(client, mock_supabase, auth_requerida, token_de):
    mock_supabase.set_table_mock("paciente", MockQueryBuilder(error=Exception("detalle interno de la base")))
    resp = client.get("/api/pacientes/registros/7", headers=token_de(*MEDICO))
    assert _es_403(resp)
    assert "detalle" not in resp.text


class FalloDeLaBase(Exception):
    pass


@pytest.mark.parametrize("ruta,plantilla", [
    ("/api/pacientes/registros/7", "/api/pacientes/registros/{idPaciente}"),
    ("/api/registro/datosGlucosa/7", "/api/registro/datosGlucosa/{idUsuario}"),
])
def test_fallo_de_la_base_se_registra_sin_datos(client, mock_supabase, auth_requerida, token_de, caplog, ruta, plantilla):
    mensaje_con_datos = "fila id_paciente=7 lucia@test.com glucosa 55 token-secreto"
    mock_supabase.set_table_mock("paciente", MockQueryBuilder(error=FalloDeLaBase(mensaje_con_datos)))
    encabezados = token_de(*MEDICO)
    with caplog.at_level(logging.WARNING, logger="app.core.auth_jwt"):
        assert _es_403(client.get(ruta, headers=encabezados))
    lineas = [r.getMessage() for r in caplog.records if r.name == "app.core.auth_jwt"]
    assert len(lineas) == 1
    assert "FalloDeLaBase" in lineas[0] and plantilla in lineas[0]
    for dato in ("id_paciente=7", "lucia@test.com", "55", "token-secreto", "/7", encabezados["Authorization"].split()[1]):
        assert dato not in lineas[0]


def test_fallo_de_la_base_en_contrasena_se_registra_sin_datos(client, mock_supabase, auth_requerida, caplog):
    mock_supabase.set_table_mock("usuario", MockQueryBuilder(error=FalloDeLaBase("u@test.com fila 15")))
    with caplog.at_level(logging.WARNING, logger="app.core.auth_jwt"):
        client.put("/usuario/15/password", json={"contrasena": "nueva12345"})
    lineas = [r.getMessage() for r in caplog.records if r.name == "app.core.auth_jwt"]
    assert lineas and "FalloDeLaBase" in lineas[0] and "/usuario/{id_usuario}/password" in lineas[0]
    assert "u@test.com" not in lineas[0] and "15" not in lineas[0]


def test_id_no_numerico_da_403(client, mock_supabase, auth_requerida, token_de):
    assert _es_403(client.get("/api/medicos/misPacientes/abc", headers=token_de(*MEDICO)))
    assert _es_403(client.get("/api/pacientes/registros/abc", headers=token_de(*PACIENTE)))


# ---- Cambio de contraseña ----

def _usuario(mock_supabase, rol):
    mock_supabase.set_table_mock("usuario", MockQueryBuilder(data=[
        {"id_usuario": 15, "rol": rol, "nombre_completo": "Usuario", "correo": "u@test.com"}]))


@pytest.mark.parametrize("rol_objetivo", ["paciente", "medico"])
def test_password_de_medico_o_paciente_exige_su_propio_token(client, mock_supabase, auth_requerida, token_de, rol_objetivo):
    _usuario(mock_supabase, rol_objetivo)
    cuerpo = {"contrasena": "nueva12345"}
    propio = (rol_objetivo, 15, 7)
    assert _es_401(client.put("/usuario/15/password", json=cuerpo))
    assert _es_401(client.put("/usuario/15/password", json=cuerpo, headers={"Authorization": "Bearer x"}))
    assert _es_403(client.put("/usuario/15/password", json=cuerpo, headers=token_de(rol_objetivo, 99, 99)))
    assert client.put("/usuario/15/password", json=cuerpo, headers=token_de(*propio)).status_code == 200


def test_password_de_administrador_sin_cambio(client, mock_supabase, auth_requerida):
    _usuario(mock_supabase, "administrador")
    assert client.put("/usuario/15/password", json={"contrasena": "nueva12345"}).status_code == 200


def test_password_sin_auth_required_sin_cambio(client, mock_supabase):
    _usuario(mock_supabase, "paciente")
    assert client.put("/usuario/15/password", json={"contrasena": "nueva12345"}).status_code == 200


# ---- Públicos y administración: sin cambio con AUTH_REQUIRED=true ----

@pytest.mark.parametrize("ruta", [
    "/health", "/metrics", "/api/medicos/ver", "/api/general/momentos", "/api/general/niveles",
    "/api/general/enfermedades", "/api/general/tratamientos", "/api/general/especialidades",
    "/api/general/auditoria", "/api/administradores/medicos/activos", "/api/administradores/pacientes/solicitantes",
    "/api/administradores/perfilAdmin/1",
])
def test_publicos_y_administracion_sin_token(client, mock_supabase, auth_requerida, ruta):
    assert client.get(ruta).status_code not in (401, 403)


@pytest.mark.parametrize("metodo,ruta,kwargs", [
    ("POST", "/api/login", {"json": {"correo": "x@test.com", "contrasena": "y"}}),
    ("POST", "/api/verify-otp", {"json": {"id_usuario": 1, "codigo": "000000"}}),
    ("POST", "/api/pacientes/registrarPaciente", {"data": {"nombre_completo": "C"}}),
    ("POST", "/api/medicos/registrar", {"data": {"nombre_completo": "D"}}),
    ("PUT", "/api/administradores/medico/activar/1", {"json": {"idAdmin": 1}}),
])
def test_login_registro_y_activacion_sin_token(client, mock_supabase, auth_requerida, metodo, ruta, kwargs):
    # login y verify-otp siguen respondiendo su propio 401 ante credenciales incorrectas; no el de la autenticación
    resp = client.request(metodo, ruta, **kwargs)
    assert not _es_401(resp) and not _es_403(resp)
    assert resp.json().get("error") not in (MENSAJE_NO_AUTENTICADO, MENSAJE_SIN_PERMISO)


# ---- Auditoría con la identidad del token y nada sensible en logs ni errores ----

class TablaAuditoria(MockQueryBuilder):
    def __init__(self):
        super().__init__(data=[])
        self.filas = []

    def insert(self, filas, *args, **kwargs):
        self.filas.extend(filas)
        return MockMutationBuilder([])


@pytest.mark.parametrize("requerida", [False, True])
def test_auditoria_toma_la_identidad_del_token(client, mock_supabase, token_de, monkeypatch, requerida):
    from app.core.config import settings
    monkeypatch.setattr(settings, "AUTH_REQUIRED", requerida)
    auditoria = TablaAuditoria()
    mock_supabase.set_table_mock("auditoria_endpoints", auditoria)
    mock_supabase.set_table_mock("registro_glucosa", MockQueryBuilder(data=[]))
    mock_supabase.set_table_mock("paciente", MockQueryBuilder(data={"id_medico": 8}))
    encabezados = token_de(*MEDICO)
    assert client.get("/api/pacientes/registros/7", headers=encabezados).status_code == 200
    fila = auditoria.filas[-1]
    assert (fila["id_usuario"], fila["rol"], fila["id_rol"]) == (20, "medico", 8)
    assert set(fila) == {"id_usuario", "rol", "id_rol", "endpoint", "operacion", "exito", "codigo_http", "ip_origen"}
    assert encabezados["Authorization"].split()[1] not in str(fila)


def test_auditoria_sin_token_deduce_como_antes(client, mock_supabase):
    auditoria = TablaAuditoria()
    mock_supabase.set_table_mock("auditoria_endpoints", auditoria)
    mock_supabase.set_table_mock("registro_glucosa", MockQueryBuilder(data=[]))
    mock_supabase.set_table_mock("paciente", MockQueryBuilder(data={"id_usuario": 15}))
    assert client.get("/api/pacientes/registros/7").status_code == 200
    fila = auditoria.filas[-1]
    assert (fila["rol"], fila["id_rol"]) == ("paciente", 7)


def test_ni_token_ni_correo_ni_glucosa_en_logs_ni_en_errores(client, mock_supabase, auth_requerida, token_de, caplog):
    caso = next(c for c in CASOS if c.nombre == "registrar_glucosa_paciente")
    _preparar(mock_supabase, caso)
    encabezados = token_de(*AJENO["paciente"])
    token = encabezados["Authorization"].split()[1]
    with caplog.at_level(logging.DEBUG):
        respuestas = [caso.enviar(client), caso.enviar(client, encabezados), caso.enviar(client, _token_vencido(*PACIENTE))]
    for resp in respuestas:
        assert resp.status_code in (401, 403)
        assert token not in resp.text and "105" not in resp.text and "@" not in resp.text
    assert token not in caplog.text
    assert "lucia@test.com" not in caplog.text
