"""Genera tráfico de prueba contra la web para que el Dashboard de Grafana muestre actividad (Práctica 5).

Simula varios usuarios a la vez que navegan por la tienda, buscan, miran eventos y el foro,
inician sesión (bien y mal), compran y escriben al formulario de contacto. También pide alguna
página que no existe, para que se vean errores 404 en Grafana.

Uso (con la web ya arrancada en otra terminal):
    python generar_trafico.py                      # 3 usuarios durante 10 minutos
    python generar_trafico.py --usuarios 5 --minutos 30
    python generar_trafico.py --url http://127.0.0.1:5000

Solo usa la biblioteca estándar de Python: no hay que instalar nada.
Para pararlo antes de tiempo: Ctrl + C.
"""
import argparse
import http.cookiejar
import random
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter

BUSQUEDAS = ["dragon", "magic", "catan", "rol", "dados", "pokemon", "mazmorra", "zzz-no-existe"]
CATEGORIAS = ["cartas", "mesa", "rol", "categoria-inventada"]
METODOS_PAGO = ["tarjeta_demo", "transferencia_demo", "tienda_demo"]
CUENTAS = [("admin@hobbit.test", "Admin-Hobbit-2026"), ("moderador@hobbit.test", "Moderador-Hobbit-2026")]

contador = Counter()
bloqueo = threading.Lock()


class NoSeguirRedirecciones(urllib.request.HTTPRedirectHandler):
    """Deja ver el 302 tal cual (así cuenta como una petición, igual que en el navegador)."""

    def redirect_request(self, *args, **kwargs):
        return None


class Usuario:
    """Un visitante con sus propias cookies (su sesión y su cesta)."""

    def __init__(self, base):
        self.base = base.rstrip("/")
        self.galletas = http.cookiejar.CookieJar()
        self.abridor = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.galletas), NoSeguirRedirecciones())

    def pedir(self, ruta, datos=None):
        """Hace un GET (o un POST si hay datos) y devuelve (código, html, destino de la redirección)."""
        cuerpo = urllib.parse.urlencode(datos).encode() if datos is not None else None
        peticion = urllib.request.Request(self.base + ruta, data=cuerpo)
        try:
            with self.abridor.open(peticion, timeout=15) as respuesta:
                codigo, html, destino = respuesta.status, respuesta.read().decode("utf-8", "ignore"), ""
        except urllib.error.HTTPError as error:
            codigo, html, destino = error.code, error.read().decode("utf-8", "ignore"), error.headers.get("Location", "")
        except urllib.error.URLError as error:
            raise SystemExit(f"No se puede conectar con {self.base}: ¿has arrancado la web? ({error.reason})")
        with bloqueo:
            contador[codigo] += 1
        if destino.startswith(self.base):
            destino = destino[len(self.base):]
        return codigo, html, destino

    def seguir(self, ruta, datos=None):
        """Como el navegador: si hay redirección, pide también la página de destino."""
        codigo, html, destino = self.pedir(ruta, datos)
        if codigo in (301, 302, 303) and destino:
            return self.pedir(destino)
        return codigo, html, destino

    @staticmethod
    def con_csrf(html, datos):
        """Si el formulario lleva token CSRF (Flask-WTF), lo añade a los datos."""
        token = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html)
        if token:
            datos["csrf_token"] = token.group(1)
        return datos

    # -------------------------------------------------------- escenarios

    def mirar_tienda(self):
        _, html, _ = self.seguir("/")
        self.seguir("/catalogo")
        self.seguir(f"/catalogo/categoria/{random.choice(CATEGORIAS)}")
        self.seguir("/catalogo/buscar?" + urllib.parse.urlencode({"q": random.choice(BUSQUEDAS)}))

    def mirar_eventos(self):
        _, html, _ = self.seguir("/eventos")
        ids = re.findall(r'/eventos/(\d+)/inscribirse', html) or ["1"]
        self.seguir(f"/eventos/{random.choice(ids)}")

    def mirar_foro(self):
        _, html, _ = self.seguir("/foro")
        ids = re.findall(r'href="/foro/temas/(\d+)"', html) or ["1"]
        self.seguir(f"/foro/temas/{random.choice(ids)}")
        self.seguir("/faqs")

    def iniciar_sesion(self, bien=True):
        email, contrasena = random.choice(CUENTAS)
        _, html, _ = self.seguir("/login")
        datos = self.con_csrf(html, {"email": email, "contrasena": contrasena if bien else "contrasena-mal"})
        self.seguir("/login", datos)

    def comprar(self):
        if random.random() < 0.7:
            self.iniciar_sesion()
        _, html, _ = self.seguir("/catalogo")
        ids = re.findall(r'action="/cesta/anadir/(\d+)"', html)
        if not ids:
            return
        for id_producto in random.sample(ids, k=min(len(ids), random.randint(1, 3))):
            datos = self.con_csrf(html, {"cantidad": random.randint(1, 2)})
            self.seguir(f"/cesta/anadir/{id_producto}", datos)
        self.seguir("/cesta")
        _, html, _ = self.seguir("/cesta/checkout")
        codigo = re.search(r'name="codigo" value="([^"]+)"', html)
        if codigo:
            datos = self.con_csrf(html, {"codigo": codigo.group(1), "metodo_pago": random.choice(METODOS_PAGO)})
            self.seguir("/cesta/confirmar", datos)

    def inscribirse(self):
        self.iniciar_sesion()
        _, html, _ = self.seguir("/eventos")
        ids = re.findall(r'action="/eventos/(\d+)/inscribirse"', html)
        if ids:
            self.seguir(f"/eventos/{random.choice(ids)}/inscribirse", self.con_csrf(html, {}))

    def contactar(self):
        _, html, _ = self.seguir("/contacto")
        codigo = re.search(r'name="codigo" value="([^"]+)"', html)
        datos = {"nombre": "Visitante de prueba", "email": random.choice(["visita@hobbit.test", "correo-mal"]),
                 "asunto": "Consulta de prueba", "mensaje": "Mensaje generado para la monitorización."}
        if codigo:
            datos["codigo"] = codigo.group(1)
        self.seguir("/contacto", self.con_csrf(html, datos))

    def pagina_inexistente(self):
        self.seguir(random.choice(["/no-existe", "/catalogo/producto/999999", "/eventos/999999"]))


