"""Run a big quantized GGUF model with llama.cpp for planning and the crew.

The idea, popularised by the local-AI community: a mixture-of-experts model
such as Qwen 35B-A3B only activates ~3B parameters per token, so a 3- or
4-bit GGUF quantisation runs at a usable speed on a consumer GPU, with the
layers that do not fit in VRAM offloaded to system RAM. Without a GPU the
same server still works on CPU with a smaller model, and the endpoint may
also point at another machine on the network that does have a GPU.

Nothing here downloads models or binaries: ``vfg setup-gpu`` only reports
the hardware and the quantisation that fits it, plus the exact commands.
"""
import json
import os
import re
from urllib import request

DEFAULT_ORIGIN = 'http://127.0.0.1:8080'
MAX_REPLY = 262144

# Reference quantisations for a 35B-A3B MoE GGUF release (file size in GB).
# The model file plus roughly 2 GB of KV cache and runtime overhead must fit
# across VRAM + RAM; whatever does not fit in VRAM is offloaded to RAM.
MOE_QUANTS = (
    ('UD-IQ3_XXS', 28.7),
    ('UD-IQ3_S', 29.8),
    ('UD-Q3_K_L', 30.9),
    ('UD-IQ4_XS', 32.0),
    ('UD-Q4_K_M', 35.2),
    ('UD-Q5_K_M', 42.4),
)
MOE_REPO = 'unsloth/Qwen4-35B-A3B-GGUF'
# CPU-only fallback: a small dense model that stays responsive without a GPU.
CPU_MODEL = ('Qwen3-4B-GGUF', 'Q4_K_M', 2.5)


def system_ram_gb():
    """Total physical RAM in GB, or None when it cannot be determined."""
    try:
        return os.sysconf('SC_PHYS_PAGES') * os.sysconf('SC_PAGE_SIZE') / 1e9
    except (AttributeError, OSError, ValueError):
        pass
    try:  # Windows
        import ctypes

        class _Status(ctypes.Structure):
            _fields_ = [('length', ctypes.c_ulong), ('load', ctypes.c_ulong),
                        ('total_phys', ctypes.c_ulonglong), ('avail_phys', ctypes.c_ulonglong),
                        ('total_page', ctypes.c_ulonglong), ('avail_page', ctypes.c_ulonglong),
                        ('total_virt', ctypes.c_ulonglong), ('avail_virt', ctypes.c_ulonglong),
                        ('avail_ext', ctypes.c_ulonglong)]

        status = _Status(length=ctypes.sizeof(_Status))
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return status.total_phys / 1e9
    except Exception:
        pass
    return None


def recommend(vram_mb=0, ram_gb=None):
    """Pick a model/quantisation for the given VRAM (MiB) and RAM (GB).

    Returns a dict with the model repo, quantisation, file size, how the
    weights split between VRAM and RAM, and a plain-language verdict.
    """
    vram_gb = (vram_mb or 0) / 1024
    ram = ram_gb if ram_gb is not None else system_ram_gb()
    if vram_gb < 4:
        name, quant, size = CPU_MODEL
        return {'model': name, 'quant': quant, 'size_gb': size, 'vram_gb': round(vram_gb, 1),
                'ram_gb': None if ram is None else round(ram, 1), 'offload_gb': size,
                'verdict': 'No usable GPU: run a small model on CPU, or point '
                           '--llamacpp-url at another machine that has a GPU.'}
    # Leave the OS and the renderer some RAM; the rest can hold offloaded layers.
    usable_ram = max(0.0, (ram or 16) - 6)
    budget = vram_gb + usable_ram
    chosen = None
    for quant, size in MOE_QUANTS:
        if size + 2 <= budget:
            chosen = (quant, size)
    if chosen is None:
        quant, size = MOE_QUANTS[0]
        return {'model': MOE_REPO, 'quant': quant, 'size_gb': size, 'vram_gb': round(vram_gb, 1),
                'ram_gb': None if ram is None else round(ram, 1),
                'offload_gb': round(max(0.0, size - vram_gb), 1),
                'verdict': f'Even the smallest {quant} quant ({size:.0f} GB) exceeds the '
                           f'{budget:.0f} GB of VRAM + spare RAM here. Add RAM, use a '
                           'smaller model, or use a remote GPU machine.'}
    quant, size = chosen
    offload = max(0.0, size - vram_gb)
    verdict = ('Fits entirely in VRAM.' if offload == 0 else
               f'{vram_gb:.0f} GB stays on the GPU and about {offload:.0f} GB of '
               'expert layers live in RAM; MoE routing keeps it fast.')
    return {'model': MOE_REPO, 'quant': quant, 'size_gb': size, 'vram_gb': round(vram_gb, 1),
            'ram_gb': None if ram is None else round(ram, 1),
            'offload_gb': round(offload, 1), 'verdict': verdict}


