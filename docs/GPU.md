# Guionista grande en GPU de consumo (llama.cpp)

El guionista y el equipo creativo pueden correr con un modelo grande
cuantizado en formato GGUF servido por [llama.cpp](https://github.com/ggml-org/llama.cpp),
en lugar del Qwen3 4B de Ollama. Un modelo MoE como Qwen 35B-A3B solo activa
unos 3B de parámetros por token, así que una cuantización de 3 o 4 bits
funciona a velocidad usable en una GPU de consumo: las capas que no caben en
la VRAM se descargan a la RAM del sistema.

## Qué cuantización me toca

```console
vfg setup-gpu
```

Detecta la GPU NVIDIA y la RAM, recomienda la cuantización GGUF que cabe
entre VRAM y RAM libre, y muestra los comandos exactos. No descarga nada.

## Servir el modelo y usarlo

```console
llama-server -hf unsloth/Qwen4-35B-A3B-GGUF:UD-Q3_K_L --host 127.0.0.1 --port 8080 --parallel 4 -ngl 99
vfg create "Un vídeo de 15 segundos sobre una panadería" --planner-backend llamacpp
```

`--parallel 4` permite que director, iluminación, editor y músico preparen
sus propuestas a la vez sobre el mismo modelo cargado. El coordinador pasa
después, como con Ollama. Si el servidor no responde, el equipo creativo
cae a las reglas locales y el informe `crew.json` lo registra; el guionista,
en cambio, devuelve un error claro en lugar de inventar un guion.

Variables equivalentes: `VFG_PLANNER_BACKEND=llamacpp`, `VFG_LLAMACPP_URL`
y `VFG_LLAMACPP_MODEL`.

## Sin gráfica propia

Esto no convierte una GPU externa en local por arte de magia: el modelo
corre donde corre `llama-server`. Sin GPU hay dos caminos:

- **CPU con un modelo pequeño.** `vfg setup-gpu` recomienda un GGUF de 4B
  que se mantiene ágil sin gráfica.
- **Otra máquina con GPU.** Si tienes un PC con gráfica en tu red (o
  alquilas una), sirve el modelo allí y apunta a ella:

  ```console
  vfg create "tu brief" --planner-backend llamacpp --llamacpp-url http://ese-pc:8080
  ```

  El brief y el guion viajan a esa máquina, así que usa solo equipos en los
  que confíes y no expongas el puerto a internet sin protección.

## Convivencia con ComfyUI

El LLM y Wan 2.2 no caben a la vez en una GPU de 12 GB. El flujo ya es
secuencial — primero se escribe el guion y decide el equipo, después se
generan los planos — pero si `llama-server` sigue cargado ocupará VRAM
durante la generación con ComfyUI. Para `--source comfy`, para el servidor
de llama.cpp tras planificar o sírvelo desde otra máquina.
