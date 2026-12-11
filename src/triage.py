"""Prefiltro determinista. Decide qué hilos merecen gasto de LLM.

Regla: un hilo pasa a dossier solo si tiene (a) una entidad de renta variable
plausible y (b) al menos una situación especial de la taxonomía. Lo demás es
`descartado` (sin coste) o `dudoso` (lote para el clasificador LLM).
"""
from __future__ import annotations

from .config import config, ruido_compilado, situaciones_compiladas
from .normalize import extraer_entidades, texto_de_hilo

VEREDICTOS = ("descartado", "dudoso", "candidato")


def detectar_situaciones(texto: str) -> list[dict]:
    out = []
    for clave, s in situaciones_compiladas().items():
        aciertos = [r.pattern for r in s["regex"] if r.search(texto)]
        if aciertos:
            out.append({
                "situacion": clave,
                "etiqueta": s["etiqueta"],
                "prioridad": s["prioridad"],
                "skill": s["skill"],
                "patrones": aciertos[:4],
            })
    out.sort(key=lambda x: (x["prioridad"], x["situacion"]))
    return out


def es_ruido(texto: str) -> bool:
    return any(r.search(texto) for r in ruido_compilado())


def triar_hilo(hilo_id: str, tuits: list[dict]) -> dict:
    cfg = config()["triaje"]
    texto = texto_de_hilo(tuits)
    autores = sorted({t["autor"] for t in tuits})
    views = max(t["metricas"]["views"] for t in tuits)

    base = {
        "hilo_id": hilo_id,
        "autores": autores,
        "tweet_ids": [t["tweet_id"] for t in sorted(tuits, key=lambda x: x["creado"])],
        "url": sorted(tuits, key=lambda x: x["creado"])[0]["url"],
        "creado": min(t["creado"] for t in tuits),
        "views": views,
        "caracteres": len(texto),
    }

    if any(a in cfg.get("descartar_autores") or [] for a in autores):
        return {**base, "veredicto": "descartado", "motivo": "autor_en_lista_negra",
                "situaciones": [], "entidades": []}

    entidades = [e for e in extraer_entidades(texto) if e["es_equity_probable"]]
    situaciones = detectar_situaciones(texto)

    if views < cfg.get("min_views", 0):
        return {**base, "veredicto": "descartado", "motivo": "pocas_views",
                "situaciones": situaciones, "entidades": entidades}

    if not situaciones:
        # Sin situación especial no hay nada que analizar en este alcance.
        motivo = "sin_situacion_especial"
        if es_ruido(texto) and not entidades:
            motivo = "ruido"
        return {**base, "veredicto": "descartado", "motivo": motivo,
                "situaciones": [], "entidades": entidades}

    if not entidades:
        # Hay situación pero no sabemos de qué empresa: el LLM puede
        # reconocer el nombre escrito en prosa. Merece el gasto.
        return {**base, "veredicto": "dudoso", "motivo": "situacion_sin_entidad",
                "situaciones": situaciones, "entidades": []}

    if base["caracteres"] < 60 and max(s["prioridad"] for s in situaciones) >= 3:
        return {**base, "veredicto": "dudoso", "motivo": "senal_debil",
                "situaciones": situaciones, "entidades": entidades}

    return {**base, "veredicto": "candidato", "motivo": "entidad_y_situacion",
            "situaciones": situaciones, "entidades": entidades}


def triar(tuits: list[dict]) -> list[dict]:
    """tuits ya normalizados y con hilo_id."""
    hilos: dict[str, list[dict]] = {}
    for t in tuits:
        hilos.setdefault(t.get("hilo_id") or t["tweet_id"], []).append(t)
    return [triar_hilo(h, g) for h, g in sorted(hilos.items())]


def resumen(triajes: list[dict]) -> dict:
    r = {v: 0 for v in VEREDICTOS}
    motivos: dict[str, int] = {}
    for t in triajes:
        r[t["veredicto"]] += 1
        motivos[t["motivo"]] = motivos.get(t["motivo"], 0) + 1
    return {"veredictos": r, "motivos": motivos, "total": len(triajes)}
