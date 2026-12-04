"""
Métricas Prometheus (ADR-0012): formato, privacidad de las etiquetas y apagado con METRICS_ENABLED.
Usa una aplicación mínima propia para no depender de la configuración del servicio.
"""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.metricas import instalar_metricas


def _aplicacion() -> FastAPI:
    aplicacion = FastAPI()

    @aplicacion.get("/elementos/{identificador}")
    def elemento(identificador: str):
        return {"ok": True}

    @aplicacion.get("/health")
    def salud():
        return {"status": "ok"}

    assert instalar_metricas(aplicacion) is True
    return aplicacion


def test_metrics_responde_en_formato_prometheus():
    respuesta = TestClient(_aplicacion()).get("/metrics")

    assert respuesta.status_code == 200
    assert respuesta.headers["content-type"].startswith("text/plain")
    assert "# HELP glucotracker_http_requests_total" in respuesta.text


def test_la_ruta_es_la_plantilla_y_nunca_el_valor_real():
    cliente = TestClient(_aplicacion())
    cliente.get("/elementos/paciente-123-secreto")

    texto = cliente.get("/metrics").text

    assert 'ruta="/elementos/{identificador}"' in texto
    assert 'estado="200"' in texto
    assert "paciente-123-secreto" not in texto


def test_las_rutas_inexistentes_se_agrupan_sin_exponer_la_ruta():
    cliente = TestClient(_aplicacion())
    cliente.get("/no/existe/dato-privado-456")

    texto = cliente.get("/metrics").text

    assert 'ruta="no_encontrada"' in texto
    assert 'estado="404"' in texto
    assert "dato-privado-456" not in texto


def test_health_y_metrics_no_se_cuentan():
    cliente = TestClient(_aplicacion())
    cliente.get("/health")
    cliente.get("/metrics")

    texto = cliente.get("/metrics").text

    assert 'ruta="/health"' not in texto
    assert 'ruta="/metrics"' not in texto


def test_con_metrics_enabled_false_no_hay_endpoint(monkeypatch):
    monkeypatch.setenv("METRICS_ENABLED", "false")
    aplicacion = FastAPI()

    assert instalar_metricas(aplicacion) is False
    assert TestClient(aplicacion).get("/metrics").status_code == 404


def test_el_servicio_real_expone_metrics():
    from app.main import app

    respuesta = TestClient(app).get("/metrics")

    assert respuesta.status_code == 200
    assert "glucotracker_http_requests_total" in respuesta.text


def test_las_consultas_se_cuentan_por_resultado_sin_el_texto(monkeypatch):
    from app.main import app

    monkeypatch.setenv("NLP_PROVIDER", "fake")
    monkeypatch.setenv("CHATBOT_REQUIRE_AUTH", "false")
    texto = "Consulta privada de prueba: mi glucosa marca 64 mg/dL"
    cliente = TestClient(app)

    assert cliente.post("/api/chatbot/consulta", json={"texto": texto}).status_code == 200
    assert cliente.post("/api/chatbot/consulta", json={"texto": "   "}).status_code == 422
    salida = cliente.get("/metrics").text

    assert 'glucotracker_chatbot_consultas_total{resultado="ok"}' in salida
    assert 'glucotracker_chatbot_consultas_total{resultado="entrada_invalida"}' in salida
    assert texto not in salida
    assert "64 mg/dL" not in salida
