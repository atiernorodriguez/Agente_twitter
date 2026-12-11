"""Agrupa menciones en ideas. La misma idea mencionada por cinco cuentas en
tres días es UNA idea con cinco fuentes, no cinco ideas."""
from __future__ import annotations

import hashlib
from datetime import timedelta

from dateutil import parser as dateparser

from .config import config


def _idea_id(simbolo: str, situacion: str, ancla: str) -> str:
    semilla = f"{simbolo}|{situacion}|{ancla[:10]}"
    return hashlib.sha1(semilla.encode()).hexdigest()[:12]


def menciones_desde_triaje(triajes: list[dict]) -> list[dict]:
    """Una mención = (hilo, símbolo, situación). Un hilo puede dar varias."""
    out = []
    for t in triajes:
        if t["veredicto"] != "candidato":
            continue
        for e in t["entidades"]:
            for s in t["situaciones"]:
                out.append({
                    "mencion_id": f"{t['hilo_id']}:{e['simbolo']}:{s['situacion']}",
                    "hilo_id": t["hilo_id"],
                    "url": t["url"],
                    "autor": t["autores"][0],
                    "creado": t["creado"],
                    "simbolo": e["simbolo"],
                    "fuente_entidad": e["fuente"],
                    "situacion": s["situacion"],
                    "prioridad": s["prioridad"],
                    "skill": s["skill"],
                    "views": t["views"],
                })
    return out


def agrupar(menciones: list[dict], ideas_previas: list[dict] | None = None) -> list[dict]:
    """Devuelve ideas con sus menciones. Reutiliza idea_id si una idea abierta
    del mismo (símbolo, situación) cae dentro de la ventana."""
    ventana = timedelta(days=config()["clustering"]["ventana_dias"])
    abiertas: dict[tuple, dict] = {}
    cerradas: list[dict] = []
    for i in ideas_previas or []:
        abiertas[(i["simbolo"], i["situacion"])] = dict(i)

    for m in sorted(menciones, key=lambda x: x["creado"]):
        clave = (m["simbolo"], m["situacion"])
        ahora = dateparser.parse(m["creado"])
        idea = abiertas.get(clave)
        if idea is None or (ahora - dateparser.parse(idea["ultima_mencion"])) > ventana:
            if idea is not None:
                # Fuera de ventana: la idea anterior se cierra, no se descarta.
                idea["estado"] = "cerrada"
                cerradas.append(idea)
            idea = {
                "idea_id": _idea_id(m["simbolo"], m["situacion"], m["creado"]),
                "simbolo": m["simbolo"],
                "situacion": m["situacion"],
                "prioridad": m["prioridad"],
                "skill": m["skill"],
                "primera_mencion": m["creado"],
                "ultima_mencion": m["creado"],
                "autores": [],
                "menciones": [],
                "estado": "nueva",
            }
            abiertas[clave] = idea
        else:
            idea["estado"] = "reactivada" if idea.get("estado") == "cerrada" else "activa"
        idea["ultima_mencion"] = max(idea["ultima_mencion"], m["creado"])
        if m["autor"] not in idea["autores"]:
            idea["autores"].append(m["autor"])
        if m["mencion_id"] not in idea["menciones"]:
            idea["menciones"].append(m["mencion_id"])

    ideas = cerradas + list(abiertas.values())
    for i in ideas:
        i["n_autores"] = len(i["autores"])
        i["n_menciones"] = len(i["menciones"])
    ideas.sort(key=lambda x: (x["prioridad"], -x["n_autores"], x["simbolo"]))
    return ideas
