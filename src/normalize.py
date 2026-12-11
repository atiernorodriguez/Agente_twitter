"""Normalización de tuits crudos de Apify a registros canónicos."""
from __future__ import annotations

import hashlib
import re
from datetime import datetime, timedelta, timezone

from dateutil import parser as dateparser

from .config import aliases

# Cashtags: $AAPL, $BRK.B, $IAG.MC. Dos a seis letras, sufijo opcional.
RE_CASHTAG = re.compile(r"\$([A-Za-z]{1,6}(?:[.\-][A-Za-z]{1,3})?)\b")
# (NYSE: ABC) / NASDAQ:ABCD / BME: SAN / LSE:ABC
RE_BOLSA = re.compile(
    r"\b(?:NYSE|NASDAQ|NYSEAMERICAN|AMEX|OTC|OTCMKTS|LSE|LON|BME|BMEGR|EPA|ETR|FRA|TSX|TSXV|ASX|HKG|SWX|BIT|AMS|BRU|LIS|STO|CPH|OSL|HEL|WSE|TASE|KRX|TYO|SHA|SHE|NSE|BSE|JSE|BVMF|BMV)\s*[:\-]\s*([A-Za-z]{1,6}(?:\.[A-Za-z]{1,3})?)\b",
    re.I,
)
RE_ISIN = re.compile(r"\b([A-Z]{2}[A-Z0-9]{9}\d)\b")
RE_URL = re.compile(r"https?://\S+")
# Cashtags que son cripto o divisa: no son ideas de renta variable.
CASHTAG_NO_EQUITY = {
    "BTC", "ETH", "SOL", "XRP", "DOGE", "ADA", "BNB", "USDT", "USDC", "LTC",
    "EUR", "USD", "GBP", "JPY", "CHF", "GOLD", "XAU", "XAG", "OIL", "WTI",
    "SPX", "SPY", "QQQ", "IWM", "VIX", "DXY", "NDX", "ES", "NQ", "IBEX",
    "DAX", "CAC", "FTSE", "TLT", "HYG", "EEM", "VOO", "VTI",
}


def _iso(valor) -> str:
    if isinstance(valor, (int, float)):
        return datetime.fromtimestamp(valor, tz=timezone.utc).isoformat()
    dt = dateparser.parse(str(valor))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat()


def _handle(autor) -> str:
    if isinstance(autor, dict):
        h = autor.get("username") or autor.get("userName") or autor.get("screen_name") or ""
    else:
        h = str(autor or "")
    return h.lstrip("@").lower()


def _entero(v) -> int:
    try:
        return int(v or 0)
    except (TypeError, ValueError):
        return 0


def normalizar(fila: dict) -> dict:
    """Una fila de Apify -> registro canónico de tuit."""
    texto = fila.get("text") or fila.get("fullText") or ""
    autor = _handle(fila.get("author") or fila.get("username"))
    tid = str(fila.get("id") or fila.get("id_str") or "")
    if not tid:
        tid = "h" + hashlib.sha1(f"{autor}|{texto}".encode()).hexdigest()[:16]
    url = fila.get("url") or (f"https://x.com/{autor}/status/{tid}" if autor else "")
    return {
        "tweet_id": tid,
        "url": url,
        "autor": autor,
        "creado": _iso(fila.get("createdAt") or fila.get("created_at") or fila.get("timestamp")),
        "texto": texto,
        "texto_limpio": RE_URL.sub("", texto).strip(),
        "enlaces": RE_URL.findall(texto),
        "es_repost": bool(fila.get("isRetweet") or texto.startswith("RT @")),
        "metricas": {
            "likes": _entero(fila.get("likeCount")),
            "replies": _entero(fila.get("replyCount")),
            "reposts": _entero(fila.get("retweetCount")),
            "views": _entero(fila.get("viewCount")),
        },
    }


def extraer_entidades(texto: str) -> list[dict]:
    """Candidatos de entidad en un texto. No resuelve: solo propone.

    La resolución a rp_entity_id la hace el agente con find_securities y se
    cachea en data/entities.jsonl.
    """
    vistos, out = set(), []

    def add(simbolo: str, fuente: str):
        s = simbolo.upper()
        if s in vistos:
            return
        vistos.add(s)
        out.append({"simbolo": s, "fuente": fuente,
                    "es_equity_probable": s not in CASHTAG_NO_EQUITY})

    for m in RE_BOLSA.finditer(texto):
        add(m.group(1), "bolsa_explicita")
    for m in RE_CASHTAG.finditer(texto):
        add(m.group(1), "cashtag")
    for m in RE_ISIN.finditer(texto):
        add(m.group(1), "isin")
    bajo = texto.lower()
    for nombre, ticker in aliases().items():
        if len(nombre) >= 4 and re.search(rf"\b{re.escape(nombre)}\b", bajo):
            add(ticker, "alias")
    return out


def agrupar_hilos(tuits: list[dict], minutos: int = 20) -> list[dict]:
    """Asigna hilo_id a tuits consecutivos del mismo autor en una ventana.

    Aproximación deliberada: el scraper de listas no devuelve conversation_id,
    y un hilo partido es la forma más común de perder la mitad de una tesis.
    """
    por_autor: dict[str, list[dict]] = {}
    for t in tuits:
        por_autor.setdefault(t["autor"], []).append(t)
    for autor, grupo in por_autor.items():
        grupo.sort(key=lambda x: x["creado"])
        hilo, anterior = None, None
        for t in grupo:
            ahora = dateparser.parse(t["creado"])
            if anterior is None or (ahora - anterior) > timedelta(minutes=minutos):
                hilo = f"{autor}:{t['tweet_id']}"
            t["hilo_id"] = hilo
            anterior = ahora
    return tuits


def texto_de_hilo(tuits_del_hilo: list[dict]) -> str:
    """Concatena un hilo en orden cronológico para clasificarlo como unidad."""
    orden = sorted(tuits_del_hilo, key=lambda x: x["creado"])
    return "\n".join(t["texto_limpio"] for t in orden)
