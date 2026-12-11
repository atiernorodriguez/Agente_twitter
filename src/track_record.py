"""Puntuación de fuentes por rendimiento forward.

Esto es el corazón del sistema: sin rendimiento forward medido, una lista de
twiteros es un amplificador del que más grita. Cada mención guarda el precio
del día de la mención; después se mide a 30/90/180/365 días.
"""
from __future__ import annotations

import statistics
from datetime import timedelta

from dateutil import parser as dateparser

from .config import config
from . import store


def _fecha(s: str):
    return dateparser.parse(s)


def precios_indexados() -> dict[tuple[str, str], float]:
    """{(simbolo, 'YYYY-MM-DD'): cierre}"""
    out = {}
    for p in store.leer("prices.jsonl"):
        out[(p["simbolo"].upper(), p["fecha"][:10])] = float(p["cierre"])
    return out


def _precio_cercano(idx, simbolo: str, dia, margen_dias: int = 5):
    """Cierre en `dia` o en el primer día hábil siguiente dentro del margen."""
    for d in range(margen_dias + 1):
        k = (simbolo.upper(), (dia + timedelta(days=d)).date().isoformat())
        if k in idx:
            return idx[k]
    return None


def menciones_pendientes_de_precio(hoy=None) -> list[dict]:
    """Qué precios hay que pedir. El agente usa esto para llamar a
    bigdata_get_stock_prices solo donde hace falta."""
    from datetime import datetime, timezone
    hoy = hoy or datetime.now(timezone.utc)
    idx = precios_indexados()
    horizontes = config()["track_record"]["horizontes_dias"]
    pendientes = []
    for m in store.leer("mentions.jsonl"):
        simbolo, inicio = m["simbolo"], _fecha(m["creado"])
        faltan = []
        # El cierre del propio día de la mención no existe hasta que el mercado
        # cierra. Pedirlo en el ciclo de las 16h solo gasta llamadas: se rellena
        # en el ciclo siguiente.
        cierre_disponible = (hoy - inicio).total_seconds() >= 86400
        if cierre_disponible and _precio_cercano(idx, simbolo, inicio) is None:
            faltan.append(0)
        for h in horizontes:
            objetivo = inicio + timedelta(days=h)
            if objetivo > hoy - timedelta(days=1):
                continue
            if _precio_cercano(idx, simbolo, objetivo) is None:
                faltan.append(h)
        if faltan:
            pendientes.append({
                "mencion_id": m["mencion_id"],
                "simbolo": simbolo,
                "entity_id": m.get("entity_id"),
                "desde": inicio.date().isoformat(),
                "horizontes_faltantes": faltan,
            })
    return pendientes


def rendimientos() -> list[dict]:
    """Rendimiento forward por mención, con los datos de precio disponibles."""
    idx = precios_indexados()
    horizontes = config()["track_record"]["horizontes_dias"]
    out = []
    for m in store.leer("mentions.jsonl"):
        simbolo, inicio = m["simbolo"], _fecha(m["creado"])
        p0 = _precio_cercano(idx, simbolo, inicio)
        if p0 in (None, 0):
            continue
        fila = {"mencion_id": m["mencion_id"], "autor": m["autor"],
                "simbolo": simbolo, "situacion": m["situacion"],
                "creado": m["creado"], "precio_0": p0}
        for h in horizontes:
            pt = _precio_cercano(idx, simbolo, inicio + timedelta(days=h))
            fila[f"ret_{h}"] = None if pt is None else round((pt / p0) - 1, 4)
        out.append(fila)
    return out


def puntuar_autores(rets: list[dict] | None = None) -> list[dict]:
    rets = rets if rets is not None else rendimientos()
    horizontes = config()["track_record"]["horizontes_dias"]
    minimo = config()["track_record"]["min_menciones_para_puntuar"]
    por_autor: dict[str, list[dict]] = {}
    for r in rets:
        por_autor.setdefault(r["autor"], []).append(r)

    salida = []
    for autor, filas in por_autor.items():
        fila = {"autor": autor, "n_menciones": len(filas),
                "puntuable": len(filas) >= minimo}
        for h in horizontes:
            vals = [f[f"ret_{h}"] for f in filas if f.get(f"ret_{h}") is not None]
            if not vals:
                fila[f"n_{h}"] = 0
                continue
            fila[f"n_{h}"] = len(vals)
            fila[f"mediana_{h}"] = round(statistics.median(vals), 4)
            fila[f"media_{h}"] = round(statistics.fmean(vals), 4)
            fila[f"acierto_{h}"] = round(sum(1 for v in vals if v > 0) / len(vals), 3)
            fila[f"peor_{h}"] = round(min(vals), 4)
        # Puntuación compuesta: mediana a 90d ponderada por tasa de acierto.
        med = fila.get("mediana_90")
        acierto = fila.get("acierto_90")
        fila["score"] = round(med * acierto, 4) if med is not None and acierto else None
        salida.append(fila)

    salida.sort(key=lambda x: (x["score"] is None, -(x["score"] or 0)))
    return salida


def recalcular_y_guardar() -> dict:
    rets = rendimientos()
    scores = puntuar_autores(rets)
    store.reescribir("returns.jsonl", rets)
    store.reescribir("author_scores.jsonl", scores)
    puntuables = [s for s in scores if s["puntuable"]]
    return {"menciones_con_precio": len(rets), "autores": len(scores),
            "autores_puntuables": len(puntuables),
            "top": [(s["autor"], s["score"]) for s in puntuables[:5]]}
