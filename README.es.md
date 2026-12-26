<p align="center">
  <a href="README.md">English</a> · <a href="README.zh-CN.md">简体中文</a> · <a href="README.fr.md">Français</a> · <b>Español</b>
</p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/brand/wordmark-on-dark.svg">
    <img alt="Reelfold" src="docs/brand/wordmark-on-light.svg" width="340">
  </picture>
</p>

<p align="center"><b>Reelfold · Editor de vídeo gratuito para Mac</b><br>
Revisa las tomas una a una y convierte tu selección en vídeos con subtítulos para YouTube, TikTok y otras plataformas.</p>

<p align="center">
  <a href="https://github.com/zyziyun/reelfold/releases/latest">Mac y versión preliminar para Windows</a> ·
  <a href="https://reelfold.com/es/demo/">Demo de 30 segundos</a> ·
  <a href="https://reelfold.com/docs/es/">Documentación</a> ·
  <a href="https://reelfold.com/es/">Web</a> ·
  <a href="docs/PRESS_KIT.md">Kit de prensa</a> ·
  <a href="LICENSE">Licencia</a>
</p>

<p align="center">
  <a href="https://reelfold.com/es/?utm_source=github&amp;utm_medium=readme&amp;utm_campaign=organic-discovery#tour">
    <img src="apps/site/public/media/tour-review.jpg" alt="Reelfold con tres tomas a la izquierda, un corte en la línea de tiempo y fotos para adjuntar a la derecha" width="840">
  </a><br>
  <a href="https://reelfold.com/es/?utm_source=github&amp;utm_medium=readme&amp;utm_campaign=organic-discovery#tour"><b>▶ Ver la revisión de tomas en 20 segundos</b></a> ·
  <a href="https://reelfold.com/docs/es/app/review-footage/">Guía paso a paso</a>
</p>

<p align="center">⭐ Si Reelfold te ayuda a editar vídeos, <a href="https://github.com/zyziyun/reelfold">dale una estrella en GitHub</a>.</p>

## Revisa la siguiente toma mientras se procesa la anterior

1. Abre **Home → Review footage** y selecciona vídeos y fotos juntos, incluidas las fotos HEIC. Cada toma tiene su propia lista de cambios. Los botones de la aplicación aparecen en inglés.
2. En 0:13, pausa el vídeo y di o escribe «Corta desde el principio hasta aquí». Sigue viendo el vídeo. Para mostrar una foto a la derecha durante tres segundos, añade una nota y arrastra la foto encima.
3. Pulsa una sugerencia para ir al instante exacto. Puedes aceptarla, ajustarla o descartarla. El vídeo se procesa cuando pulsas **Process & continue**.
4. Pasa a la siguiente toma. Compara los resultados con los originales, haz otra ronda de ajustes o guarda las versiones elegidas en archivos separados. Puedes usarlas en un nuevo borrador.

## De las tomas al calendario de publicación

- **Edición por lotes.** Prepara una semana de vídeos cortos a partir de una clase, extrae fragmentos de un pódcast o monta un vlog de viaje. También puedes empezar con una grabación de pantalla o con apuntes.
- **Transcripción y subtítulos.** Recorta pausas, corrige el texto y crea versiones en inglés y chino. Graba con teleprónter o añade una voz en off.
- **Imagen y sonido.** Mantén al protagonista en el encuadre vertical, detecta parpadeos y reduce el ruido de fondo. Sincroniza los cortes con la música y elige entre 52 pistas CC0.
- **Exportación para 20 plataformas.** Compara el encuadre de un vídeo de YouTube con el de un Short. Revisa los subtítulos, las portadas y los márgenes o exporta la línea de tiempo a Premiere Pro, DaVinci Resolve o CapCut.
- **Publicación.** Programa vídeos en YouTube con la API oficial. En los sitios compatibles, Reelfold rellena el formulario para que lo revises y publiques.

![Vídeo a cámara · clips de una clase · historia con fotos · vlog al ritmo · pódcast con caras ocultas · vídeo explicativo](docs/demos/strip.jpg)

