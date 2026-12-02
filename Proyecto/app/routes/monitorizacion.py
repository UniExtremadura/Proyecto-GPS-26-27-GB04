"""Monitorización de la web con OpenTelemetry y Grafana Cloud (Práctica 5).

Envía a Grafana Cloud las tres señales de OpenTelemetry:
    métricas  -> Prometheus (grafanacloud-<stack>-prom), cada 10 segundos
    trazas    -> Tempo, una por petición
    logs      -> Loki, los mensajes de la web

Dos tipos de métricas:
    1. Las estándar de OpenTelemetry, que crea la instrumentación automática de Flask:
       http_server_request_duration_seconds_* con las etiquetas http_route,
       http_request_method y http_response_status_code (las que usa la guía de la práctica).
    2. Las propias de la tienda:
       hobbit_peticiones_en_curso   peticiones que se están atendiendo ahora
       hobbit_acciones_total        compras, logins, inscripciones... y si salieron bien o mal

Solo envía datos si existe OTEL_EXPORTER_OTLP_ENDPOINT, que se lee del archivo Proyecto/.env
(no se sube a GitHub porque lleva el token). Sin él, o en las pruebas, no envía nada
y la web funciona igual. Se registra solo como el resto de rutas, porque tiene un `bp`.
"""
import logging
import os
import socket
from pathlib import Path

from flask import Blueprint, g, request
from opentelemetry import metrics, trace
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
from opentelemetry.sdk.resources import Resource

bp = Blueprint("monitorizacion", __name__)

NOMBRE_SERVICIO = "hogar-del-hobbit"

# Acciones de negocio: (endpoint de Flask, método) -> nombre de la acción
ACCIONES = {
    ("usuarios.login", "POST"): "login",
    ("usuarios.registro", "POST"): "registro",
    ("cesta.anadir", "POST"): "anadir_cesta",
    ("pedidos.confirmar", "POST"): "compra",
    ("eventos.inscribirse", "POST"): "inscripcion_evento",
    ("foro.nuevo_tema", "POST"): "nuevo_tema_foro",
    ("foro.responder", "POST"): "respuesta_foro",
    ("contacto.contacto", "POST"): "contacto",
}

_estado = {"proveedor": None, "real": False}
_instrumentos = {}
registro = logging.getLogger("hogar_del_hobbit")


# ---------------------------------------------------------------- configuración

def _cargar_env(carpeta):
    """Lee Proyecto/.env (líneas CLAVE=valor) sin pisar las variables que ya existan."""
    archivo = Path(carpeta) / ".env"
    if not archivo.is_file():
        return
    for linea in archivo.read_text(encoding="utf-8").splitlines():
        linea = linea.strip()
        if not linea or linea.startswith("#") or "=" not in linea:
            continue
        clave, valor = linea.split("=", 1)
        os.environ.setdefault(clave.strip(), valor.strip().strip('"').strip("'"))


def _crear_instrumentos(proveedor):
    medidor = proveedor.get_meter("hogar_del_hobbit")
    _instrumentos["en_curso"] = medidor.create_up_down_counter(
        "hobbit_peticiones_en_curso", description="Peticiones que se están atendiendo ahora")
    _instrumentos["acciones"] = medidor.create_counter(
        "hobbit_acciones", description="Acciones de negocio y su resultado")


def configurar(lector=None):
    """Prepara las métricas propias. Con `lector` (pruebas) se usa ese lector; sin él, no se mide nada."""
    if _estado["proveedor"] is not None and not _estado["real"] and hasattr(_estado["proveedor"], "shutdown"):
        _estado["proveedor"].shutdown()
    if lector is None:
        proveedor = metrics.NoOpMeterProvider()
    else:
        proveedor = MeterProvider(metric_readers=[lector], resource=_recurso())
    _estado.update(proveedor=proveedor, real=False)
    _crear_instrumentos(proveedor)


def _recurso():
    """Quién envía los datos. Resource.create también lee OTEL_SERVICE_NAME y OTEL_RESOURCE_ATTRIBUTES."""
    os.environ.setdefault("OTEL_SERVICE_NAME", NOMBRE_SERVICIO)
    return Resource.create({
        # Cada miembro del equipo aparece como una instancia distinta en Grafana
        "service.instance.id": os.environ.get("MIEMBRO_EQUIPO") or socket.gethostname(),
    })