def report():
    """Human-readable hardware report and the commands to serve the model."""
    from .comfy_setup import gpus

    found = gpus()
    vram = max((memory for _name, memory in found), default=0)
    pick = recommend(vram)
    lines = [f'GPU: {name}, {memory / 1024:.0f} GB VRAM' for name, memory in found] or \
            ['GPU: none detected (nvidia-smi not found or no NVIDIA GPU)']
    lines.append(f"RAM: {pick['ram_gb']:.0f} GB" if pick['ram_gb'] else 'RAM: unknown')
    lines.append(f"Recommended: {pick['model']} {pick['quant']} ({pick['size_gb']:.1f} GB file)")
    lines.append(pick['verdict'])
    lines.append('')
    lines.append('Serve it with llama.cpp (https://github.com/ggml-org/llama.cpp), '
                 'four parallel slots so the creative crew runs at once:')
    lines.append(f"  llama-server -hf {pick['model']}:{pick['quant']} "
                 '--host 127.0.0.1 --port 8080 --parallel 4 -ngl 99')
    lines.append('Then plan or render with:')
    lines.append('  vfg create "your brief" --planner-backend llamacpp')
    lines.append('No GPU here? Run llama-server on a machine that has one and pass '
                 '--llamacpp-url http://that-machine:8080. Briefs are sent to that '
                 'machine, so only use one you trust.')
    return lines


def origin_of(url=None):
    origin = (url or os.environ.get('VFG_LLAMACPP_URL') or DEFAULT_ORIGIN).rstrip('/')
    if not re.fullmatch(r'https?://[^\s/]+(?::\d+)?', origin):
        raise ValueError('Use a llama.cpp server origin such as http://127.0.0.1:8080.')
    return origin


def _content(text):
    """Strip reasoning blocks and code fences some models wrap JSON in."""
    text = re.sub(r'<think>.*?</think>', '', text, flags=re.S).strip()
    fence = re.fullmatch(r'```(?:json)?\s*(.*?)\s*```', text, flags=re.S)
    return fence[1] if fence else text


def chat_json(system, user, *, url=None, model=None, schema=None,
              temperature=0.35, max_tokens=2048, timeout=300):
    """One chat completion against llama-server, parsed as JSON.

    Uses the OpenAI-compatible endpoint with a JSON-schema response format
    when a schema is given, so the crew's structured replies stay valid.
    """
    origin = origin_of(url)
    body = {'model': model or os.environ.get('VFG_LLAMACPP_MODEL') or 'local',
            'messages': [{'role': 'system', 'content': system},
                         {'role': 'user', 'content': user}],
            'temperature': temperature, 'max_tokens': max_tokens, 'stream': False,
            'response_format': ({'type': 'json_schema',
                                 'json_schema': {'name': 'reply', 'strict': True, 'schema': schema}}
                                if schema else {'type': 'json_object'})}
    req = request.Request(origin + '/v1/chat/completions',
                          data=json.dumps(body).encode(),
                          headers={'Content-Type': 'application/json'})
    # A local server must not be reached through the user's HTTP proxy; a
    # remote GPU machine on the LAN should not be either.
    opener = request.build_opener(request.ProxyHandler({}))
    with opener.open(req, timeout=timeout) as response:
        raw = response.read(MAX_REPLY + 1)
    if len(raw) > MAX_REPLY:
        raise ValueError('llama.cpp response exceeded the size limit')
    envelope = json.loads(raw)
    text = envelope['choices'][0]['message']['content']
    if not isinstance(text, str):
        raise ValueError('llama.cpp did not return generated text')
    return json.loads(_content(text))
