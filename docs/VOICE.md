# Local narration with Kokoro

Kokoro can synthesise narration on the CPU. Install the optional Python dependencies from the repository root, then download the two model assets once. Together they occupy around 337 MiB.

```console
python -m pip install -e ".[voice]"
vfg setup-voice --directory models/kokoro
```

The setup command checks the size and SHA-256 of both files. Running the command again reuses verified files offline. You can also obtain the two files directly from the same upstream release and run setup over that directory to verify them. [Kokoro ONNX model-files-v1.0](https://github.com/thewh1teagle/kokoro-onnx/releases/tag/model-files-v1.0)

| File | SHA-256 |
| --- | --- |
| `kokoro-v1.0.onnx` | `7d5df8ecf7d4b1878015a32686053fd0eebe2bc377234608764cc0ef3636a6c5` |
| `voices-v1.0.bin` | `bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d` |

Use `--voice bm_george --model-dir models/kokoro` on a `vfg create` command for British English. Use `--voice ef_dora` with Spanish narration. The saved configuration for this shell can also select a voice for the studio.

```powershell
$env:VFG_KOKORO_DIR = (Resolve-Path models/kokoro).Path
$env:VFG_VOICE = 'bm_george'
vfg studio
```

On macOS or Linux, set the same environment variables with `export`. When choosing a new voice, match it to the language of the spoken script and audition the resulting film. [Upstream voice catalogue](https://huggingface.co/hexgrad/Kokoro-82M/blob/main/VOICES.md)

Kokoro-82M is published by hexgrad under Apache 2.0. The Python ONNX wrapper is published by thewh1teagle under MIT. The release provides the ONNX export and voice pack. The generator downloads them on demand into the model directory. [Model card and licence](https://huggingface.co/hexgrad/Kokoro-82M) · [ONNX runtime project and licence](https://github.com/thewh1teagle/kokoro-onnx)
