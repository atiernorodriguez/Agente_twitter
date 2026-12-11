# Reglas del proyecto

Pipeline de ideas de inversión a partir de una lista de X. Lee `README.md` para
la arquitectura y `playbooks/ciclo_diario.md` para el ciclo diario.

## Alcance

**Solo situaciones especiales** (`config/taxonomy.yaml`). Una tesis
fundamental sin catalizador no entra en el informe, por buena que parezca.

## Reglas duras

1. **Nunca inventes una cifra de mercado.** Precio, spread, capitalización,
   fecha de cierre, interés corto: o vienen de una herramienta en esta
   ejecución, o van marcadas como desconocidas. Un hueco declarado es
   aceptable; un número plausible inventado inutiliza el sistema entero.
2. **El tuit es una pista, no una fuente.** Todo hecho que motive una idea se
   verifica contra una fuente primaria antes de llamarlo hecho.
3. **No toques los ficheros crudos a mano.** `data/tweets/*.jsonl`,
   `data/mentions.jsonl` y `data/prices.jsonl` son append-only y se escriben
   solo por `src/cli.py`. Los derivados (`returns`, `author_scores`, `ideas`,
   `triage`) se reescriben enteros, nunca se editan a mano.
4. **Commitea `data/` al final de cada ciclo.** El contenedor es efímero: sin
   commit, el track record de ese día no existe.
5. **El informe lleva siempre un bloque de limitaciones.** Lo que no se pudo
   verificar se escribe. Si está vacío, probablemente no has mirado.
6. **Lógica determinista en Python, no en el prompt.** Si una regla se puede
   expresar como regex o como función, va a `src/` con un test. El agente se
   reserva para el juicio.
7. **Correo: borrador, nunca envío.**

## Calificación de confianza

En cualquier análisis, etiqueta cada afirmación: **Seguro** (prueba en mano),
**probable** (inferencia sólida), **suponiendo** (relleno de huecos). Si la
mayor parte es suposición, dilo en la primera línea.

## Pruebas

`python3 -m unittest discover -s tests` antes de cualquier commit que toque
`src/`. Un cambio en la taxonomía necesita un test que lo cubra.
