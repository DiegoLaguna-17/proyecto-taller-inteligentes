"""
Aislamiento del backend de negocio (design.md 1.6.0, ADR-0001, ADR-0006, ADR-0008).

El ML (backend/ml_service) y el chatbot (backend/nlp_service) son servicios
independientes: el backend no los incluye ni los importa, no expone
POST /api/riesgo/hipoglucemia, y sus dependencias declaradas cubren lo que
importa su codigo (sin librerias de ML). Ejecutar desde backend/:

    PYTHONPATH=. python -m pytest tests
"""
import re
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import app

BACKEND = Path(__file__).resolve().parents[1]
APP_DIR = BACKEND / "app"

# Nombre de import -> nombre del paquete en requirements.txt
PAQUETE_DE_IMPORT = {
    "dotenv": "python-dotenv",
    "pydantic_settings": "pydantic-settings",
    "jwt": "pyjwt",
}
LIBRERIAS_DE_ML = ("scikit-learn", "sklearn", "pandas", "numpy", "scipy", "imbalanced-learn", "imblearn", "joblib", "openpyxl")


def _requirements(nombre: str) -> list:
    paquetes = []
    for linea in (BACKEND / nombre).read_text(encoding="utf-8").splitlines():
        linea = linea.strip()
        if not linea or linea.startswith(("#", "-")):
            continue
        paquetes.append(re.split(r"[\[<>=!~ ]", linea, maxsplit=1)[0].lower())
    return paquetes


def _imports_de_terceros() -> set:
    encontrados = set()
    for ruta in APP_DIR.rglob("*.py"):
        for modulo in re.findall(r"^\s*(?:from|import)\s+([A-Za-z_][\w]*)", ruta.read_text(encoding="utf-8"), re.MULTILINE):
            if modulo != "app" and modulo not in sys.stdlib_module_names:
                encontrados.add(modulo)
    return encontrados


def test_el_backend_arranca_y_health_responde_200():
    respuesta = TestClient(app).get("/health")

    assert respuesta.status_code == 200
    assert respuesta.json() == {"status": "ok", "service": "glucotracker-backend"}


def test_el_backend_no_expone_el_endpoint_de_riesgo():
    cliente = TestClient(app)

    assert cliente.post("/api/riesgo/hipoglucemia", json={}).status_code == 404
    assert not any("riesgo" in ruta.path for ruta in app.routes if hasattr(ruta, "path"))


def test_no_quedan_restos_del_modulo_de_ml_en_el_backend():
    assert not (APP_DIR / "ml").exists()
    assert not (APP_DIR / "test_ml.sh").exists()
    assert not (BACKEND / "data" / "raw").exists()
    for ruta in list(APP_DIR.rglob("*.py")) + list(Path(__file__).parent.glob("*.py")):
        if ruta.name == Path(__file__).name:
            continue
        texto = ruta.read_text(encoding="utf-8")
        assert "has_ml_riesgo" not in texto, ruta.name
        assert not re.search(r"^\s*(?:from|import)\s+app\.ml\b", texto, re.MULTILINE), ruta.name


def test_el_backend_no_importa_los_servicios_independientes():
    ofensores = []
    for ruta in APP_DIR.rglob("*.py"):
        texto = ruta.read_text(encoding="utf-8")
        if re.search(r"^\s*(?:from|import)\s+(?:ml_service|nlp_service)\b", texto, re.MULTILINE):
            ofensores.append(ruta.name)

    assert ofensores == []
    assert not any(nombre in sys.modules for nombre in ("ml_service", "nlp_service"))


def test_los_servicios_independientes_no_importan_el_backend():
    ofensores = []
    for servicio in ("ml_service", "nlp_service"):
        for ruta in (BACKEND / servicio / "app").rglob("*.py"):
            if re.search(r"^\s*(?:from|import)\s+(?:backend|ml_service|nlp_service)\b", ruta.read_text(encoding="utf-8"), re.MULTILINE):
                ofensores.append(f"{servicio}/{ruta.name}")

    assert ofensores == []


