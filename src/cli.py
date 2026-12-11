"""Interfaz de línea de comandos del pipeline.

El agente de la tarea programada solo hace tres cosas que el código no puede:
llamar al scraper de X (MCP), juzgar los hilos dudosos y pedir precios a
Bigdata. Todo lo demás pasa por aquí, que es determinista y testeable.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from dateutil import parser as dateparser

from .config import config
from . import cluster, normalize, report, store, track_record, triage


def _salida(obj) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True))


def _mes(iso: str) -> str:
    return f"tweets/{iso[:7]}.jsonl"


# ---------------------------------------------------------------- ingerir
def cmd_ingerir(args) -> int:
    crudos = json.loads(Path(args.fichero).read_text(encoding="utf-8"))
    if isinstance(crudos, dict):
        crudos = crudos.get("items") or crudos.get("data") or [crudos]

    cfg = config()["ingesta"]
    tuits = [normalize.normalizar(f) for f in crudos if f.get("text") or f.get("fullText")]
    if not cfg.get("incluir_reposts", False):
        tuits = [t for t in tuits if not t["es_repost"]]

    ya = store.claves_existentes_muchos("tweets/*.jsonl", "tweet_id")
    nuevos = [t for t in tuits if t["tweet_id"] not in ya]

    # Contexto: para agrupar hilos bien hay que mirar también lo ya guardado
    # de los últimos días, o un hilo a caballo entre dos ciclos se parte.
    corte = (datetime.now(timezone.utc) - timedelta(days=3)).isoformat()
    contexto = [t for t in store.leer_muchos("tweets/*.jsonl") if t["creado"] >= corte]
    agrupados = normalize.agrupar_hilos(nuevos + contexto)
    ids_nuevos = {t["tweet_id"] for t in nuevos}
    nuevos = [t for t in agrupados if t["tweet_id"] in ids_nuevos]

    escritos = 0
    for t in nuevos:
        escritos += store.anadir(_mes(t["creado"]), [t], clave_unica="tweet_id")

    # Triaje sobre los hilos tocados en este ciclo (incluye el contexto, para
    # reevaluar un hilo que acaba de crecer).
    hilos_tocados = {t.get("hilo_id") for t in nuevos}
    a_triar = [t for t in agrupados if t.get("hilo_id") in hilos_tocados]
    triajes = triage.triar(a_triar)

    previos = {t["hilo_id"]: t for t in store.leer("triage.jsonl")}
    for t in triajes:
        anterior = previos.get(t["hilo_id"])
        if anterior and anterior.get("resuelto"):
            t["resuelto"] = anterior["resuelto"]
            t["veredicto"] = anterior["veredicto"]
        previos[t["hilo_id"]] = t
    store.reescribir("triage.jsonl", list(previos.values()))

    menciones = cluster.menciones_desde_triaje(list(previos.values()))
    nuevas_menciones = store.anadir("mentions.jsonl", menciones, clave_unica="mencion_id")

    ideas = cluster.agrupar(list(store.leer("mentions.jsonl")))
    store.reescribir("ideas.jsonl", ideas)

    est = store.estado()
    if nuevos:
        ultimo = max(t["creado"] for t in nuevos)
        est["ultimo_creado"] = max(est.get("ultimo_creado", ""), ultimo)
    est["ultimo_ciclo"] = datetime.now(timezone.utc).isoformat()
    est["ciclos"] = est.get("ciclos", 0) + 1
    store.guardar_estado(est)

    res = {"tuits_recibidos": len(crudos), "tuits_nuevos": escritos,
           "menciones_nuevas": nuevas_menciones,
           "ideas_abiertas": sum(1 for i in ideas if i["estado"] != "cerrada"),
           "triaje": triage.resumen(triajes), "estado": est}
    Path(store.data_dir() / "ultimo_ciclo.json").write_text(
        json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    _salida(res)
    return 0


# ------------------------------------------------------------- desde-cuando
def cmd_desde_cuando(args) -> int:
    """Timestamp Unix que hay que pasar a `sinceTime` del scraper."""
    cfg = config()["ingesta"]
    est = store.estado()
    tope = datetime.now(timezone.utc) - timedelta(days=cfg["dias_max_sin_watermark"])
    if est.get("ultimo_creado"):
        desde = max(dateparser.parse(est["ultimo_creado"]), tope)
    else:
        desde = tope
    _salida({"sinceTime": int(desde.timestamp()),
             "sinceDate": desde.date().isoformat(),
             "desde_iso": desde.isoformat(),
             "lista_url": config()["lista"]["url"],
             "max_filas": cfg["max_filas_por_ciclo"],
             "watermark_previo": est.get("ultimo_creado")})
    return 0


# --------------------------------------------------------------- pendientes
def cmd_pendientes(args) -> int:
    dudosos = [{"hilo_id": t["hilo_id"], "url": t["url"], "autores": t["autores"],
                "motivo": t["motivo"], "creado": t["creado"],
                "situaciones": [s["situacion"] for s in t["situaciones"]],
                "entidades": [e["simbolo"] for e in t["entidades"]]}
               for t in store.leer("triage.jsonl")
               if t["veredicto"] == "dudoso" and not t.get("resuelto")]

    resueltas = {e["simbolo"]: e for e in store.leer("entities.jsonl")}
    sin_resolver = sorted({m["simbolo"] for m in store.leer("mentions.jsonl")
                           if m["simbolo"] not in resueltas})

    cfg = config()["triaje"]
    ideas = [i for i in store.leer("ideas.jsonl") if i["estado"] != "cerrada"]
    ideas.sort(key=lambda x: (x["prioridad"], -x["n_autores"]))
    _salida({
        "hilos_dudosos": dudosos[:50],
        "entidades_sin_resolver": sin_resolver,
        "precios_pendientes": track_record.menciones_pendientes_de_precio()[:200],
        "ideas_para_dossier": [
            {"idea_id": i["idea_id"], "simbolo": i["simbolo"],
             "situacion": i["situacion"], "skill": i["skill"],
             "n_autores": i["n_autores"], "autores": i["autores"]}
            for i in ideas[: cfg["max_dossiers_por_ciclo"]]],
    })
    return 0


# ----------------------------------------------------------------- resolver
def cmd_resolver(args) -> int:
    """Escribe de vuelta los juicios del agente.

    Formato: {"hilos": [{"hilo_id":..., "veredicto":"candidato|descartado",
                          "entidades":[{"simbolo":"ABC"}], "nota":"..."}],
              "entidades": [{"simbolo":"ABC","entity_id":"D8442A","nombre":"..."}]}
    """
    datos = json.loads(Path(args.fichero).read_text(encoding="utf-8"))
    ents = datos.get("entidades") or []
    n_ent = store.anadir("entities.jsonl", ents, clave_unica="simbolo")

    por_id = {t["hilo_id"]: t for t in store.leer("triage.jsonl")}
    n_hilos = 0
    for h in datos.get("hilos") or []:
        t = por_id.get(h["hilo_id"])
        if not t:
            continue
        if h["veredicto"] not in triage.VEREDICTOS:
            raise SystemExit(f"veredicto inválido: {h['veredicto']}")
        t["veredicto"] = h["veredicto"]
        t["resuelto"] = {"por": "llm", "nota": h.get("nota", ""),
                         "cuando": datetime.now(timezone.utc).isoformat()}
        if h.get("entidades"):
            t["entidades"] = [{"simbolo": e["simbolo"].upper(), "fuente": "llm",
                               "es_equity_probable": True} for e in h["entidades"]]
        if h.get("situaciones"):
            det = triage.detectar_situaciones(" ".join(h["situaciones"]))
            t["situaciones"] = det or t["situaciones"]
        n_hilos += 1
    store.reescribir("triage.jsonl", list(por_id.values()))

    menciones = cluster.menciones_desde_triaje(list(por_id.values()))
    n_men = store.anadir("mentions.jsonl", menciones, clave_unica="mencion_id")
    # Propaga entity_id ya conocido a las menciones.
    idx_ent = {e["simbolo"]: e for e in store.leer("entities.jsonl")}
    filas = []
    for m in store.leer("mentions.jsonl"):
        if not m.get("entity_id") and m["simbolo"] in idx_ent:
            m["entity_id"] = idx_ent[m["simbolo"]].get("entity_id")
        filas.append(m)
    store.reescribir("mentions.jsonl", filas)

    ideas = cluster.agrupar(filas)
    store.reescribir("ideas.jsonl", ideas)
    _salida({"hilos_resueltos": n_hilos, "entidades_nuevas": n_ent,
             "menciones_nuevas": n_men,
             "ideas_abiertas": sum(1 for i in ideas if i["estado"] != "cerrada")})
    return 0


# ------------------------------------------------------------------ precios
def cmd_precios(args) -> int:
    """Formato: [{"simbolo":"ABC","fecha":"2025-12-10","cierre":12.34}, ...]"""
    datos = json.loads(Path(args.fichero).read_text(encoding="utf-8"))
    filas = [{"simbolo": d["simbolo"].upper(), "fecha": d["fecha"][:10],
              "cierre": float(d["cierre"]),
              "clave": f"{d['simbolo'].upper()}|{d['fecha'][:10]}"} for d in datos]
    n = store.anadir("prices.jsonl", filas, clave_unica="clave")
    _salida({"precios_nuevos": n, "recibidos": len(filas)})
    return 0


# ------------------------------------------------------------------ puntuar
def cmd_puntuar(args) -> int:
    _salida(track_record.recalcular_y_guardar())
    return 0


# ------------------------------------------------------------------ informe
def cmd_informe(args) -> int:
    res_path = store.data_dir() / "ultimo_ciclo.json"
    res = json.loads(res_path.read_text(encoding="utf-8")) if res_path.exists() else {
        "tuits_nuevos": 0, "triaje": {"total": 0, "veredictos":
                                      {"candidato": 0, "dudoso": 0, "descartado": 0}}}
    dossiers = json.loads(Path(args.dossiers).read_text(encoding="utf-8")) if args.dossiers else {}
    limitaciones = json.loads(Path(args.limitaciones).read_text(encoding="utf-8")) if args.limitaciones else None
    html = report.construir(res, dossiers, limitaciones)
    destino = report.guardar(html, Path(args.salida) if args.salida else None)
    _salida({"informe": str(destino), "bytes": len(html)})
    return 0


# ------------------------------------------------------------------- estado
def cmd_estado(args) -> int:
    ideas = list(store.leer("ideas.jsonl"))
    _salida({
        "estado": store.estado(),
        "tuits": sum(1 for _ in store.leer_muchos("tweets/*.jsonl")),
        "hilos_triados": sum(1 for _ in store.leer("triage.jsonl")),
        "menciones": sum(1 for _ in store.leer("mentions.jsonl")),
        "ideas": len(ideas),
        "ideas_abiertas": sum(1 for i in ideas if i["estado"] != "cerrada"),
        "precios": sum(1 for _ in store.leer("prices.jsonl")),
        "entidades_resueltas": sum(1 for _ in store.leer("entities.jsonl")),
    })
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="agente", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("desde-cuando", help="parámetros de ingesta para el scraper")
    s.set_defaults(func=cmd_desde_cuando)

    s = sub.add_parser("ingerir", help="normaliza y archiva tuits crudos")
    s.add_argument("--fichero", required=True)
    s.set_defaults(func=cmd_ingerir)

    s = sub.add_parser("pendientes", help="qué necesita juicio del agente")
    s.set_defaults(func=cmd_pendientes)

    s = sub.add_parser("resolver", help="escribe juicios y entidades resueltas")
    s.add_argument("--fichero", required=True)
    s.set_defaults(func=cmd_resolver)

    s = sub.add_parser("precios", help="añade cierres")
    s.add_argument("--fichero", required=True)
    s.set_defaults(func=cmd_precios)

    s = sub.add_parser("puntuar", help="recalcula rendimiento forward por autor")
    s.set_defaults(func=cmd_puntuar)

    s = sub.add_parser("informe", help="construye el HTML del ciclo")
    s.add_argument("--dossiers")
    s.add_argument("--limitaciones")
    s.add_argument("--salida")
    s.set_defaults(func=cmd_informe)

    s = sub.add_parser("estado", help="resumen del almacén")
    s.set_defaults(func=cmd_estado)

    a = p.parse_args(argv)
    return a.func(a)


if __name__ == "__main__":
    sys.exit(main())