ESCENARIOS = [  # (escenario, peso): los más habituales salen más veces
    (Usuario.mirar_tienda, 30), (Usuario.mirar_eventos, 15), (Usuario.mirar_foro, 15),
    (Usuario.comprar, 12), (Usuario.inscribirse, 6), (lambda u: u.iniciar_sesion(bien=False), 6),
    (Usuario.contactar, 4), (Usuario.pagina_inexistente, 8), (lambda u: u.seguir("/salud"), 4),
]


def visitante(base, fin, numero):
    while time.time() < fin:
        usuario = Usuario(base)  # cada visita es un visitante nuevo, con la cesta vacía
        escenario = random.choices([e for e, _ in ESCENARIOS], weights=[p for _, p in ESCENARIOS])[0]
        escenario(usuario)
        time.sleep(random.uniform(0.3, 2.0))  # como una persona que lee la página


def main():
    parser = argparse.ArgumentParser(description="Genera tráfico de prueba contra El Hogar del Hobbit.")
    parser.add_argument("--url", default="http://127.0.0.1:5000", help="dirección de la web")
    parser.add_argument("--usuarios", type=int, default=3, help="usuarios simulados a la vez")
    parser.add_argument("--minutos", type=float, default=10, help="cuánto tiempo genera tráfico")
    args = parser.parse_args()

    Usuario(args.url).pedir("/salud")  # comprueba que la web está arrancada
    fin = time.time() + args.minutos * 60
    print(f"Generando tráfico contra {args.url} con {args.usuarios} usuarios durante {args.minutos:g} minutos. "
          "Ctrl + C para parar.")
    hilos = [threading.Thread(target=visitante, args=(args.url, fin, n), daemon=True) for n in range(args.usuarios)]
    for hilo in hilos:
        hilo.start()
    try:
        while any(h.is_alive() for h in hilos):
            time.sleep(30)
            with bloqueo:
                print(f"{time.strftime('%H:%M:%S')}  peticiones: {sum(contador.values())}  por código: {dict(contador)}")
    except KeyboardInterrupt:
        print("\nParado a mano.")
    print(f"Total: {sum(contador.values())} peticiones. Por código: {dict(sorted(contador.items()))}")


if __name__ == "__main__":
    main()
