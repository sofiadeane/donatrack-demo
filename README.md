# DonaTrack: demo navegable

[DonaTrack](https://github.com/tsorren/DonaTrack-TP-DDS) para recorrer sin instalar nada:
**<https://sofiadeane.github.io/donatrack-demo/>**. Es un trabajo grupal de Diseño de Sistemas de
Información (UTN); este repositorio solo arma la demo.

Los datos los inventa el seeder del equipo: seis meses de donaciones, 62 donantes, 12
organizaciones, camiones, rutas y fotos de las entregas. Ninguna persona es real.

## Cómo funciona

GitHub Pages solo entrega archivos: no puede correr los servicios ni las bases. Por eso:

1. Se levanta DonaTrack completo en una computadora y se cargan los datos del seeder.
2. `exportar.py` entra con una cuenta de cada rol, sigue los enlaces y guarda cada pantalla como un
   archivo HTML en `sitio/`. Al final hace un envío de cada tipo (aprobar, publicar, confirmar) y
   guarda cómo respondió el sistema.
3. `demo/` agrega el cartel de arriba y resuelve los formularios: elige qué pantalla guardada mostrar.
   `demo/permisos.js` cuida que cada cuenta abra solo sus pantallas, como en el sistema: a cualquier
   otra la manda a la pantalla de ingreso. Es para recorrer la demo como es; los archivos son públicos.
4. Cada cambio en `main` publica `sitio/` (`.github/workflows/publicar.yml`).

**Límites.** Es una foto fija del 26 de diciembre de 2026: "hoy" siempre es ese día. Nada se guarda;
al enviar un formulario se ve la respuesta a un envío de ejemplo, que puede ser sobre otra donación.
Las búsquedas por texto no filtran, y solo se combinan estado, categoría y tipo, de a dos; la demo
avisa cuando pasa. No se ingresa con usuario y contraseña: la cuenta se elige en "Ver como", arriba de
todo. El mapa usa imágenes de OpenFreeMap, así que necesita conexión.

## Qué versión muestra

`main` del equipo más tres cambios que al 26/12/2026 estaban en revisión:
[1050](https://github.com/tsorren/DonaTrack-TP-DDS/pull/1050) (pantallas de Conflictos y Destino),
[1051](https://github.com/tsorren/DonaTrack-TP-DDS/pull/1051) (la asignación no repite propuestas) y
[1052](https://github.com/tsorren/DonaTrack-TP-DDS/pull/1052) (documentación).

## Volver a armarla

Hace falta Docker, Python 3 y unos 8 GB de memoria. `exportar.py` **cambia datos**: usarlo solo con
una base de prueba recién sembrada.

1. Traer el proyecto del equipo y juntarle los cambios en revisión:

   ```bash
   git clone https://github.com/tsorren/DonaTrack-TP-DDS equipo && cd equipo
   git fetch origin pull/1050/head pull/1051/head pull/1052/head
   ```

   y hacer `git merge` de cada uno que siga sin integrarse.
2. Seguir la guía del equipo (`docs/testing/demo-seeder.md`) para levantarlo y sembrarlo. En su `.env`,
   usar `AUTH_ADMIN_EMAIL=administracion@demo.donatrack.test`, porque ese correo se ve en la demo, y
   `GATEWAY_LIMITE_HABILITADO=false` en el gateway, para que no frene el recorrido.
3. Exportar, con las mismas claves del `.env`, y mirar el resultado en <http://localhost:8000>:

   ```bash
   DEMO_PASSWORD=... AUTH_ADMIN_EMAIL=... AUTH_ADMIN_PASSWORD=... python3 exportar.py
   python3 -m http.server -d sitio 8000
   ```
