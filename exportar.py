#!/usr/bin/env python3
"""Convierte la maqueta de DonaTrack (cliente-liviano) en archivos para GitHub Pages.

GitHub Pages solo entrega archivos: no puede correr Java. Este script recorre la aplicación
levantada con sus datos de ejemplo, como lo haría una persona, y guarda cada pantalla:

    /admin-donantes                  ->  admin-donantes.html
    /admin-donantes?estado=activo    ->  admin-donantes--estado-activo.html

Todas quedan en la misma carpeta y con enlaces relativos: el sitio anda en cualquier dirección.
Los formularios los resuelve demo/demo.js, que elige cuál de estos archivos mostrar.

Uso, con la aplicación levantada (ver README.md):
    python3 exportar.py --app http://localhost:8090 --salida sitio
"""

import argparse
import html
import html.parser
import itertools
import json
import pathlib
import re
import shutil
import sys
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

AQUI = pathlib.Path(__file__).resolve().parent

# Por dónde se empieza: el inicio de cada rol, y las pantallas a las que solo se llega enviando
# un formulario (el script no los envía: visita directamente la pantalla de "listo").
INICIOS = [
    "/", "/donante-inicio?cuenta=empresa", "/donante-inicio?cuenta=persona",
    "/entidad-inicio", "/admin-inicio",
    "/donante-perfil-guardado?mostrar=si",
    "/donante-perfil-guardado?seccion=datos", "/donante-perfil-guardado?seccion=avisos",
    "/entidad-perfil-guardado?seccion=datos", "/entidad-perfil-guardado?seccion=avisos",
    "/entidad-seguimiento-problema", "/admin-administradores-alta",
]
# El mapa pide estos archivos desde JavaScript, así que no aparecen en ningún enlace.
RECURSOS = ["/webjars/maplibre-gl/dist/maplibre-gl.js", "/webjars/maplibre-gl/dist/maplibre-gl.css"]
# Estas direcciones solo reciben envíos: no tienen una pantalla para guardar.
SIN_PANTALLA = {"logout", "admin-administradores-contrasena"}
# Se guarda cada filtro solo y de a pares. Con más, demo.js muestra lo más parecido y lo avisa.
FILTROS_JUNTOS = 2

ENLACE = re.compile(r'\b(href|src|action|formaction|hx-get|data-maplibre)="(/[^"]*)"')


class Filtros(html.parser.HTMLParser):
    """Junta, de cada formulario de búsqueda (GET), sus opciones: {campo: [valores]}."""

    def __init__(self):
        super().__init__()
        self.formularios = []
        self.actual = None

    def handle_starttag(self, etiqueta, atributos):
        a = dict(atributos)
        if etiqueta == "form":
            self.actual = None
            if a.get("method", "get").lower() == "get" and a.get("action"):
                self.actual = {"ruta": a["action"], "fijos": {}, "opciones": {}}
                self.formularios.append(self.actual)
        elif etiqueta == "input" and self.actual and a.get("name") and a.get("value"):
            if a.get("type") == "hidden":
                self.actual["fijos"][a["name"]] = a["value"]
            elif a.get("type") in ("radio", "checkbox"):
                self.actual["opciones"].setdefault(a["name"], []).append(a["value"])

    def handle_endtag(self, etiqueta):
        if etiqueta == "form":
            self.actual = None


def combinaciones(formulario):
    """Las direcciones que puede pedir un formulario de búsqueda, con hasta FILTROS_JUNTOS filtros."""
    fijos, opciones = formulario["fijos"], formulario["opciones"]
    juntos = 1 if fijos else FILTROS_JUNTOS
    for cuantos in range(1, juntos + 1):
        for campos in itertools.combinations(opciones, cuantos):
            for valores in itertools.product(*(opciones[c] for c in campos)):
                yield formulario["ruta"] + "?" + urllib.parse.urlencode({**fijos, **dict(zip(campos, valores))})


def partes(direccion):
    """'/x?b=2&a=1' -> ('x', {'a': '1', 'b': '2'}), sin los parámetros vacíos."""
    url = urllib.parse.urlsplit(direccion)
    return url.path.strip("/") or "index", dict(sorted(urllib.parse.parse_qsl(url.query)))


