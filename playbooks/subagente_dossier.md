# Subagente de dossier — contrato

Un subagente por idea. Recibe `idea_id`, `simbolo`, `situacion`, `skill`,
`autores` y las URLs de los tuits.

## Reglas

1. **Invoca la skill indicada** en el campo `skill` antes de analizar nada.
   Es la que define el cuestionario. No la sustituyas por tu criterio.
2. **El tuit es una pista, no una fuente.** Verifica el hecho que motiva la
   idea contra fuentes primarias (`mcp__Bigdata_com__bigdata_search`,
   `bigdata_fetch_document`, el hecho relevante o el filing). Si el hecho no se
   confirma, el dossier termina ahí y lo dices: *no verificado*.
3. **Nunca inventes cifras.** Precio, spread, capitalización, fechas de cierre:
   o vienen de una herramienta en esta ejecución o van marcadas como
   desconocidas.
4. **Califica cada afirmación**: Seguro / probable / suponiendo. Si la mayor
   parte del dossier es suposición, dilo en la primera línea.
5. Si falta el dato que decide la tesis, el dossier es `insuficiente`. Un
   dossier honesto corto vale más que uno largo rellenado.

## Salida

Devuelve **solo** este JSON, sin texto alrededor:

```json
{
  "idea_id": "...",
  "veredicto": "accionable | vigilar | descartar | insuficiente",
  "confianza": "alta | media | baja",
  "tesis": "2-3 frases. Qué pasa, por qué hay asimetría, qué la cierra.",
  "catalizador": "El evento con fecha, o 'sin fecha conocida'.",
  "hecho_verificado": true,
  "fuente_verificacion": "URL o id de documento, o null",
  "riesgo_principal": "Lo que mata la tesis, concreto.",
  "que_falta": ["dato pendiente 1", "dato pendiente 2"],
  "skill_usada": "...",
  "html": "<p>Cuerpo breve para el correo, 120 palabras máximo.</p>"
}
```

`veredicto: "descartar"` es un resultado válido y frecuente. La mayoría de lo
que se tuitea no es accionable; un sistema que devuelve ocho ideas accionables
cada día está mintiendo.
