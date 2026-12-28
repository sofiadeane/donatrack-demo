#!/usr/bin/env python3
"""Guarda DonaTrack, con los datos de su seeder, como archivos para GitHub Pages.

GitHub Pages solo entrega archivos: no puede correr los servicios ni las bases. Este script entra
a la aplicación levantada con una cuenta de cada rol, la recorre como lo haría una persona y guarda
cada pantalla:

    /admin-donantes                  ->  admin-donantes.html
    /admin-donantes?estado=activo    ->  admin-donantes--estado-activo.html

Todas quedan en la misma carpeta y con enlaces relativos: el sitio anda en cualquier dirección.
Los formularios los resuelve demo/demo.js, que elige cuál de estos archivos mostrar.

ATENCIÓN: al final envía formularios de verdad (aprueba, publica, registra) para guardar cómo
responde DonaTrack. Usarlo solo contra una base de prueba recién sembrada.

Uso, con la aplicación levantada y sembrada (ver README.md):
    DEMO_PASSWORD=... AUTH_ADMIN_EMAIL=... AUTH_ADMIN_PASSWORD=... python3 exportar.py
"""

import argparse
import datetime
import hashlib
import html
import html.parser
import http.cookiejar
import itertools
import json
import os
import pathlib
import re
import shutil
import sys
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

AQUI = pathlib.Path(__file__).resolve().parent

INICIOS = ["/", "/donante-inicio", "/entidad-inicio", "/admin-inicio"]
# Con qué cuenta del seeder se mira cada área: "/donante-..." es la de la donante. El resto, sin cuenta.
CUENTAS = {
    "donante": ("lucia.fernandez@demo.donatrack.test", "DEMO_PASSWORD"),
    "entidad": ("comedor.lospibes@demo.donatrack.test", "DEMO_PASSWORD"),
    "admin": ("AUTH_ADMIN_EMAIL", "AUTH_ADMIN_PASSWORD"),
}
# El mapa pide estos archivos desde JavaScript, así que no aparecen en ningún enlace.
RECURSOS = ["/webjars/maplibre-gl/dist/maplibre-gl.js", "/webjars/maplibre-gl/dist/maplibre-gl.css"]
# El ingreso, el registro y la contraseña los maneja Keycloak: en la demo los reemplaza esta pantalla.
INGRESAR = "publico-ingresar"

# Orden, filtros y páginas se multiplican entre sí. Se guarda cada filtro solo, con todas sus
# páginas, y de a pares únicamente estos. Con más, demo.js muestra lo más parecido y lo avisa.
SE_COMBINAN = {"estado", "categoria", "tipo"}
# Eligen qué parte de la pantalla se ve: no cuentan como filtros.
PARTES = {"pestana", "vista", "ver", "tema", "pagina"}
# Señalan una cosa puntual. Si falta la combinación exacta, importa más mostrar esa cosa.
FICHAS = {"donacion", "donante", "entidad", "camion", "entrega", "necesidad", "abierta"}

HOY = datetime.date.today()
DIRECCION = {"calle": "Av. Rivadavia", "altura": "4800", "localidad": "CABA",
             "provincia": "Buenos Aires", "pais": "Argentina"}
