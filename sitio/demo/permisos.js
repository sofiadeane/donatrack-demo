// Los permisos de la demo: cada área se mira solo con su cuenta, como en DonaTrack
// (SeguridadConfig.java). Sin ella, se va a la pantalla de ingreso.
// Se carga sin "defer", antes de dibujar la página: así una pantalla interna no llega a verse.
(function () {
  "use strict";

  const AREAS = ["donante", "entidad", "admin"];
  const CLAVE = "donatrack-demo-cuenta";
  const cuenta = () => sessionStorage.getItem(CLAVE);

  /** Si la página es de un área y no se está mirando con esa cuenta, manda a ingresar. */
  function revisar() {
    const area = location.pathname.split("/").pop().split("-")[0];
    if (AREAS.includes(area) && area !== cuenta()) location.replace("publico-ingresar.html");
  }

  // "Ver como" y "Salir" enlazan con ?como=<cuenta>. Queda en esta pestaña hasta cambiarla o cerrarla.
  const direccion = new URL(location.href);
  const elegida = direccion.searchParams.get("como");
  if (elegida) {
    if (AREAS.includes(elegida)) sessionStorage.setItem(CLAVE, elegida);
    else sessionStorage.removeItem(CLAVE); // visitante
    direccion.searchParams.delete("como");
    history.replaceState(history.state, "", direccion);
  }

  revisar();
  // Con "Atrás", el navegador puede mostrar la página como estaba, sin volver a correr esto.
  window.addEventListener("pageshow", (evento) => evento.persisted && revisar());

  /** "donante", "entidad", "admin" o "visitante". Lo usa demo.js para marcar el cartel. */
  window.cuentaDeLaDemo = () => cuenta() ?? "visitante";
})();
