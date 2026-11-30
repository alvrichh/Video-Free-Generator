# El equipo creativo de un vídeo

El guionista convierte el brief en escenas. El director, iluminación, el editor y el músico leen el mismo guion y proponen decisiones por separado. El coordinador reúne las alternativas y documenta los desacuerdos. El renderer aplica el encuadre, el tratamiento de color, el corte y el arreglo musical aprobados para cada escena.

| Rol | Decisión que llega al vídeo |
| --- | --- |
| [Guionista](../video_free_generator/roles/writer.md) | Títulos, palabras pronunciadas, idioma, orden narrativo y búsquedas para los planos. Si entregas un storyboard, utiliza esa copia. |
| [Director](../video_free_generator/roles/director.md) | Composición del plano y posición preferida del sujeto. El cambio se aprecia cuando el material permite un recorte. |
| [Iluminación](../video_free_generator/roles/lighting.md) | Tratamiento neutro, cálido, frío o de mayor contraste aplicado al material. |
| [Editor](../video_free_generator/roles/editor.md) | Cortes directos o fundidos breves. |
| [Músico](../video_free_generator/roles/musician.md) | Arreglo tranquilo, animado o cinematográfico, o silencio. |
| [Coordinador](../video_free_generator/roles/coordinator.md) | Selección final entre las propuestas, resolución de conflictos y prioridad a las decisiones aprobadas. |

Con `vfg setup-planner` y Ollama en marcha, un único modelo local puede interpretar varios papeles. Se usan contextos separados por especialista. Una vez escrito el guion, se envían las cuatro peticiones independientes y luego el coordinador recibe sus resultados. El servidor de inferencia puede ejecutar peticiones en paralelo o en cola según los recursos del equipo.

En el modo básico, cada función tiene criterios reproducibles y deja un registro de sus decisiones. El informe muestra el modo solicitado en `mode` y el que llegó a utilizar el equipo en `effective_mode`. Un fallo de un especialista queda registrado con su decisión por reglas y puede dar un resultado mixto. La interfaz permite descargar el informe en **Equipo creativo**.

Para leer las propuestas antes de gastar tiempo en un render:

```console
vfg plan "Un spot cálido sobre café: una finca, una tostadora, una taza de espresso" --output cafe.json --crew-output equipo.json
```

Para fijar una decisión, edita uno de estos campos de la escena en el storyboard y genera otro corte con `vfg create --storyboard cafe.json --output videos/cafe-02`. Se conservan las decisiones guardadas. Si quieres que el equipo reconsidere un tratamiento, borra ese campo de la escena. La opción `--no-music` siempre tiene prioridad.

| Campo editable | Valores |
| --- | --- |
| `framing` | `left`, `center`, `right` |
| `look` | `neutral`, `warm`, `cool`, `high-contrast` |
| `cut` | `straight`, `fade` |
| `score` | `calm`, `upbeat`, `cinematic`, `none` |

Cada exportación incluye `crew.json` con las propuestas, las decisiones por escena y las resoluciones, además de `storyboard.json` para editar y `timeline.json` para consultar la duración real y el metraje utilizado.