# Un envío de cada tipo: (pantalla, a dónde envía, lo que se completa a mano). None: el campo tiene
# que estar, pero se deja como viene.
ENVIOS = [
    ("publico-contacto", "publico-contacto-enviado",
     {"correo": "ana@demo.donatrack.test", "mensaje": "Quiero donar abrigo. ¿Cómo hago?"}),
    ("donante-notificaciones", "donante-notificaciones-leidas", {}),
    ("donante-perfil", "donante-perfil-guardado", {}),
    ("entidad-notificaciones", "entidad-notificaciones-leidas", {}),
    ("entidad-perfil", "entidad-perfil-guardado", {}),
    ("entidad-necesidades", "entidad-necesidades-cambiada", {}),
    ("entidad-necesidades", "entidad-necesidades-baja", {}),
    ("entidad-necesidades-publicar", "entidad-necesidades-publicada",
     {"cuanto": "40", "motivo": "Para la merienda de los chicos.", "hasta": str(HOY + datetime.timedelta(60))}),
    ("entidad-seguimiento-confirmar", "entidad-seguimiento-sellada", {"remito": "R-0001"}),
    ("admin-notificaciones", "admin-notificaciones-leidas", {}),
    ("admin-asignaciones", "admin-asignaciones-descartada", {"motivo": "Queda lejos del depósito."}),
    ("admin-asignaciones", "admin-asignaciones-aprobada", {}),
    ("admin-asignaciones", "admin-asignaciones-corrida", {}),
    ("admin-camiones", "admin-camiones-agregado",
     {"patente": "AG 482 KD", "capacidadKG": "3500", "capacidadVolumen": "18", "altura": "2.4"}),
    ("admin-camiones", "admin-camiones-deshabilitado", {"motivo": "Va al taller."}),
    ("admin-camiones", "admin-camiones-habilitado", {}),
    ("admin-donaciones-detalle", "admin-donaciones-detalle-vencida", {"motivo": "Se pasó la fecha."}),
    ("admin-donaciones-registrar", "admin-donaciones-registrada",
     {"descripcion": "Arroz para el comedor", "bienes[0].que": "Arroz", "bienes[0].cantidad": "20",
      "bienes[0].vence": str(HOY + datetime.timedelta(180)), "recepcion": str(HOY), "donante": None}),
    ("admin-entidades", "admin-entidades-aprobada", {}),
    ("admin-donantes-registrar", "admin-donantes-registrado",
     {**DIRECCION, "nombre": "Ana", "apellido": "Prueba", "correo": "ana.prueba@demo.donatrack.test"}),
]

ENLACE = re.compile(r'\b(href|src|action|formaction|hx-get|data-maplibre)="(/[^"]*)"')
FORMULARIO = re.compile(r'<form\b[^>]*method="post".*?</form>', re.S)
# Una foto se pide al sitio (/fotos/...) o al gateway (.../api/entregas/.../fotos/...).
FOTO = re.compile(r'(?:https?://[^"/]+/api/entregas/([\w-]+)/fotos/|/fotos/([\w-]+)/)([\w-]+)')
ID = re.compile(r"-[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$")

# Marca la respuesta a un envío: "admin-asignaciones-aprobada--enviado-ok.html".
ENVIADO = (("enviado", "ok"),)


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
    """Las direcciones que puede pedir un formulario de búsqueda, con uno o dos filtros."""
    fijos, opciones = formulario["fijos"], formulario["opciones"]
    for cuantos in (1, 2):
        for campos in itertools.combinations(opciones, cuantos):
            for valores in itertools.product(*(opciones[c] for c in campos)):
                yield formulario["ruta"] + "?" + urllib.parse.urlencode({**fijos, **dict(zip(campos, valores))})


def partes(direccion):
    """'/x?b=2&a=1' -> ('x', {'a': '1', 'b': '2'}), sin los parámetros vacíos."""
    url = urllib.parse.urlsplit(direccion)
    parametros = dict(sorted(urllib.parse.parse_qsl(url.query)))
    if parametros.get("pagina") == "1":  # es la misma pantalla que sin página
        del parametros["pagina"]
    return url.path.strip("/").replace("/", "-") or "index", parametros


def se_guarda(parametros):
    """Si esa combinación de filtros entra en la demo (ver SE_COMBINAN)."""
    filtros = set(parametros) - PARTES
    return len(filtros) < 2 or (len(filtros) == 2 and filtros <= SE_COMBINAN)


def nombre(ruta, parametros):
    """El archivo de una pantalla. demo.js arma el mismo nombre: si se cambia acá, cambiarlo allá."""
    limpio = lambda texto: re.sub(r"[^A-Za-z0-9-]+", "_", texto)
    return "--".join([ruta] + [f"{limpio(c)}-{limpio(v)}" for c, v in parametros.items()]) + ".html"