def test_requirements_cubren_todos_los_imports_de_terceros_del_backend():
    declarados = set(_requirements("requirements.txt"))

    faltantes = sorted(
        PAQUETE_DE_IMPORT.get(modulo, modulo).replace("_", "-").lower()
        for modulo in _imports_de_terceros()
        if PAQUETE_DE_IMPORT.get(modulo, modulo).replace("_", "-").lower() not in declarados
    )

    assert faltantes == [], f"imports sin declarar en requirements.txt: {faltantes}"


def test_requirements_sin_librerias_de_ml_ni_paquetes_de_prueba():
    declarados = set(_requirements("requirements.txt")) | set(_requirements("requirements-dev.txt"))

    assert not [p for p in LIBRERIAS_DE_ML if p in declarados]
    assert "pytest" not in _requirements("requirements.txt")  # las pruebas van en requirements-dev.txt


def test_requirements_sin_paquetes_repetidos():
    for nombre in ("requirements.txt", "requirements-dev.txt"):
        paquetes = _requirements(nombre)
        assert len(paquetes) == len(set(paquetes)), nombre


def test_requirements_con_versiones_exactas():
    for linea in (BACKEND / "requirements.txt").read_text(encoding="utf-8").splitlines():
        if linea.strip():
            assert "==" in linea, f"version no fijada: {linea}"


@pytest.mark.parametrize("nombre", ["requirements.txt", "requirements-dev.txt", ".env.example"])
def test_archivos_de_configuracion_terminan_en_salto_de_linea(nombre):
    assert (BACKEND / nombre).read_bytes().endswith(b"\n")


# Variables del CLIENTE del servicio de ML que el backend sí lee (ADR-0011). Las del propio servicio de ML
# (ML_MODELO, ML_ARTEFACTOS_DIR, ML_LOG_LEVEL, ML_ENABLE_DOCS) y las del NLP siguen sin ir en el .env del backend.
VARIABLES_CLIENTE_ML = {"ML_ENABLED", "ML_URL", "ML_TIMEOUT", "ML_DURACION_DEFECTO_ANIOS"}


def test_env_example_declara_las_variables_que_lee_config():
    variables = set(re.findall(r"^([A-Z_]+)=", (BACKEND / ".env.example").read_text(encoding="utf-8"), re.MULTILINE))
    texto_config = (APP_DIR / "core" / "config.py").read_text(encoding="utf-8")
    leidas = set(re.findall(r'(?:os\.getenv|_bool_env|_float_env|_int_env)\("([A-Z_]+)"', texto_config))

    assert leidas <= variables, f"variables de config.py que faltan en .env.example: {sorted(leidas - variables)}"
    assert VARIABLES_CLIENTE_ML <= variables
    assert not [v for v in variables if v.startswith(("NLP_", "CHATBOT_"))]  # esas son de sus servicios
    assert not [v for v in variables if v.startswith("ML_") and v not in VARIABLES_CLIENTE_ML]  # solo las del cliente


def test_el_cliente_de_ml_solo_usa_http_y_no_importa_el_servicio_de_ml():
    texto = (APP_DIR / "services" / "ml_client.py").read_text(encoding="utf-8")
    assert "import httpx" in texto
    assert not re.search(r"^\s*(?:from|import)\s+(?:ml_service|app\.ml)", texto, re.MULTILINE)
    for libreria in LIBRERIAS_DE_ML:
        assert not re.search(rf"^\s*(?:from|import)\s+{libreria}", texto, re.MULTILINE), libreria


def _leer_compose() -> str:
    """docker-compose.yml vive en la raiz del repo, fuera de la imagen de pruebas (contexto backend/).
    En el contenedor la prueba se omite; el CI la ejecuta fuera del contenedor (job aislamiento-compose)."""
    ruta = BACKEND.parent / "docker-compose.yml"
    if not ruta.exists():
        pytest.skip("docker-compose.yml no esta en la imagen de pruebas (se verifica en el CI fuera del contenedor)")
    return ruta.read_text(encoding="utf-8")


