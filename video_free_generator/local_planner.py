"""Discover one explicitly supported local Ollama model or install it on request."""
import json
import os
import shutil
import subprocess
from urllib import request

MODEL = 'qwen3:4b'
ORIGIN = 'http://127.0.0.1:11434'


def choose_model(setting):
    if setting:
        if setting.lower() in ('basic','none'):
            return None
        if 'cloud' in setting.lower():
            raise ValueError('Choose a downloaded local model for the offline planner.')
        return setting
    try:
        # Never route a local model inventory through the user's HTTP proxy.
        opener = request.build_opener(request.ProxyHandler({}))
        with opener.open(ORIGIN+'/api/tags', timeout=.4) as response:
            rows = json.load(response).get('models', [])
        return MODEL if any(item.get('name') == MODEL for item in rows) else None
    except (OSError,ValueError,TypeError,AttributeError):
        return None


def install_planner():
    binary = shutil.which('ollama')
    if not binary:
        raise RuntimeError('Install and start Ollama from https://ollama.com/download, then run vfg setup-planner.')
    env = dict(os.environ, OLLAMA_HOST=ORIGIN)
    result = subprocess.run([binary, 'pull', MODEL],env=env)
    if result.returncode:
        raise RuntimeError('Ollama could not download the model. Check the local service and available disk space.')
    return MODEL
