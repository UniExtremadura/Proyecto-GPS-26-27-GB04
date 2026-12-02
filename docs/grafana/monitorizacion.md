# Monitorización con Grafana Cloud (Práctica 5)

La web envía **métricas, trazas y logs** a Grafana Cloud con OpenTelemetry. El proceso completo está en la Wiki, página «Monitorización con Grafana».

## Archivos

| Archivo | Para qué sirve |
|---|---|
| `Proyecto/app/routes/monitorizacion.py` | Activa OpenTelemetry al arrancar: instrumentación automática de Flask, métricas propias y envío a Grafana Cloud. Se registra solo, como el resto de rutas |
| `Proyecto/tests/test_monitorizacion.py` | 8 pruebas que comprueban las métricas propias sin enviar nada a Grafana |
| `Proyecto/generar_trafico.py` | Simula varios usuarios navegando, comprando e iniciando sesión |
| `Proyecto/.env.example` | Plantilla del archivo `.env`, que lleva el token y no se sube a GitHub |
| `docs/grafana/dashboard-hogar-del-hobbit.json` | Dashboard exportado, con 11 paneles |

## Qué se envía

| Señal | Dónde se ve | Contenido |
|---|---|---|
| Métricas | `grafanacloud-<stack>-prom` | `http_server_request_duration_seconds_*` con `http_route`, `http_request_method` y `http_response_status_code`. Propias: `hobbit_acciones_total{accion,resultado}` y `hobbit_peticiones_en_curso` |
| Trazas | `grafanacloud-<stack>-traces` | Una por petición, con el nombre de la ruta |
| Logs | `grafanacloud-<stack>-logs` | Peticiones del servidor y acciones de los usuarios, con `service_name="hogar-del-hobbit"` |

Todas llevan `job="hogar-del-hobbit"` e `instance` con el nombre del miembro del equipo (`MIEMBRO_EQUIPO` en `.env`).

## Uso

```powershell
cd Proyecto
copy .env.example .env      # y pegar el endpoint y la cabecera de Grafana Cloud
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python run.py
# en otro terminal, también dentro de Proyecto
.venv\Scripts\python generar_trafico.py --usuarios 3 --minutos 15
```

Sin `.env`, la web y las pruebas funcionan igual y no se envía nada. La instrumentación se activa dentro de la web, así que funciona también con el modo debug de Flask.