def _bloque_compose(servicio: str) -> str:
    compose = _leer_compose()
    m = re.search(rf"^  {servicio}:\n(.*?)(?=^  \S|^\S)", compose, re.MULTILINE | re.DOTALL)
    assert m, servicio
    return m.group(1)


def test_el_ml_no_publica_puertos_y_solo_esta_en_la_red_interna():
    ml = _bloque_compose("ml_service")
    assert not re.search(r"^\s+ports:", ml, re.MULTILINE)  # sin ports publicados
    assert "networks:[red_ml]" in ml.replace(" ", "")
    compose = _leer_compose()
    assert re.search(r"red_ml:\s*\n\s+internal: true", compose)  # red sin salida ni acceso desde el host
    backend = _bloque_compose("backend")
    assert "red_ml" in backend and "ML_URL: http://ml_service:8002" in backend
    assert "ML_ENABLED" not in re.sub(r"#.*", "", backend)  # se activa en backend/.env, no en Compose

# --- HTTPS con Caddy (ADR-0017, TASK-079a) -------------------------------------------------------------------------

IP_CADDY = "10.250.250.2"
UPSTREAMS_PERMITIDOS = {"backend:8000", "nlp_service:8001"}


def _leer_caddyfile() -> str:
    ruta = BACKEND.parent / "deploy" / "caddy" / "Caddyfile"
    if not ruta.exists():
        pytest.skip("deploy/caddy/Caddyfile no esta en la imagen de pruebas (se verifica en el CI fuera del contenedor)")
    return ruta.read_text(encoding="utf-8")


def _servicios_compose() -> dict:
    compose = _leer_compose()
    seccion = compose[compose.index("\nservices:\n"): compose.index("\nnetworks:\n")]
    nombres = re.findall(r"^  ([a-z_]+):\n", seccion, re.MULTILINE)
    return {nombre: _bloque_compose(nombre) for nombre in nombres}


def _sitios_caddy() -> dict:
    """Bloques de sitio del Caddyfile: {host: cuerpo}. El bloque global (sin nombre) se omite."""
    texto = "\n".join(l for l in _leer_caddyfile().splitlines() if not l.lstrip().startswith("#"))
    return dict(re.findall(r"^([a-z0-9.-]+\.[a-z]+) \{\n(.*?)^\}", texto, re.MULTILINE | re.DOTALL))


def test_caddy_va_en_el_perfil_https_con_imagen_fijada_volumenes_y_reinicio():
    caddy = _bloque_compose("caddy")
    assert "profiles: [https]" in caddy
    imagen = re.search(r"image:\s*(\S+)", caddy).group(1)
    assert re.fullmatch(r"caddy:\d+\.\d+\.\d+(-alpine)?", imagen), imagen  # version exacta, nunca latest
    assert "caddy_datos:/data" in caddy and "caddy_config:/config" in caddy  # certificados persistentes
    assert re.search(r"^volumes:\n(?:  .*\n)*  caddy_datos:", _leer_compose(), re.MULTILINE)
    assert "restart: unless-stopped" in caddy
    assert '"80:80"' in caddy and '"443:443"' in caddy


def test_caddy_no_esta_en_red_ml_y_red_proxy_solo_tiene_caddy_backend_y_nlp():
    servicios = _servicios_compose()
    assert "red_ml" not in servicios["caddy"]
    assert re.search(rf"red_proxy:\s*\n\s+ipv4_address: {re.escape(IP_CADDY)}", servicios["caddy"])
    en_red_proxy = {n for n, bloque in servicios.items() if "red_proxy" in bloque}
    assert en_red_proxy == {"caddy", "backend", "nlp_service"}
    compose = _leer_compose()
    assert re.search(r"red_proxy:\n(?:\s+#.*\n)*\s+ipam:\n\s+config:\n\s+- subnet: 10\.250\.250\.0/29", compose)
    assert not re.search(r"red_proxy:\s*\n\s+internal: true", compose)  # caddy necesita salida para ACME