class Sitio:
    """La aplicación levantada, con una sesión abierta por cada rol."""

    def __init__(self, app, gateway):
        self.app, self.gateway = app, gateway
        self.sesiones = {"": self.sesion()}
        for area, (correo, clave) in CUENTAS.items():
            self.sesiones[area] = self.ingresar(os.environ.get(correo, correo), os.environ[clave])

    @staticmethod
    def sesion():
        # Keycloak marca sus cookies como seguras: en localhost, sin https, hay que mandarlas igual.
        reglas = http.cookiejar.DefaultCookiePolicy(secure_protocols=("http", "https"))
        return urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar(reglas)))

    def ingresar(self, correo, clave):
        """Completa el formulario de Keycloak, como en el navegador."""
        sesion = self.sesion()
        with sesion.open(self.app + "/oauth2/authorization/keycloak", timeout=30) as respuesta:
            accion = re.search(r'<form[^>]*action="([^"]+)"', respuesta.read().decode()).group(1)
        datos = urllib.parse.urlencode({"username": correo, "password": clave}).encode()
        with sesion.open(html.unescape(accion), datos, timeout=30) as respuesta:
            if not respuesta.url.startswith(self.app):
                sys.exit(f"No se pudo ingresar con {correo}")
        return sesion

    def pedir(self, direccion, datos=None, tipo=None):
        """Devuelve (contenido, tipo, dirección final), con la sesión del área de esa dirección."""
        encabezados = {"Accept": "text/html,*/*"}
        if tipo:
            encabezados["Content-Type"] = tipo
        if "-recientes" in direccion:  # la lista de la campanita solo se la dan a HTMX
            encabezados["HX-Request"] = "true"
        sesion = self.sesiones.get(direccion[1:].split("-")[0], self.sesiones[""])
        pedido = urllib.request.Request(self.app + direccion, datos, encabezados)
        with sesion.open(pedido, timeout=30) as respuesta:
            return respuesta.read(), respuesta.headers.get("Content-Type", ""), respuesta.url

    def foto(self, entrega, foto):
        """La foto de una recepción: el gateway redirige al almacén."""
        with urllib.request.urlopen(f"{self.gateway}/api/entregas/{entrega}/fotos/{foto}", timeout=30) as respuesta:
            return respuesta.read()


def visitar(sitio, clave):
    """Pide una pantalla. Devuelve (clave, dirección, contenido, tipo, dirección final, error)."""
    ruta, parametros = clave
    direccion = "/" + ("" if ruta == "index" else ruta)
    if parametros:
        direccion += "?" + urllib.parse.urlencode(parametros)
    try:
        return clave, direccion, *sitio.pedir(direccion), None
    except urllib.error.HTTPError as error:
        return clave, direccion, b"", "", "", error.code


def recorrer(sitio):
    """Visita todas las pantallas, sin enviar nada. Devuelve {(ruta, parámetros): html} y los recursos."""
    pantallas, recursos, avisos = {}, set(RECURSOS), []
    pendientes, vistas = list(INICIOS), set()
    while pendientes:
        # De a tandas y de a pocas a la vez: es más rápido y no ahoga a la aplicación.
        tanda = set()
        for direccion in pendientes:
            ruta, parametros = partes(html.unescape(direccion))
            if se_guarda(parametros):
                tanda.add((ruta, tuple(parametros.items())))
        tanda = sorted(tanda - vistas)
        vistas.update(tanda)
        pendientes = []
        with ThreadPoolExecutor(max_workers=8) as equipo:
            respuestas = list(equipo.map(lambda clave: visitar(sitio, clave), tanda))
        for (ruta, parametros), direccion, contenido, tipo, final, error in respuestas:
            if error:
                avisos.append(f"{direccion}: {error}")
            elif not final.startswith(sitio.app):
                continue  # lo atiende Keycloak: ese enlace va a la pantalla INGRESAR
            elif "text/html" not in tipo:
                recursos.add(direccion)
            else:
                texto = contenido.decode("utf-8").replace(sitio.app, "")
                pantallas[(ruta, parametros)] = texto
                pendientes.extend(siguientes(texto, dict(parametros), recursos))
    return pantallas, recursos, avisos