def nombre(ruta, parametros):
    """El archivo de una pantalla. demo.js arma el mismo nombre: si se cambia acá, cambiarlo allá."""
    limpio = lambda texto: re.sub(r"[^A-Za-z0-9-]+", "_", texto)
    return "--".join([ruta] + [f"{limpio(c)}-{limpio(v)}" for c, v in parametros.items()]) + ".html"


def pedir(app, direccion):
    """Devuelve (contenido, tipo). Las pantallas de error también se piden como las ve un navegador."""
    encabezados = {"Accept": "text/html,*/*"}
    if direccion.endswith("-recientes"):  # la lista de la campanita solo se la dan a HTMX
        encabezados["HX-Request"] = "true"
    pedido = urllib.request.Request(app + direccion, headers=encabezados)
    with urllib.request.urlopen(pedido, timeout=30) as respuesta:
        return respuesta.read(), respuesta.headers.get("Content-Type", "")


def abrir_notificaciones(app, texto):
    """En la campanita cada aviso es un formulario que el servidor redirige: se pone a dónde lleva."""

    def destino(m):
        pedido = urllib.request.Request(app + m.group(1), data=f"id={m.group(2)}".encode())
        with urllib.request.urlopen(pedido, timeout=30) as respuesta:
            return m.group(0).replace(m.group(1), respuesta.url.removeprefix(app))

    return re.sub(r'action="(/\w+-notificaciones-abrir)">\s*<input type="hidden" name="id" value="(\w+)">',
                  destino, texto)


def visitar(app, clave):
    """Pide una pantalla. Devuelve (clave, dirección, contenido, tipo, error)."""
    ruta, parametros = clave
    direccion = "/" + ("" if ruta == "index" else ruta)
    if parametros:
        direccion += "?" + urllib.parse.urlencode(parametros)
    try:
        return clave, direccion, *pedir(app, direccion), None
    except urllib.error.HTTPError as error:
        return clave, direccion, b"", "", error.code


def recorrer(app):
    """Visita todas las pantallas. Devuelve {(ruta, parámetros): html} y los recursos que usan."""
    pantallas, recursos, avisos = {}, set(RECURSOS), []
    pendientes, vistas = list(INICIOS), set()
    while pendientes:
        # De a tandas y de a pocas a la vez: es más rápido y no ahoga a la aplicación.
        tanda = set()
        for direccion in pendientes:
            ruta, parametros = partes(html.unescape(direccion))
            if ruta not in SIN_PANTALLA:
                tanda.add((ruta, tuple(parametros.items())))
        tanda = sorted(tanda - vistas)
        vistas.update(tanda)
        pendientes = []
        with ThreadPoolExecutor(max_workers=6) as equipo:
            respuestas = list(equipo.map(lambda clave: visitar(app, clave), tanda))
        for (ruta, parametros), direccion, contenido, tipo, error in respuestas:
            if error:
                avisos.append(f"{direccion}: {error}")
            elif "text/html" not in tipo:
                recursos.add(direccion)
            else:
                texto = abrir_notificaciones(app, contenido.decode("utf-8"))
                pantallas[(ruta, parametros)] = texto
                pendientes.extend(siguientes(texto, dict(parametros), recursos))
    return pantallas, recursos, avisos


def siguientes(texto, parametros, recursos):
    """Las direcciones a las que se puede ir desde una pantalla. De paso anota los recursos que usa."""
    direcciones = []
    for atributo, destino in ENLACE.findall(texto):
        if not re.match(r"/(css|js|img|fuentes|webjars)/", destino):
            direcciones.append(destino)
        elif atributo != "data-maplibre":
            recursos.add(destino)
    # Las notificaciones se marcan de a una: hay una pantalla por cada aviso marcado.
    for boton, aviso in re.findall(r'name="(marcar|no-leer)" value="([\w.:-]+)"', texto):
        destino = re.search(r'action="(/\w+-notificaciones-leidas)', texto).group(1)
        direcciones.append(f"{destino}?{'marcadas' if boton == 'marcar' else 'noLeidas'}={aviso}")
    filtros = Filtros()
    filtros.feed(texto)
    # Solo desde la pantalla sin filtros: las filtradas repiten el mismo formulario.
    for formulario in filtros.formularios:
        if set(parametros) == set(formulario["fijos"]):
            direcciones.extend(combinaciones(formulario))
    return direcciones