def _configurar_grafana(app):
    """Envía métricas, trazas y logs a Grafana Cloud por OTLP/HTTP. Solo una vez por proceso."""
    # Se importan aquí para que las pruebas no necesiten los exportadores
    from opentelemetry._logs import set_logger_provider
    from opentelemetry.exporter.otlp.proto.http._log_exporter import OTLPLogExporter
    from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.instrumentation.flask import FlaskInstrumentor
    from opentelemetry.sdk._logs import LoggerProvider, LoggingHandler
    from opentelemetry.sdk._logs.export import BatchLogRecordProcessor
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    if not _estado["real"]:
        # Los exportadores leen OTEL_EXPORTER_OTLP_ENDPOINT y OTEL_EXPORTER_OTLP_HEADERS del entorno,
        # y el lector, OTEL_METRIC_EXPORT_INTERVAL (10000 = cada 10 segundos)
        os.environ.setdefault("OTEL_METRIC_EXPORT_INTERVAL", "10000")
        recurso = _recurso()

        proveedor_metricas = MeterProvider(
            metric_readers=[PeriodicExportingMetricReader(OTLPMetricExporter())], resource=recurso)
        metrics.set_meter_provider(proveedor_metricas)

        proveedor_trazas = TracerProvider(resource=recurso)
        proveedor_trazas.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
        trace.set_tracer_provider(proveedor_trazas)

        proveedor_logs = LoggerProvider(resource=recurso)
        proveedor_logs.add_log_record_processor(BatchLogRecordProcessor(OTLPLogExporter()))
        set_logger_provider(proveedor_logs)
        manejador = LoggingHandler(level=logging.INFO, logger_provider=proveedor_logs)
        for nombre in ("hogar_del_hobbit", "werkzeug"):
            logger = logging.getLogger(nombre)
            if not logger.handlers:
                # Se siguen viendo los mensajes en el terminal, como siempre
                logger.addHandler(logging.StreamHandler())
            logger.addHandler(manejador)
            logger.setLevel(logging.INFO)

        _estado.update(proveedor=proveedor_metricas, real=True)
        _crear_instrumentos(proveedor_metricas)

    # Instrumentación automática de Flask: trazas y métricas http_server_request_duration_seconds
    FlaskInstrumentor().instrument_app(app)


@bp.record_once
def _al_registrar(estado):
    app = estado.app
    if app.config.get("TESTING"):
        # En las pruebas nunca se envía nada a Grafana
        configurar(app.config.get("METRICAS_LECTOR"))
        return
    _cargar_env(Path(app.root_path).parent)
    if os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT"):
        # Mismos nombres de métricas HTTP en Python, Node.js y Java (paso 4 de la guía)
        os.environ.setdefault("OTEL_SEMCONV_STABILITY_OPT_IN", "http")
        _configurar_grafana(app)
        print(f" * Monitorización activa: métricas, trazas y logs enviados a {os.environ['OTEL_EXPORTER_OTLP_ENDPOINT']}")
    elif not _estado["real"]:
        configurar()


# ---------------------------------------------------------------- medición

def _resultado(accion, respuesta):
    if respuesta.status_code >= 400:
        return "fallo"
    destino = respuesta.headers.get("Location", "")
    if accion == "compra" and "/pedidos/" not in destino:
        return "fallo"  # vuelve a la cesta o al checkout con un aviso
    if accion == "inscripcion_evento" and "/login" in destino:
        return "fallo"  # sin sesión iniciada
    return "ok"


@bp.before_app_request
def _empezar_medida():
    g._peticion_medida = True
    _instrumentos["en_curso"].add(1)


@bp.after_app_request
def _terminar_medida(respuesta):
    if not g.pop("_peticion_medida", False):
        return respuesta
    _instrumentos["en_curso"].add(-1)
    accion = ACCIONES.get((request.endpoint, request.method))
    if accion:
        resultado = _resultado(accion, respuesta)
        _instrumentos["acciones"].add(1, {"accion": accion, "resultado": resultado})
        # Queda en los logs de Grafana (Loki)
        registro.info("Acción %s: %s (HTTP %s)", accion, resultado, respuesta.status_code)
    if respuesta.status_code >= 500:
        registro.error("Error %s en %s %s", respuesta.status_code, request.method, request.path)
    return respuesta