class Campos(html.parser.HTMLParser):
    """Lo que manda un formulario tal como viene: {campo: valor}. Un archivo queda con valor None."""

    def __init__(self, formulario):
        super().__init__()
        self.campos, self.lista, self.escribe = {}, None, None
        self.feed(formulario)

    def handle_starttag(self, etiqueta, atributos):
        a = dict(atributos)
        campo, tipo, valor = a.get("name"), a.get("type", "text"), a.get("value") or ""
        self.escribe = None
        if etiqueta == "option" and self.lista:
            # La opción marcada; si no hay, la primera que tenga un valor.
            if "selected" in a or not self.campos[self.lista]:
                self.campos[self.lista] = valor
                self.escribe = self.lista if "value" not in a else None
        elif not campo or etiqueta == "button":
            return
        elif etiqueta in ("select", "textarea"):
            self.campos[campo] = ""
            self.lista, self.escribe = (campo, None) if etiqueta == "select" else (None, campo)
        elif tipo in ("radio", "checkbox"):
            # La marcada; si no hay, la primera (una propuesta de la lista, por ejemplo).
            if "checked" in a or campo not in self.campos:
                self.campos[campo] = valor or "on"
        elif tipo != "file":
            self.campos[campo] = valor
        elif "required" in a:  # un archivo que se puede dejar sin elegir no se manda
            self.campos[campo] = None

    def handle_data(self, texto):
        if self.escribe:  # el texto de un <textarea>, o el de una opción sin value
            self.campos[self.escribe] += texto.strip()

    def handle_endtag(self, etiqueta):
        self.escribe = None


def multiparte(campos, archivo):
    """El cuerpo de un formulario con archivos."""
    borde, cuerpo = "----demo", b""
    for campo, valor in campos:
        cuerpo += f'--{borde}\r\nContent-Disposition: form-data; name="{campo}"'.encode()
        if valor is None:
            cuerpo += b'; filename="foto.jpg"\r\nContent-Type: image/jpeg\r\n\r\n' + archivo + b"\r\n"
        else:
            cuerpo += b"\r\n\r\n" + valor.encode() + b"\r\n"
    return cuerpo + f"--{borde}--\r\n".encode(), f"multipart/form-data; boundary={borde}"


def enviar(sitio, pantallas, desde, destino, completar, foto):
    """Envía el primer formulario que va a ese destino, desde esa pantalla. Devuelve la respuesta."""
    for (ruta, parametros), texto in pantallas.items():
        if ruta != desde or f'action="/{destino}' not in texto or parametros == ENVIADO:
            continue
        # Se pide de nuevo: un envío anterior pudo cambiarla.
        actual = sitio.pedir(f"/{ruta}?{urllib.parse.urlencode(parametros)}")[0].decode("utf-8")
        for formulario in FORMULARIO.findall(actual):
            accion = re.search(rf'action="(/{destino}[^"]*)"', formulario)
            campos = Campos(formulario).campos
            if accion and set(completar) <= set(campos):
                campos = [(c, completar.get(c) or v) for c, v in campos.items()]
                if "multipart" in formulario.split(">")[0]:
                    datos, tipo = multiparte(campos, foto)
                else:
                    datos, tipo = urllib.parse.urlencode([(c, v) for c, v in campos if v]).encode(), None
                respuesta = sitio.pedir(html.unescape(accion.group(1)), datos, tipo)[0]
                return respuesta.decode("utf-8").replace(sitio.app, "")
    raise LookupError("no hay un formulario para ese envío")


def preparar(sitio):
    """Corre la asignación hasta que haya propuestas en conflicto, para que esa pantalla no esté vacía."""
    pendientes = {("admin-asignaciones", ()): 'action="/admin-asignaciones-corrida'}
    for _ in range(3):
        if "propuestas en conflicto" in enviar(sitio, pendientes, "admin-asignaciones", "admin-asignaciones-corrida", {}, b""):
            return
    print("  aviso: no se generaron conflictos", file=sys.stderr)


