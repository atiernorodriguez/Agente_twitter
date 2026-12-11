# Agente Twitter — ideas de situaciones especiales

Pipeline que lee una lista pública de X, filtra situaciones especiales,
verifica contra fuentes primarias y deja un borrador de correo con las ideas
que han pasado el filtro — más el rendimiento forward de cada cuenta que las
originó.

## La decisión de diseño que importa

El valor no está en resumir tuits. Está en **medir a las fuentes**. Cada
mención se guarda con fecha y precio, y se mide a 30/90/180/365 días. Sin eso,
cualquier sistema construido sobre una lista de twiteros de bolsa es un
amplificador de quien tuitea más fuerte, con sesgo de supervivencia incorporado
(nadie publica su tesis perdedora).

Segunda decisión: **el LLM solo donde hace falta juicio**. La ingesta, el
dedup, la reconstrucción de hilos, la detección de situaciones por regex y el
clustering son código determinista y testeado. El modelo interviene en tres
sitios: los hilos dudosos, la resolución de entidades y los dossiers.

## Arquitectura

```
Tarea programada (diaria)
  └─ Sesión orquestadora  ──────────────────── playbooks/ciclo_diario.md
       ├─ Apify x-list-scraper (MCP)  → crudos.json
       ├─ cli ingerir      → normaliza, dedup, hilos, triaje, ideas   [Python]
       ├─ cli pendientes   → qué necesita juicio
       ├─ juicio del agente: hilos dudosos + find_securities + precios
       ├─ cli puntuar      → rendimiento forward por autor            [Python]
       ├─ N subagentes de dossier, en paralelo ── playbooks/subagente_dossier.md
       │     └─ cada uno invoca su skill (spin-offs / arbitraje / rumores / …)
       ├─ cli informe      → HTML                                     [Python]
       ├─ Gmail create_draft
       └─ git commit + push de data/   ← imprescindible: el contenedor es efímero
```

La ingesta tiene que ser una sesión de agente, no un cron de Python:
`api.apify.com` no está en la allowlist de red, así que el scraper solo es
alcanzable como herramienta MCP.

## Estado

Append-only en JSONL commiteado a git. Nada de un `.db` binario: el contenedor
se recrea cada noche y el estado tiene que ser diffable y mergeable.

| Fichero | Contenido |
|---|---|
| `data/tweets/YYYY-MM.jsonl` | tuits normalizados, crudo canónico |
| `data/triage.jsonl` | un veredicto por hilo |
| `data/mentions.jsonl` | (hilo, símbolo, situación) — la unidad de medida |
| `data/ideas.jsonl` | menciones agrupadas en ideas |
| `data/entities.jsonl` | símbolo → `rp_entity_id` (caché) |
| `data/prices.jsonl` | cierres por símbolo y día |
| `data/returns.jsonl`, `data/author_scores.jsonl` | derivados, se reescriben |
| `data/state.json` | watermark de ingesta |

## Uso

```bash
python3 -m src.cli desde-cuando       # parámetros para el scraper
python3 -m src.cli ingerir --fichero crudos.json
python3 -m src.cli pendientes         # qué necesita juicio del agente
python3 -m src.cli resolver --fichero resol.json
python3 -m src.cli precios  --fichero precios.json
python3 -m src.cli puntuar
python3 -m src.cli informe --dossiers dossiers.json --limitaciones lim.json
python3 -m src.cli estado
```

```bash
python3 -m unittest discover -s tests
```

## Configuración

- `config/config.yaml` — URL de la lista, destinatario, umbrales, ventanas.
- `config/taxonomy.yaml` — 15 situaciones especiales con 126 patrones (ES/EN),
  cada una mapeada a la skill que la analiza. Aquí se ajusta la cobertura.
- `config/aliases.yaml` — nombre de empresa → ticker. Crece con el uso: cada
  vez que el agente resuelve un nombre en prosa, lo añade y el regex lo pilla
  solo al día siguiente.

## Lo que este sistema no hace

- No ajusta el rendimiento por mercado ni por sector. Una mediana positiva en
  un mercado alcista no es alfa. Pendiente: benchmark por mención.
- No reconstruye hilos por `conversation_id` (el scraper de listas no lo
  devuelve): los agrupa por autor y ventana de 20 minutos. Un hilo publicado a
  trompicones se parte.
- No lee los enlaces de los tuits. Un tuit que solo dice "mirad esto" + enlace
  se descarta por falta de situación detectable.
- No mide el precio de entrada real ni el deslizamiento. El precio de la
  mención es el cierre del día, no el del instante del tuit.
