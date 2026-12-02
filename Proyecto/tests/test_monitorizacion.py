"""Pruebas de la monitorización con OpenTelemetry (Práctica 5).

Usan un lector en memoria: comprueban qué métricas propias se generarían sin enviar nada a Grafana.
Las métricas HTTP estándar las crea la instrumentación de OpenTelemetry para Flask, que solo se activa con .env.
"""
import os

import pytest
from opentelemetry.sdk.metrics.export import InMemoryMetricReader

from app import create_app
from app.routes import monitorizacion


@pytest.fixture
def lector():
    return InMemoryMetricReader()


@pytest.fixture
def cliente(tmp_path, lector):
    app = create_app({
        "TESTING": True,
        "DATABASE": str(tmp_path / "pruebas.sqlite"),
        "METRICAS_LECTOR": lector,
        "WTF_CSRF_ENABLED": False,  # por si la web usa Flask-WTF, igual que en conftest.py
    })
    yield app.test_client()
    monitorizacion.configurar()  # las demás pruebas vuelven a no medir nada


def _puntos(lector, nombre):
    datos = lector.get_metrics_data()
    if datos is None:
        return []
    return [punto
            for recurso in datos.resource_metrics
            for ambito in recurso.scope_metrics
            for metrica in ambito.metrics if metrica.name == nombre
            for punto in metrica.data.data_points]


def _valor(lector, nombre, **atributos):
    return sum(p.value for p in _puntos(lector, nombre)
               if all(p.attributes.get(k) == v for k, v in atributos.items()))


def test_no_quedan_peticiones_en_curso_al_terminar(cliente, lector):
    cliente.get("/")
    cliente.get("/faqs")
    cliente.get("/no-existe")
    assert len(_puntos(lector, "hobbit_peticiones_en_curso")) == 1
    assert _valor(lector, "hobbit_peticiones_en_curso") == 0


def test_cuenta_logins_correctos_y_fallidos(cliente, lector):
    cliente.post("/login", data={"email": "admin@hobbit.test", "contrasena": "mal"})
    cliente.post("/login", data={"email": "admin@hobbit.test", "contrasena": "Admin-Hobbit-2026"})
    assert _valor(lector, "hobbit_acciones", accion="login", resultado="fallo") == 1
    assert _valor(lector, "hobbit_acciones", accion="login", resultado="ok") == 1


def test_compra_con_la_cesta_vacia_cuenta_como_fallo(cliente, lector):
    cliente.post("/cesta/confirmar", data={"metodo_pago": "tarjeta_demo", "codigo": "X"})
    assert _valor(lector, "hobbit_acciones", accion="compra", resultado="fallo") == 1


def test_inscripcion_sin_sesion_cuenta_como_fallo(cliente, lector):
    cliente.post("/eventos/1/inscribirse")
    assert _valor(lector, "hobbit_acciones", accion="inscripcion_evento", resultado="fallo") == 1


def test_las_paginas_normales_no_cuentan_como_accion(cliente, lector):
    cliente.get("/catalogo")
    cliente.get("/login")
    assert _puntos(lector, "hobbit_acciones") == []


def test_sin_lector_no_se_mide_nada_y_la_web_funciona(client):
    # La app normal de las pruebas (conftest) no tiene lector: la web responde igual
    assert client.get("/salud").status_code == 200


def test_las_pruebas_nunca_activan_el_envio_a_grafana(cliente):
    assert monitorizacion._estado["real"] is False


def test_lee_el_archivo_env_sin_pisar_variables(tmp_path, monkeypatch):
    (tmp_path / ".env").write_text("# comentario\nPRUEBA_HOBBIT_A=uno\nPRUEBA_HOBBIT_B=\"dos\"\n", encoding="utf-8")
    monkeypatch.setenv("PRUEBA_HOBBIT_A", "ya_estaba")
    monkeypatch.delenv("PRUEBA_HOBBIT_B", raising=False)
    monitorizacion._cargar_env(tmp_path)
    assert os.environ["PRUEBA_HOBBIT_A"] == "ya_estaba"
    assert os.environ["PRUEBA_HOBBIT_B"] == "dos"
    monkeypatch.delenv("PRUEBA_HOBBIT_B")
