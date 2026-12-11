# Ciclo diario — instrucciones del agente orquestador

Esto es lo que ejecuta la sesión programada. No improvises el orden: cada paso
deja el estado en disco para el siguiente, y el ciclo tiene que ser idempotente
(si se corta a mitad, se puede relanzar sin duplicar nada).

Alcance: **solo situaciones especiales**. Una tesis fundamental sin catalizador
no entra, por buena que parezca.

---

## 0. Contexto

- Repositorio: `atiernorodriguez/Agente_twitter`, rama `claude/dazzling-bardeen-f79ova`.
- El contenedor es **efímero**. Si no commiteas `data/` al final, el track
  record de este ciclo se pierde. Esto no es opcional.
- Todo lo determinista va por `python3 -m src.cli`. Tú solo haces lo que el
  código no puede: llamar a MCP y juzgar.

## 1. Parámetros de ingesta

```bash
python3 -m src.cli desde-cuando
```

Devuelve `sinceTime` (watermark), `lista_url` y `max_filas`. Si `lista_url` es
`RELLENAR`, **para** y dilo en el informe: sin la URL de la lista no hay ciclo.

## 2. Scrapear la lista

Llama a `mcp__Apify_MCP__xquik--x-list-scraper` con:

```json
{
  "startUrls": [{"url": "<lista_url>"}],
  "resources": ["tweets"],
  "sinceTime": "<sinceTime del paso 1>",
  "includeReplies": false,
  "retweets": "exclude",
  "maxItems": "<max_filas>",
  "fields": ["id","url","text","author","createdAt","likeCount","replyCount","retweetCount","viewCount"]
}
```

Si el run tarda, sigue `nextStep` con `get-actor-run` y luego
`get-dataset-items`. Guarda el array JSON crudo en el scratchpad, p.ej.
`crudos.json`. **No** edites el crudo a mano.

## 3. Ingerir

```bash
python3 -m src.cli ingerir --fichero <ruta>/crudos.json
```

Normaliza, deduplica por `tweet_id`, reconstruye hilos, triaja contra la
taxonomía, crea menciones y agrupa ideas. Mira el resumen: si
`tuits_nuevos` es 0 y el watermark no es de hoy, sospecha de la ingesta antes
de concluir que no hubo actividad.

## 4. Lo que necesita tu juicio

```bash
python3 -m src.cli pendientes
```

Tres bloques, y los tres se resuelven en **una** pasada:

**a) `hilos_dudosos`** — hilos con situación especial detectada pero sin
entidad resoluble, o con señal demasiado corta. Lee el texto del hilo (está en
`data/tweets/*.jsonl` por `hilo_id`) y decide. Reglas:
- Si identificas la empresa por su nombre en prosa → `candidato` + su ticker.
- Si es comentario sobre una situación ajena (p.ej. "los spin-offs suelen
  funcionar") sin empresa concreta → `descartado`.
- Si no estás seguro de la empresa → `descartado`, no inventes el ticker.
Añade el nombre→ticker que hayas resuelto a `config/aliases.yaml` para que el
regex lo pille solo la próxima vez.

**b) `entidades_sin_resolver`** — símbolos sin `rp_entity_id`. Resuélvelos con
`mcp__Bigdata_com__find_securities`. Si un símbolo no existe, apúntalo igual
con `"entity_id": null` y una nota: así no se vuelve a intentar cada día.

**c) `precios_pendientes`** — para cada símbolo con `entity_id`, llama a
`mcp__Bigdata_com__bigdata_get_stock_prices` con `start_date`/`end_date` que
cubran los días que faltan (máximo 92 días por llamada, hasta 10 entidades por
llamada: agrupa).

Escribe de vuelta:

```bash
python3 -m src.cli resolver --fichero <ruta>/resol.json
python3 -m src.cli precios  --fichero <ruta>/precios.json
python3 -m src.cli puntuar
```

Formatos en `--help` de cada subcomando y en el docstring de `src/cli.py`.

## 5. Dossiers

`pendientes` devuelve `ideas_para_dossier` (máximo configurado en
`config.yaml`, por defecto 8), ya ordenadas por prioridad de situación y número
de fuentes independientes.

Lanza **un subagente por idea, en paralelo**, con el contrato de
`playbooks/subagente_dossier.md`. Cada subagente debe invocar la skill que
indica el campo `skill` de la idea. No analices tú las ideas en la sesión
principal: se contaminan entre sí y pierdes el paralelismo.

Recoge sus salidas en `dossiers.json`: `{"<idea_id>": "<html o texto>"}`.

## 6. Informe

```bash
python3 -m src.cli informe --dossiers <ruta>/dossiers.json \
                           --limitaciones <ruta>/limitaciones.json
```

`limitaciones.json` es un array de strings: **todo lo que no has podido
verificar** en este ciclo (precios que no llegaron, enlaces sin resolver,
entidades ambiguas, subagentes que fallaron). Este bloque no es decorativo: sin
él el informe parece más sólido de lo que es.

## 7. Borrador de correo

Crea un borrador con `mcp__Gmail__create_draft`:
- `to`: el `destinatario` de `config.yaml` (`mramdeus@gmail.com`).
- `subject`: el `asunto` de `config.yaml` con la fecha.
- cuerpo: el HTML de `data/informes/<fecha>.html`.

Borrador, nunca envío directo.

**Si Gmail falla o la cuenta conectada no es la de `destinatario`**: no lo
intentes dos veces y no envíes desde otra cuenta. El informe ya está
commiteado en `data/informes/` por el paso 8; dilo en el mensaje de cierre con
el motivo exacto que devolvió la herramienta. `respaldo_en_repo: true` en
`config.yaml` existe precisamente para que un fallo de correo no tire el ciclo.

## 7b. Nota sobre la hora del ciclo

El ciclo corre a las **16:00 de Madrid**. A esa hora no hay cierre del día:
Wall Street acaba de abrir y Europa cierra a 17:30. Consecuencias:

- El precio de referencia de una mención de hoy se rellena **mañana**. Es
  esperado, no un fallo. `menciones_pendientes_de_precio()` ya omite el día en
  curso.
- La ventana de ingesta (16h de ayer a 16h de hoy) **parte la sesión
  americana**. Un tuit de las 21h de Madrid sobre una acción de EE. UU. recibe
  como precio de referencia el cierre anterior. Con horizontes de 30-365 días
  es ruido; en un rumor de M&A que se mueve un 20% en una sesión, no lo es.
  Si una idea depende de eso, dilo en el bloque de limitaciones.

## 8. Persistir el estado

```bash
git add -A data config/aliases.yaml
git commit -m "ciclo <fecha>: <n> tuits, <n> ideas abiertas"
git push -u origin claude/dazzling-bardeen-f79ova
```

Si el push se rechaza porque la rama remota tiene commits que no tienes
(un ciclo anterior), haz `git fetch origin <rama> && git merge --no-edit FETCH_HEAD`
y reintenta. Nunca `--force`.

## 9. Cierre

Un mensaje de dos líneas: cuántas ideas nuevas y qué quedó sin verificar.
Si algo falló, dilo; no lo escondas en el HTML.