[Crear varios vídeos](https://reelfold.com/docs/es/guides/several-videos/) ·
[Grabar la pantalla](https://reelfold.com/docs/es/guides/recording/) ·
[Compartir tu proceso](https://github.com/zyziyun/reelfold/discussions/new?category=show-and-tell) ·
[Hacer una pregunta](https://github.com/zyziyun/reelfold/discussions/new?category=q-a)

## Instalación

[Descarga la última versión](https://github.com/zyziyun/reelfold/releases/latest). Para un Mac con chip de Apple, elige el DMG firmado y notarizado. La versión preliminar para Windows x64 se ofrece sin firmar. También puedes [compilar la aplicación para Mac](https://reelfold.com/docs/es/start/install-mac/).

**Skill de Claude Code** · Instala el mismo motor de edición con el nombre `video-studio`.

```bash
git clone https://github.com/zyziyun/reelfold ~/.claude/skills/video-studio
~/.claude/skills/video-studio/install.sh
cp ~/.claude/skills/video-studio/persona.example.yaml ~/.claude/skills/video-studio/persona.local.yaml
```

La edición y el renderizado se realizan en tu equipo. Usa Claude Code, Codex, otro agente ACP, tu clave API o un modelo local. Los proveedores de IA en la nube reciben los datos necesarios para la tarea y pueden cobrar por el uso.

## Ejemplos de instrucciones

| Quieres | Di algo como |
|---|---|
| Añadir una foto en este punto | «Muestra esta foto a la derecha durante tres segundos». Arrastra la foto a la nota. |
| Varios vídeos de una tarjeta | "Haz varios vídeos con mi tarjeta DJI, cada uno con su tema, para YouTube e Instagram" |
| Seguir editando un vídeo terminado | "Este es el vídeo de la semana pasada: ajusta el inicio, portada nueva y una versión vertical para TikTok" |
| Un vídeo a cámara bien ajustado | «Quita las pausas, las muletillas y las repeticiones, acelera a 1,1×, añade subtítulos y una barra de progreso, y expórtalo para TikTok y Shorts» |
| Una clase en clips verticales | «Corta esta clase de 70 minutos en 3 episodios verticales, una idea por episodio, con zoom al código, portadas y textos para publicar» |
| Un clip de pódcast | «Busca el mejor minuto de este pódcast de Zoom, oculta la cara y el nombre del invitado, en vertical» |
| Un vlog de viaje con ritmo | «Haz un vlog rápido, al ritmo de la música, con estas fotos y vídeos de Disneyland: días, lugares, efectos de sonido, 9:16» |
| Un vídeo, varias plataformas | «Expórtalo para Instagram Reels, TikTok y YouTube Shorts, cada uno con sus zonas seguras y su volumen» |

[Más ejemplos](https://reelfold.com/docs/es/examples/)

## Más información

[Primeros pasos](https://reelfold.com/docs/es/start/what-is-reelfold/) ·
[Guías](https://reelfold.com/docs/es/guides/talking-head/) ·
[Conceptos](https://reelfold.com/docs/es/concepts/projects/) ·
[Referencia](https://reelfold.com/docs/es/reference/) ·
[Solución de problemas](https://reelfold.com/docs/es/help/troubleshooting/) ·
[Contribuir](https://reelfold.com/docs/es/contributing/)

## Licencia

Cualquier persona o empresa puede usar gratis la app oficial, el motor y el skill para producir videos, incluso por encargo. Puedes reutilizar código y compartir versiones modificadas sin fines comerciales. El desarrollo comercial y los servicios comerciales de edición en línea requieren permiso por escrito. Los permisos ya concedidos bajo MIT siguen vigentes. [Reelfold Community License 1.0](LICENSE)

Las fuentes y los modelos se
descargan al instalar, con sus propias licencias (SIL OFL 1.1, Apache-2.0). Los flujos de HTML a vídeo usan
[HyperFrames](https://hyperframes.heygen.com).

Antes se llamaba **video-studio** (el skill y el motor) y **Daycut** (la app). Las instalaciones existentes en
`~/.claude/skills/video-studio` siguen funcionando; apúntalas a la nueva dirección con
`git -C ~/.claude/skills/video-studio remote set-url origin https://github.com/zyziyun/reelfold`.