def abrir_notificaciones(sitio, texto):
    """En la campanita cada aviso es un formulario que el servidor redirige: se pone a dónde lleva."""

    def destino(m):
        campos = urllib.parse.urlencode([(c, v) for c, v in Campos(m.group(0)).campos.items() if v]).encode()
        final = sitio.pedir(m.group(1), campos)[2].removeprefix(sitio.app)
        return m.group(0).replace(m.group(1), html.escape(final))

    return re.sub(r'<form[^>]*action="(/\w+-notificaciones-abrir)".*?</form>', destino, texto, flags=re.S)


def siguientes(texto, parametros, recursos):
    """Las direcciones a las que se puede ir desde una pantalla. De paso anota los recursos que usa."""
    direcciones = []
    # Los envíos no se siguen acá: los hace enviar(), al final.
    leer = re.sub(r'<form\b[^>]*method="post"[^>]*>|formaction="[^"]*"', "", texto)
    for atributo, destino in ENLACE.findall(leer):
        if FOTO.fullmatch(destino):
            continue
        if not re.match(r"/(css|js|img|fuentes|webjars)/", destino):
            direcciones.append(destino)
        elif atributo != "data-maplibre":
            recursos.add(destino)
    filtros = Filtros()
    filtros.feed(texto)
    # Solo desde la pantalla sin filtros: las filtradas repiten el mismo formulario.
    for formulario in filtros.formularios:
        if set(parametros) <= set(formulario["fijos"]):
            direcciones.extend(combinaciones(formulario))
    return direcciones


def mas_parecida(pantallas, ruta, parametros):
    """Si esa combinación no se guardó, la guardada más parecida (nunca una con otros filtros)."""
    clave = (ruta, tuple(parametros.items()))
    if clave in pantallas:
        return clave
    pedidos = set(parametros.items())
    fichas = {p for p in pedidos if p[0] in FICHAS}
    candidatas = [k for k in pantallas if k[0] == ruta and {p for p in k[1] if p[0] != "pagina"} <= pedidos]
    return max(candidatas, default=None, key=lambda k: (
        len(fichas & set(k[1])), len(pedidos & set(k[1])), -len(k[1])))


def adaptar(texto, pantallas, cartel, fotos):
    """Pasa los enlaces a relativos y agrega el cartel y el script de la demo."""
    texto = re.sub(r'<input type="hidden" name="_csrf"[^>]*>', "", texto)
    texto = FOTO.sub(lambda m: fotos[(m.group(1) or m.group(2), m.group(3))], texto)
    texto = re.sub(r'https?://[^"]*/realms/[^"]*', f"/{INGRESAR}", texto)

    def relativo(m):
        atributo, destino = m.group(1), html.unescape(m.group(2))
        if re.match(r"/(css|js|img|fuentes|webjars)/", destino) or urllib.parse.urlsplit(destino).path.endswith(".csv"):
            return f'{atributo}="{urllib.parse.urlsplit(destino).path[1:]}"'
        ruta, parametros = partes(destino)
        if ruta == "logout":
            ruta = "index"
        if atributo in ("action", "formaction") and (ID.sub("", ruta), ENVIADO) in pantallas:
            return f'{atributo}="{ID.sub("", ruta)}.html"'
        if atributo == "href" and ruta.startswith(("publico-registro", "oauth2")):
            ruta = INGRESAR
        clave = mas_parecida(pantallas, ruta, parametros) or (ruta, ())
        ancla = urllib.parse.urlsplit(destino).fragment
        return f'{atributo}="{nombre(clave[0], dict(clave[1]))}{"#" + ancla if ancla else ""}"'

    texto = ENLACE.sub(relativo, texto)
    texto = texto.replace("</head>", '  <link rel="stylesheet" href="demo/demo.css">\n'
                          '  <script src="demo/permisos.js"></script>\n'
                          '  <script src="demo/paginas.js" defer></script>\n'
                          '  <script src="demo/demo.js" defer></script>\n</head>', 1)
    return re.sub(r'(<a class="saltar".*?</a>)', lambda m: m.group(1) + "\n" + cartel, texto, count=1)


