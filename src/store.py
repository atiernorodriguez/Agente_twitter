"""Almacén append-only en JSONL.

Por qué JSONL y no SQLite en disco: el contenedor es efímero, el estado se
commitea a git en cada ciclo y un .db binario no es diffable ni mergeable.
SQLite se reconstruye en memoria cuando hace falta consultar (ver db.py).
"""
from __future__ import annotations

import json
import os
import tempfile
from collections.abc import Iterator, Iterable
from pathlib import Path

from .config import data_dir


def _ruta(nombre: str) -> Path:
    p = data_dir() / nombre
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def leer(nombre: str) -> Iterator[dict]:
    p = _ruta(nombre)
    if not p.exists():
        return
    with p.open(encoding="utf-8") as fh:
        for n, linea in enumerate(fh, 1):
            linea = linea.strip()
            if not linea:
                continue
            try:
                yield json.loads(linea)
            except json.JSONDecodeError as e:
                raise ValueError(f"{nombre}:{n} JSON inválido: {e}") from e


def leer_muchos(patron: str) -> Iterator[dict]:
    """Lee todos los ficheros que casan con un glob, en orden de nombre."""
    base = data_dir()
    if not base.exists():
        return
    for p in sorted(base.glob(patron)):
        with p.open(encoding="utf-8") as fh:
            for linea in fh:
                linea = linea.strip()
                if linea:
                    yield json.loads(linea)


def claves_existentes(nombre: str, clave: str) -> set:
    return {r[clave] for r in leer(nombre) if clave in r}


def claves_existentes_muchos(patron: str, clave: str) -> set:
    return {r[clave] for r in leer_muchos(patron) if clave in r}


def anadir(nombre: str, filas: Iterable[dict], clave_unica: str | None = None) -> int:
    """Añade filas. Con clave_unica, descarta las que ya estén en el fichero.

    Devuelve el número de filas escritas realmente.
    """
    filas = list(filas)
    if not filas:
        return 0
    p = _ruta(nombre)
    if clave_unica:
        vistas = claves_existentes(nombre, clave_unica)
        nuevas, lote = [], set()
        for f in filas:
            k = f.get(clave_unica)
            if k is None or (k not in vistas and k not in lote):
                nuevas.append(f)
                if k is not None:
                    lote.add(k)
        filas = nuevas
    if not filas:
        return 0
    with p.open("a", encoding="utf-8") as fh:
        for f in filas:
            fh.write(json.dumps(f, ensure_ascii=False, sort_keys=True) + "\n")
    return len(filas)


def reescribir(nombre: str, filas: Iterable[dict]) -> int:
    """Reescribe el fichero completo de forma atómica. Usar solo para
    ficheros derivados (ideas, puntuaciones), nunca para los crudos."""
    p = _ruta(nombre)
    filas = list(filas)
    fd, tmp = tempfile.mkstemp(dir=str(p.parent), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            for f in filas:
                fh.write(json.dumps(f, ensure_ascii=False, sort_keys=True) + "\n")
        os.replace(tmp, p)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise
    return len(filas)


def estado() -> dict:
    p = _ruta("state.json")
    if not p.exists():
        return {}
    return json.loads(p.read_text(encoding="utf-8"))


def guardar_estado(d: dict) -> None:
    p = _ruta("state.json")
    fd, tmp = tempfile.mkstemp(dir=str(p.parent), suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(d, fh, ensure_ascii=False, indent=2, sort_keys=True)
    os.replace(tmp, p)
