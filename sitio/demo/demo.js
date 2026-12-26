// La demo no tiene servidor: acá se resuelve lo que en DonaTrack resuelve Java.
//
// Un enlace ya apunta a su archivo (lo dejó listo exportar.py). Lo que falta son los formularios:
//   - una búsqueda o un filtro muestra la pantalla guardada con esos filtros;
//   - un envío (aprobar, publicar, guardar) muestra cómo respondió DonaTrack a uno de ejemplo.
// Lo que se escribe no sale del navegador ni se guarda.
(function () {
  "use strict";

  const limpio = (texto) => String(texto).replace(/[^A-Za-z0-9-]+/g, "_");
  /** "admin-donantes--estado-activo.html" -> { ruta: "admin-donantes", filtros: ["estado-activo"] } */
  function separar(archivo) {
    const [ruta, ...filtros] = archivo.split("/").pop().split(/[?#]/)[0].replace(/\.html$/, "").split("--");
    return { ruta: ruta || "index", filtros };
  }

  /** La pantalla guardada que comparte más filtros con los pedidos (nunca una con otros de más). */
  function masParecida(ruta, filtros) {
    let mejor = null;
    for (const archivo of window.PAGINAS) {
      const pagina = separar(archivo);
      if (pagina.ruta !== ruta || !pagina.filtros.every((f) => filtros.includes(f))) continue;
      if (!mejor || pagina.filtros.length > mejor.filtros.length) mejor = { archivo, ...pagina };
    }
    return mejor;
  }

  /** Qué archivo mostrar para un formulario, y si hace falta aclarar algo. */
  function resolver(accion, campos, esBusqueda) {
    const { ruta, filtros } = separar(accion);
    if (!esBusqueda) {
      const respuesta = `${ruta}--enviado-ok.html`;
      if (ruta === "index") return { archivo: "index.html", aviso: "" }; // cerrar sesión
      if (!window.PAGINAS.has(respuesta)) return { archivo: null, aviso: "Esta acción no está en la demo: necesita el servidor." };
      return { archivo: respuesta, aviso: "Resultado de ejemplo: así responde DonaTrack a este envío. No se guardó nada." };
    }
    const pedidos = [...filtros];
    let escrito = false;
    for (const [campo, valor] of campos) {
      if (typeof valor !== "string" || !valor) continue;
      pedidos.push(`${limpio(campo)}-${limpio(valor)}`);
      if (["buscar", "quien", "desde", "hasta"].includes(campo)) escrito = true;
    }
    const pagina = masParecida(ruta, pedidos);
    let aviso = "";
    if (!pagina) aviso = "Esta búsqueda no está en la demo.";
    else if (escrito) aviso = "En la demo se puede filtrar por opciones, pero no por texto ni por fecha.";
    else if (pagina.filtros.length < new Set(pedidos).size) {
      aviso = "Esa combinación de filtros no está en la demo: se aplicaron solo algunos.";
    }
    return { archivo: pagina && pagina.archivo, aviso };
  }

  function avisar(texto) {
    const cartel = document.querySelector(".demo-aviso");
    cartel.textContent = texto;
    cartel.hidden = !texto;
    if (texto) cartel.scrollIntoView({ block: "nearest" });
  }

  // Los formularios que maneja HTMX: se cambia el pedido justo antes de que salga.
  document.addEventListener("htmx:configRequest", (evento) => {
    const pedido = evento.detail;
    if (!pedido.elt.matches("form, form button")) return; // un enlace: ya apunta a su archivo
    const { archivo, aviso } = resolver(pedido.path, pedido.formData.entries(), pedido.verb === "get");
    avisar(aviso);
    if (!archivo) {
      evento.preventDefault();
      return;
    }
    pedido.verb = "get";
    pedido.path = archivo;
    pedido.parameters = {};
  });

  // Los demás formularios (ingresar, salir, registrarse): se va directo a la pantalla.
  document.addEventListener("submit", (evento) => {
    if (evento.defaultPrevented) return;
    evento.preventDefault();
    const formulario = evento.target;
    const accion = evento.submitter?.getAttribute("formaction") || formulario.getAttribute("action");
    const campos = new FormData(formulario, evento.submitter);
    const { archivo, aviso } = resolver(accion, campos, formulario.method === "get");
    avisar(aviso);
    if (archivo) location.assign(archivo);
  });

  // En el cartel, marca con qué rol se está mirando.
  const area = separar(location.pathname).ruta.split("-")[0];
  const actual = ["donante", "entidad", "admin"].includes(area) ? area : "index";
  document.querySelector(`.demo-cartel a[href^="${actual}"]`)?.setAttribute("aria-current", "true");
})();
