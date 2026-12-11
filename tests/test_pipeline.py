"""Pruebas del núcleo determinista. `python3 -m unittest discover tests`"""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent


class BasePipeline(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        os.environ["AGENTE_DATA_DIR"] = self.dir
        for m in list(__import__("sys").modules):
            if m.startswith("src."):
                del __import__("sys").modules[m]
        import sys
        sys.path.insert(0, str(RAIZ))

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)
        os.environ.pop("AGENTE_DATA_DIR", None)


class TestNormalizacion(BasePipeline):
    def test_handle_y_fecha(self):
        from src.normalize import normalizar
        t = normalizar({"id": "9", "author": {"username": "@Mixed_Case"},
                        "text": "hola", "createdAt": "Wed Dec 10 11:00:00 +0000 2025"})
        self.assertEqual(t["autor"], "mixed_case")
        self.assertTrue(t["creado"].startswith("2025-12-10T11:00:00"))

    def test_id_sintetico_estable(self):
        from src.normalize import normalizar
        a = normalizar({"author": "x", "text": "t", "createdAt": "2025-01-01T00:00:00Z"})
        b = normalizar({"author": "x", "text": "t", "createdAt": "2025-01-01T00:00:00Z"})
        self.assertEqual(a["tweet_id"], b["tweet_id"])

    def test_cripto_y_indices_no_son_equity(self):
        from src.normalize import extraer_entidades
        s = {e["simbolo"]: e["es_equity_probable"]
             for e in extraer_entidades("$BTC $SPY $ABC")}
        self.assertFalse(s["BTC"])
        self.assertFalse(s["SPY"])
        self.assertTrue(s["ABC"])

    def test_hilo_se_corta_por_ventana(self):
        from src.normalize import agrupar_hilos, normalizar
        f = [{"id": "1", "author": "a", "text": "x", "createdAt": "2025-12-10T10:00:00Z"},
             {"id": "2", "author": "a", "text": "y", "createdAt": "2025-12-10T10:10:00Z"},
             {"id": "3", "author": "a", "text": "z", "createdAt": "2025-12-10T13:00:00Z"}]
        g = {t["tweet_id"]: t["hilo_id"] for t in agrupar_hilos([normalizar(x) for x in f])}
        self.assertEqual(g["1"], g["2"])
        self.assertNotEqual(g["1"], g["3"])


class TestTriaje(BasePipeline):
    def _hilo(self, texto, views=5000):
        from src.normalize import normalizar
        return [normalizar({"id": "1", "author": "a", "text": texto,
                            "createdAt": "2025-12-10T10:00:00Z", "viewCount": views})]

    def test_sin_situacion_se_descarta(self):
        from src.triage import triar_hilo
        r = triar_hilo("h", self._hilo("$ABC me gusta mucho a largo plazo"))
        self.assertEqual(r["veredicto"], "descartado")
        self.assertEqual(r["motivo"], "sin_situacion_especial")

    def test_entidad_y_situacion_es_candidato(self):
        from src.triage import triar_hilo
        r = triar_hilo("h", self._hilo("$ABC anuncia un spin-off de su filial industrial, Form 10 presentado"))
        self.assertEqual(r["veredicto"], "candidato")
        self.assertIn("spinoff", [s["situacion"] for s in r["situaciones"]])

    def test_situacion_sin_entidad_va_al_llm(self):
        from src.triage import triar_hilo
        r = triar_hilo("h", self._hilo("Nomura en conversaciones para ser adquirida, propuesta no vinculante"))
        self.assertEqual(r["veredicto"], "dudoso")
        self.assertEqual(r["motivo"], "situacion_sin_entidad")

    def test_solo_cripto_no_pasa(self):
        from src.triage import triar_hilo
        r = triar_hilo("h", self._hilo("$BTC a la luna, NFA"))
        self.assertEqual(r["veredicto"], "descartado")


