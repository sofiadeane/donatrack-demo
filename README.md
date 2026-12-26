# DonaTrack: demo navegable

Las pantallas finales de [DonaTrack](https://github.com/tsorren/DonaTrack-TP-DDS), con datos
inventados, para recorrerlas sin instalar nada. DonaTrack es un trabajo grupal de Diseño de
Sistemas de Información (UTN); este repositorio solo arma la demo.

## Cómo funciona

GitHub Pages solo entrega archivos: no puede correr Java. Por eso:

1. Se levanta la aplicación del equipo, sin modificarla, con su perfil `maqueta` (datos de ejemplo).
2. `exportar.py` la recorre siguiendo los enlaces y guarda cada pantalla como un archivo HTML.
3. `demo/` agrega el cartel de arriba y resuelve los formularios: elige qué pantalla guardada mostrar.

**Límites.** Nada se guarda: al enviar un formulario se ve la pantalla de "listo", pero los datos
siguen iguales. Las búsquedas por texto no filtran y los filtros se combinan de a dos; la demo avisa
cuando pasa. El mapa usa imágenes de OpenFreeMap, así que necesita conexión.

## Armarla en tu computadora

Hace falta Java 21, Maven y Python 3.

```bash
git clone https://github.com/tsorren/DonaTrack-TP-DDS equipo
git -C equipo checkout 7b4a4f25d39a7dc01ccbe1d1446c319f76045824
mvn -f equipo -pl cliente-liviano -am package -DskipTests -Dspotless.check.skip=true
java -jar equipo/cliente-liviano/target/cliente-liviano-1.0.jar --spring.profiles.active=maqueta --server.port=8090
```

Con la aplicación levantada, en otra terminal:

```bash
python3 exportar.py
python3 -m http.server -d sitio 8000
```

La demo queda en <http://localhost:8000>.

## Publicarla

Cada cambio en `main` la arma y la publica (`.github/workflows/publicar.yml`). Para mostrar una
versión más nueva del proyecto, se cambia el `ref` de ese archivo.