def test_el_ml_sigue_sin_puertos_y_sin_pasar_por_caddy():
    servicios = _servicios_compose()
    assert not re.search(r"^\s+ports:", servicios["ml_service"], re.MULTILINE)
    assert "red_proxy" not in servicios["ml_service"]
    texto = _leer_caddyfile()
    assert "ml_service" not in texto and "8002" not in texto


def test_el_caddyfile_solo_hace_proxy_al_backend_y_al_chatbot():
    sitios = _sitios_caddy()
    assert set(sitios) == {"api.apiglucotracker.com", "chatbot.apiglucotracker.com"}
    upstreams = set(re.findall(r"reverse_proxy\s+(\S+)", _leer_caddyfile()))
    assert upstreams == UPSTREAMS_PERMITIDOS
    assert "backend:8000" in sitios["api.apiglucotracker.com"]
    assert "nlp_service:8001" in sitios["chatbot.apiglucotracker.com"]


def test_el_caddyfile_bloquea_metrics_en_cada_host():
    for host, cuerpo in _sitios_caddy().items():
        assert re.search(r"@metrics path /metrics /metrics/\*", cuerpo), host
        assert re.search(r"handle @metrics \{\s*respond 404\s*\}", cuerpo), host


def test_el_caddyfile_no_tiene_secretos_ni_registro_de_accesos_ni_confia_en_cabeceras():
    codigo = "\n".join(l for l in _leer_caddyfile().splitlines() if not l.lstrip().startswith("#"))
    assert not re.search(r"\bemail\b|@[a-z0-9-]+\.[a-z]", codigo, re.IGNORECASE)  # sin correo ACME
    assert not re.search(r"(?i)(password|secret|token|api[_-]?key|basicauth|basic_auth)", codigo)
    assert "{$" not in codigo and "{env." not in codigo  # nada leido del entorno
    assert not re.search(r"^\s*log\b", codigo, re.MULTILINE)  # sin IPs ni rutas en logs (NFR-001)
    assert "trusted_proxies" not in codigo  # Caddy ignora el X-Forwarded-For que mande el cliente
    assert "Strict-Transport-Security" not in codigo  # cabeceras: otro bloque de TASK-079


def test_forwarded_allow_ips_es_fijo_y_coincide_con_la_ip_de_caddy():
    servicios = _servicios_compose()
    for nombre in ("backend", "nlp_service"):
        m = re.search(r"^\s+FORWARDED_ALLOW_IPS:\s*(.+)$", servicios[nombre], re.MULTILINE)
        assert m, nombre
        valor = m.group(1).strip().strip('"').strip("'")
        assert "$" not in valor, nombre  # valor fijo: ni el .env ni la raiz lo cambian
        assert "*" not in valor, nombre
        assert set(valor.split(",")) == {"127.0.0.1", IP_CADDY}, nombre


def test_environment_gana_a_env_file_en_compose(tmp_path):
    """Un FORWARDED_ALLOW_IPS="*" en el env_file no sustituye el valor fijo de environment (docker compose config)."""
    import json
    import shutil
    import subprocess

    if not shutil.which("docker"):
        pytest.skip("docker no esta disponible")
    (tmp_path / "servicio.env").write_text("FORWARDED_ALLOW_IPS=*\n", encoding="utf-8")
    (tmp_path / "compose.yml").write_text(
        "services:\n"
        "  s:\n"
        "    image: busybox\n"
        "    env_file: [servicio.env]\n"
        "    environment:\n"
        f'      FORWARDED_ALLOW_IPS: "127.0.0.1,{IP_CADDY}"\n',
        encoding="utf-8",
    )
    r = subprocess.run(
        ["docker", "compose", "-f", "compose.yml", "config", "--format", "json"],
        cwd=tmp_path, capture_output=True, text=True, timeout=60,
    )
    if r.returncode != 0:
        pytest.skip("docker compose no esta disponible")
    entorno = json.loads(r.stdout)["services"]["s"]["environment"]
    assert entorno["FORWARDED_ALLOW_IPS"] == f"127.0.0.1,{IP_CADDY}"