def main():
    opciones = argparse.ArgumentParser(description="Guarda DonaTrack como archivos.")
    opciones.add_argument("--app", default="http://localhost:8090")
    opciones.add_argument("--gateway", default="http://localhost:8086")
    opciones.add_argument("--salida", type=pathlib.Path, default=AQUI / "sitio")
    args = opciones.parse_args()

    sitio = Sitio(args.app.rstrip("/"), args.gateway.rstrip("/"))
    preparar(sitio)
    pantallas, recursos, avisos = recorrer(sitio)

    # Desde acá se cambian datos: todo lo de arriba ya está leído.
    for (ruta, parametros), texto in pantallas.items():
        if ruta.endswith("-recientes"):
            pantallas[(ruta, parametros)] = abrir_notificaciones(sitio, texto)
    foto = sitio.foto(*next((a or b, c) for texto in pantallas.values() for a, b, c in FOTO.findall(texto)))
    for desde, destino, completar in ENVIOS:
        try:
            texto = enviar(sitio, pantallas, desde, destino, completar, foto)
            pantallas[(destino, ENVIADO)] = texto
            # Si la respuesta enlaza algo recién creado, se guarda también.
            for enlace in siguientes(texto, dict(ENVIADO), recursos):
                ruta, parametros = partes(html.unescape(enlace))
                if parametros and mas_parecida(pantallas, ruta, parametros) is None:
                    contenido = visitar(sitio, (ruta, tuple(parametros.items())))[2]
                    pantallas[(ruta, tuple(parametros.items()))] = contenido.decode("utf-8").replace(sitio.app, "")
            aviso = re.search(r'class="aviso-breve"[^>]*>([^<]*)', texto)
            print(f"  {destino}: {aviso.group(1) if aviso else '(pantalla propia)'}")
        except (urllib.error.HTTPError, LookupError) as error:
            avisos.append(f"envío a {destino}: {error}")

    # Muchas recepciones comparten foto: cada imagen se guarda una sola vez.
    pedidas = sorted({(a or b, c) for texto in pantallas.values() for a, b, c in FOTO.findall(texto)})
    with ThreadPoolExecutor(max_workers=8) as equipo:
        imagenes = list(equipo.map(lambda foto: sitio.foto(*foto), pedidas))

    shutil.rmtree(args.salida, ignore_errors=True)
    shutil.copytree(AQUI / "demo", args.salida / "demo")
    cartel, ingresar = ((AQUI / "demo" / f"{n}.html").read_text("utf-8") for n in ("cartel", "ingresar"))
    for fragmento in ("cartel", "ingresar"):
        (args.salida / "demo" / f"{fragmento}.html").unlink()
    # La pantalla de ingreso usa el marco de otra pantalla pública.
    marco = re.sub(r"(<main\b[^>]*>).*(</main>)", lambda m: m.group(1) + ingresar + m.group(2),
                   pantallas[("publico-legales", ())], flags=re.S)
    pantallas[(INGRESAR, ())] = re.sub(r"<title>.*?</title>", "<title>Ingresar | DonaTrack</title>", marco, flags=re.S)

    (args.salida / "fotos").mkdir()
    fotos = {}
    for foto, contenido in zip(pedidas, imagenes):
        fotos[foto] = f"fotos/{hashlib.sha256(contenido).hexdigest()[:12]}.jpg"
        (args.salida / fotos[foto]).write_bytes(contenido)

    nombres = []
    for (ruta, parametros), texto in pantallas.items():
        archivo = nombre(ruta, dict(parametros))
        nombres.append(archivo)
        (args.salida / archivo).write_text(adaptar(texto, pantallas, cartel, fotos), "utf-8")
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
            contenido, *_ = sitio.pedir(direccion)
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
