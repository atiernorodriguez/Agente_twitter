"""Construye el informe HTML del ciclo."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from .config import RAIZ, config, situaciones_compiladas
from . import store, track_record


def _entorno() -> Environment:
    return Environment(
        loader=FileSystemLoader(str(RAIZ / "templates")),
        autoescape=select_autoescape(["html", "jinja"]),
        trim_blocks=True, lstrip_blocks=True,
    )


def _urls_de_idea(idea: dict, menciones_idx: dict) -> list[str]:
    urls = []
    for mid in idea.get("menciones", []):
        m = menciones_idx.get(mid)
        if m and m.get("url") and m["url"] not in urls:
            urls.append(m["url"])
    return urls[:5]


def construir(resumen_ciclo: dict, dossiers: dict[str, str] | None = None,
              limitaciones: list[str] | None = None) -> str:
    cfg = config()
    dossiers = dossiers or {}
    menciones_idx = {m["mencion_id"]: m for m in store.leer("mentions.jsonl")}
    scores = {s["autor"]: s for s in store.leer("author_scores.jsonl")}
    sits = situaciones_compiladas()

    ideas = []
    for i in store.leer("ideas.jsonl"):
        if i.get("estado") == "cerrada":
            continue
        vals = [scores[a]["score"] for a in i["autores"]
                if a in scores and scores[a].get("score") is not None]
        ideas.append({**i,
                      "etiqueta": sits.get(i["situacion"], {}).get("etiqueta"),
                      "urls": _urls_de_idea(i, menciones_idx),
                      "dossier": dossiers.get(i["idea_id"]),
                      "score_fuentes": round(sum(vals) / len(vals), 4) if vals else None})
    ideas.sort(key=lambda x: (x["prioridad"], -(x["score_fuentes"] or -9), -x["n_autores"]))
    ideas = ideas[: cfg["informe"]["max_ideas_en_cuerpo"]]

    dudosos = [t for t in store.leer("triage.jsonl")
               if t["veredicto"] == "dudoso" and not t.get("resuelto")]

    autores = sorted(scores.values(),
                     key=lambda x: (x.get("score") is None, -(x.get("score") or 0)))[:15]

    fecha = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    plantilla = _entorno().get_template("informe.html.jinja")
    return plantilla.render(
        titulo=cfg["informe"]["asunto"].format(fecha=fecha),
        fecha=fecha, res=resumen_ciclo, ideas=ideas, dudosos=dudosos[:20],
        autores=autores,
        limitaciones=limitaciones or ["Nada que señalar en este ciclo."],
    )


def guardar(html: str, destino: Path | None = None) -> Path:
    destino = destino or (RAIZ / "data" / "informes" /
                          f"{datetime.now(timezone.utc):%Y-%m-%d}.html")
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(html, encoding="utf-8")
    return destino
