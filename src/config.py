"""Carga de configuración y taxonomía."""
from __future__ import annotations

import os
import re
from functools import lru_cache
from pathlib import Path

import yaml

RAIZ = Path(__file__).resolve().parent.parent
CONFIG_DIR = RAIZ / "config"
def data_dir() -> Path:
    """Resuelto en cada llamada, no al importar: el directorio de datos
    puede cambiar entre ejecuciones (pruebas, ciclos aislados)."""
    return Path(os.environ.get("AGENTE_DATA_DIR") or (RAIZ / "data"))


@lru_cache(maxsize=None)
def config() -> dict:
    return yaml.safe_load((CONFIG_DIR / "config.yaml").read_text(encoding="utf-8"))


@lru_cache(maxsize=None)
def taxonomia() -> dict:
    return yaml.safe_load((CONFIG_DIR / "taxonomia.yaml").read_text(encoding="utf-8")) \
        if (CONFIG_DIR / "taxonomia.yaml").exists() \
        else yaml.safe_load((CONFIG_DIR / "taxonomy.yaml").read_text(encoding="utf-8"))


@lru_cache(maxsize=None)
def situaciones_compiladas() -> dict[str, dict]:
    """{clave: {etiqueta, skill, prioridad, regex: [compilados]}}"""
    out = {}
    for clave, v in taxonomia()["situaciones"].items():
        out[clave] = {
            "etiqueta": v["etiqueta"],
            "skill": v.get("skill"),
            "prioridad": v.get("prioridad", 3),
            "regex": [re.compile(p, re.I) for p in v["patrones"]],
        }
    return out


@lru_cache(maxsize=None)
def ruido_compilado() -> list[re.Pattern]:
    return [re.compile(p, re.I) for p in taxonomia().get("ruido", [])]


@lru_cache(maxsize=None)
def aliases() -> dict[str, str]:
    """Nombre de empresa (minúsculas) -> ticker. Caché que crece con el uso."""
    f = CONFIG_DIR / "aliases.yaml"
    if not f.exists():
        return {}
    d = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
    return {k.lower(): v for k, v in d.items()}
