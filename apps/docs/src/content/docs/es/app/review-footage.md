---
title: Revisar el material toma por toma
sidebar:
  label: Revisión de tomas
description: Importa fotos y vídeos juntos, anota cambios mientras ves cada toma y guarda los resultados como archivos independientes.
---

Después de un día de grabación, abre **Home → Review footage** para preparar las tomas de tu vlog. Cada toma conserva sus propias notas y versiones. Los nombres de los botones corresponden a la interfaz en inglés.

## Revisar un montaje

En el editor, pausa el vídeo y elige **Review cut**. Si hay cambios que necesitan renderizado, espera a que termine. Reelfold guarda una copia independiente de la versión elegida. Dicta o escribe notas en el punto de reproducción, añade cambios para todo el vídeo y envía la lista al terminar. Vuelve a abrir la misma versión sin cambios para recuperar las notas.

Tras procesar el vídeo, **Open in editor** abre un proyecto independiente para añadir subtítulos, narración y exportar. Si separaste el audio, el editor vuelve a unir las pistas en una copia. Los archivos separados se conservan. Ambos reproductores recuerdan la velocidad de reproducción. Mantén pulsada → para acelerar o ← para ralentizar y suelta para volver a la velocidad anterior. Solo cambia la duración exportada si aplicas una edición de velocidad.

## Anota los cambios mientras ves el vídeo

1. Pulsa **Choose videos and photos**. Puedes combinar vídeos y fotos HEIC, JPEG o PNG. Si una toma aparece de lado, usa los botones de giro.
2. Haz una pausa, por ejemplo, en 0:13. Dicta o escribe el cambio y pulsa **Add edit**. Para recortar el inicio también puedes usar **Cut to here**. Sigue viendo el vídeo. El procesamiento espera hasta que envíes la toma.
3. Si hay ruido de fondo durante toda la toma, selecciona **Whole clip**. Si una luz parpadea solo en un tramo, marca el inicio y el final y elige **Reduce flicker**. Si sigue molestando, vuelve a la lista y corta ese tramo.
4. Para superponer una foto, añade una nota de foto en ese punto. Arrastra la miniatura desde **Batch media** hasta la nota. Si haces clic en la miniatura, cambiarás de toma. Ajusta la posición, la duración y la animación de entrada.

Cada foto que conviertas en un vídeo independiente dura tres segundos por defecto. Cambia la duración, revisa el movimiento con **Replay motion** y pulsa **Create clip & continue**.

## Revisar más rápido o cambiar la velocidad del vídeo

La velocidad de vista previa se conserva al cambiar de vídeo. Pulsa ← o → para retroceder o avanzar un segundo. Mantén → para acelerar o ← para ver un detalle a cámara lenta. Al soltar la tecla, vuelves a la velocidad anterior. Si el vídeo estaba en pausa, se detiene en la nueva posición. La vista previa no cambia la exportación.

Para acelerar el vídeo final, elige **2×** o **4×** en el control de velocidad de edición y añade el cambio a la lista. Se aplica al vídeo completo salvo que marques un intervalo con **I** y **O**. La velocidad local tiene prioridad. Las pausas de imagen y los vídeos insertados conservan su duración.

Añade la separación de audio a la lista antes de procesar el vídeo. Al guardar, obtendrás un MP4 sin sonido y un M4A con el mismo nombre. Los cortes y los cambios de velocidad se aplican a ambos. Puedes escuchar el audio en el historial de versiones. El original se conserva.

## Compara varias tomas

Marca el inicio y el final de cada pasaje con **I** y **O** y pulsa **Add to shortlist**. **Play shortlist** reproduce los pasajes del mismo vídeo en orden cronológico a la velocidad de previsualización y se detiene al final del último.

Durante la reproducción pulsa **K** para conservar un pasaje, **S** para saltarlo, **P** para volver al anterior o **Esc** para detener la reproducción. Pulsa **Play kept** para comparar solo los pasajes marcados con **K**. La selección y las marcas de cada versión se guardan en el dispositivo y se recuperan al volver a abrir la aplicación. No cambian el montaje ni la exportación.

## Elige las versiones que quieres conservar

**Auto check** puede detectar ruidos graves o parpadeos. Pulsa una sugerencia para ir a ese punto y usa las flechas para ver los fotogramas cercanos. Puedes añadirla a la lista, modificarla o descartarla. Solo se aplican los cambios aceptados.

Pulsa **Process & continue** y deja Reelfold abierto mientras revisas la siguiente toma. Compara los resultados con los originales, haz otra ronda si hace falta y guarda los vídeos por separado. **Exclude clip** conserva el original en el disco. Al archivar, se copian todos los originales, incluso los descartados, en `Originals.zip` y las versiones elegidas en `Selected`.

## Volver al borrador

Si ya tienes archivos adjuntos en **Home**, pulsa **Review attached media** para revisar solo los vídeos y las fotos. Al terminar el lote, elige **Use in a new video**. Las versiones seleccionadas sustituyen a los originales en el borrador. Las tomas descartadas salen del borrador y se conservan las instrucciones y los demás adjuntos. Indica en qué orden quieres montar el vlog. Las tomas siguen separadas hasta que envíes una nueva solicitud.

## Conservar el resto de la toma

Reelfold analiza cada fotograma decodificado a resolución reducida y el audio segundo a segundo. Si tienes instalado el detector local, busca caras cada tres fotogramas. Un posible ritmo también puede proceder del ruido ambiental. Despliega el recuento de fotogramas para consultar el sonido y la transcripción local. Pulsa una marca de tiempo para escuchar y añadir una corrección o una fuente. Verifica los datos señalados.

Marca por separado los intervalos que quieras cortar. Si una escena se repite pero aporta información, acelera solo ese tramo. Quitar al menos la mitad requiere una segunda confirmación. Puedes comparar versiones, deshacer la retirada de una versión o volver a editar desde el original. Las versiones independientes se comparan por tiempo transcurrido.

## Ampliar la narración en un punto del vídeo

En **Story & narration**, indica el tema, el público y las fuentes del lote. Pausa y pulsa **Draft at this point**. Un modelo local de Ollama usa el diálogo cercano, tus anotaciones y las mediciones de imagen y sonido disponibles. Si eliges la visión local de Ollama, también recibe el fotograma actual. Contrasta los datos históricos con tus fuentes. El modelo no consulta la web.

Añade el borrador, edítalo y guárdalo. Pulsa la marca de tiempo para volver al plano. Cada versión mantiene sus notas de narración sin generar voz. Aprueba cada edición por separado.

**Blend adjacent frames** mezcla tres fotogramas vecinos del intervalo elegido sin alterar la duración. Cada vídeo conserva sus dimensiones originales, incluso en 4K. Al girarlo 90 grados se intercambian el ancho y el alto. El recorte y la recodificación pueden perder detalle. Los formatos para plataformas pueden tener otras dimensiones.