class TestClustering(BasePipeline):
    def _mencion(self, autor, dia, simbolo="ABC", situacion="spinoff"):
        return {"mencion_id": f"{autor}:{dia}:{simbolo}", "hilo_id": f"{autor}:{dia}",
                "url": "u", "autor": autor, "creado": f"2025-12-{dia}T10:00:00+00:00",
                "simbolo": simbolo, "fuente_entidad": "cashtag", "situacion": situacion,
                "prioridad": 1, "skill": "s", "views": 10}

    def test_misma_idea_varios_autores_es_una_idea(self):
        from src.cluster import agrupar
        ideas = agrupar([self._mencion("a", "09"), self._mencion("b", "10"),
                         self._mencion("c", "11")])
        self.assertEqual(len(ideas), 1)
        self.assertEqual(ideas[0]["n_autores"], 3)

    def test_fuera_de_ventana_abre_idea_nueva(self):
        from src.cluster import agrupar
        ideas = agrupar([self._mencion("a", "01"), self._mencion("a", "28")])
        self.assertEqual(len(ideas), 2)

    def test_distinta_situacion_distinta_idea(self):
        from src.cluster import agrupar
        ideas = agrupar([self._mencion("a", "09"),
                         self._mencion("a", "09", situacion="merger_arb")])
        self.assertEqual(len(ideas), 2)


class TestTrackRecord(BasePipeline):
    def test_rendimiento_forward(self):
        from src import store, track_record
        store.anadir("mentions.jsonl", [{
            "mencion_id": "m1", "autor": "a", "simbolo": "ABC",
            "creado": "2025-01-01T10:00:00+00:00", "situacion": "spinoff"}])
        store.anadir("prices.jsonl", [
            {"simbolo": "ABC", "fecha": "2025-01-01", "cierre": 100.0},
            {"simbolo": "ABC", "fecha": "2025-01-31", "cierre": 110.0}])
        r = track_record.rendimientos()
        self.assertEqual(len(r), 1)
        self.assertAlmostEqual(r[0]["ret_30"], 0.10, places=3)

    def test_fin_de_semana_usa_siguiente_habil(self):
        from src import store, track_record
        store.anadir("mentions.jsonl", [{
            "mencion_id": "m1", "autor": "a", "simbolo": "ABC",
            "creado": "2025-01-04T10:00:00+00:00", "situacion": "spinoff"}])
        store.anadir("prices.jsonl", [{"simbolo": "ABC", "fecha": "2025-01-06",
                                       "cierre": 50.0}])
        self.assertEqual(track_record.rendimientos()[0]["precio_0"], 50.0)


class TestAlmacen(BasePipeline):
    def test_append_dedup(self):
        from src import store
        f = [{"k": "1"}, {"k": "1"}, {"k": "2"}]
        self.assertEqual(store.anadir("t.jsonl", f, clave_unica="k"), 2)
        self.assertEqual(store.anadir("t.jsonl", [{"k": "2"}], clave_unica="k"), 0)

    def test_ingesta_es_idempotente(self):
        import subprocess
        crudos = [{"id": "1", "author": "a", "text": "$ABC spin-off anunciado",
                   "createdAt": "2025-12-10T10:00:00Z", "viewCount": 9000}]
        f = Path(self.dir) / "crudos.json"
        f.write_text(json.dumps(crudos))
        env = {**os.environ, "AGENTE_DATA_DIR": self.dir}
        salidas = []
        for _ in range(2):
            p = subprocess.run(["python3", "-m", "src.cli", "ingerir", "--fichero", str(f)],
                               cwd=str(RAIZ), env=env, capture_output=True, text=True)
            self.assertEqual(p.returncode, 0, p.stderr)
            salidas.append(json.loads(p.stdout))
        self.assertEqual(salidas[0]["tuits_nuevos"], 1)
        self.assertEqual(salidas[1]["tuits_nuevos"], 0)
        self.assertEqual(salidas[1]["menciones_nuevas"], 0)


if __name__ == "__main__":
    unittest.main()