def mas_parecida(pantallas, ruta, parametros):
    """Si esa combinación no se guardó, la guardada que comparte más parámetros."""
    clave = (ruta, tuple(parametros.items()))
    if clave in pantallas:
        return clave
    candidatas = [k for k in pantallas if k[0] == ruta and set(k[1]) <= set(parametros.items())]
    return max(candidatas, key=lambda k: len(k[1]), default=None)


def adaptar(texto, pantallas, cartel):
    """Pasa los enlaces a relativos y agrega el cartel y el script de la demo."""

    def relativo(m):
        atributo, destino = m.group(1), html.unescape(m.group(2))
        if re.match(r"/(css|js|img|fuentes|webjars)/", destino) or urllib.parse.urlsplit(destino).path.endswith(".csv"):
            return f'{atributo}="{urllib.parse.urlsplit(destino).path[1:]}"'
        ruta, parametros = partes(destino)
        if ruta == "logout":
            ruta = "index"
        clave = mas_parecida(pantallas, ruta, parametros) or (ruta, ())
        ancla = urllib.parse.urlsplit(destino).fragment
        return f'{atributo}="{nombre(clave[0], dict(clave[1]))}{"#" + ancla if ancla else ""}"'

    texto = ENLACE.sub(relativo, texto)
    texto = texto.replace("</head>", '  <link rel="stylesheet" href="demo/demo.css">\n'
                          '  <script src="demo/paginas.js" defer></script>\n'
                          '  <script src="demo/demo.js" defer></script>\n</head>', 1)
    return re.sub(r'(<a class="saltar".*?</a>)', lambda m: m.group(1) + "\n" + cartel, texto, count=1)


def main():
    opciones = argparse.ArgumentParser(description="Exporta la maqueta de DonaTrack a archivos.")
    opciones.add_argument("--app", default="http://localhost:8090")
    opciones.add_argument("--salida", type=pathlib.Path, default=AQUI / "sitio")
    args = opciones.parse_args()

    pantallas, recursos, avisos = recorrer(args.app.rstrip("/"))

    shutil.rmtree(args.salida, ignore_errors=True)
    shutil.copytree(AQUI / "demo", args.salida / "demo")
    cartel = (AQUI / "demo" / "cartel.html").read_text("utf-8")
    (args.salida / "demo" / "cartel.html").unlink()

    nombres = []
    for (ruta, parametros), texto in pantallas.items():
        archivo = nombre(ruta, dict(parametros))
        nombres.append(archivo)
        (args.salida / archivo).write_text(adaptar(texto, pantallas, cartel), "utf-8")
    (args.salida / "demo" / "paginas.js").write_text(
        "// Lo escribe exportar.py: las pantallas que existen en la demo.\n"
        f"window.PAGINAS = new Set({json.dumps(sorted(nombres))});\n", "utf-8")

    # Los estilos se importan entre sí (@import, url()): se siguen hasta no encontrar nuevos.
    listos, pendientes = set(), list(recursos)
    while pendientes:
        direccion = pendientes.pop()
        recurso = urllib.parse.urlsplit(direccion).path
        if recurso in listos:
            continue
        listos.add(recurso)
        try:
            contenido, _ = pedir(args.app.rstrip("/"), direccion)
        except urllib.error.HTTPError as error:
            avisos.append(f"{recurso}: {error.code}")
            continue
        destino = args.salida / recurso[1:]
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_bytes(contenido)
        if recurso.endswith(".css"):
            for url in re.findall(r"""url\(["']?(?!data:|https?:|#|%23)([^"')]+)""", contenido.decode("utf-8")):
                pendientes.append(urllib.parse.urljoin(recurso, url))
    (args.salida / ".nojekyll").touch()

    print(f"{len(nombres)} pantallas y {len(listos)} recursos en {args.salida}")
    for aviso in avisos:
        print("  no se pudo guardar", aviso, file=sys.stderr)
    return 1 if avisos else 0


if __name__ == "__main__":
    sys.exit(main())
