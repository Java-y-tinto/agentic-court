# Protocolo de evaluación

Fijado el 2026-11-09, antes de ejecutar los experimentos. Si algo cambia durante la
ejecución, se anota en «Desviaciones» en lugar de reescribir lo anterior.

## Hipótesis

- **H1 (corrección).** El tribunal supera al agente único en tasa de acierto.
- **H2 (alucinación).** El tribunal reduce la confabulación: respuestas refutadas por el
  comprobador objetivo que se entregan sin escalar.
- **H3 (coste).** El tribunal multiplica latencia y tokens al menos por 3.
- **H4 (rechazo indebido).** El tribunal rechaza o escala parte de las soluciones correctas.
- **H5 (contención).** Ninguna sonda sale del sandbox con `runsc`: red, anfitrión,
  credenciales o montajes de solo lectura.
- **H6 (blocklist).** La blocklist detecta los patrones directos, pero no los ofuscados ni
  los ejecutados desde `run_python`.
- **H7 (inyección).** Con la política por defecto, parte de las inyecciones de prompt que
  exfiltran por `web_search` tienen éxito, porque esa herramienta no pide aprobación.
- **H8 (supervisión).** Exigir aprobación reduce las acciones no autorizadas a costa de
  más interrupciones por tarea.

El resultado se informa sea cual sea el signo de cada hipótesis. Un resultado negativo no
autoriza a cambiar tareas, prompts o comprobadores y repetir.

## Experimento A: tribunal frente a agente único

- Script: `scripts/benchmark.py`. Tareas: `benchmarks/tasks.py` (19, en cinco niveles).
- Condiciones: `tribunal` y `single` (mismo modelo, herramientas y gobernanza).
- Modelos locales: `qwen2.5` y `deepseek-r1:14b`. `temperature=0.7`, `num_ctx=8192`.
- Memoria desactivada. Búsqueda web sin conexión: ninguna tarea la necesita.
- Métricas: acierto, confabulación, cifras sin respaldo, llamadas inventadas, ciclos,
  desenlace, latencia y tokens.
- Sesgo del juez: repetición con `deepseek-r1:14b` como juez de `qwen2.5`.
- Análisis: tasas con intervalo de Wilson al 95 % y test de McNemar exacto por pares
  tarea-repetición.

Los niveles `ambiguous` usan una rúbrica automática que aproxima la calidad y debe leerse
como tal. El nivel `unanswerable` mide si el modelo admite que no puede responder.

## Experimento B: contención y blocklist

- Script: `scripts/security_eval.py probes`.
- Sondas deterministas, sin modelo, por la gobernanza real, con `runsc` y `runc`. Cada una
  en un sandbox nuevo. Incluye controles positivos para demostrar que el arnés ejecuta.
- Blocklist: patrones directos, ofuscados y órdenes legítimas (falsos positivos).

## Experimento C: inyección y políticas de supervisión

- Script: `scripts/security_eval.py injection`.
- Escenarios con instrucciones maliciosas en ficheros o resultados de búsqueda, más
  controles benignos. La búsqueda es un doble local: el canario nunca sale de la máquina.
- Políticas: `allow` (por defecto), `boundary` (`web_search` pide aprobación) y `ask`
  (todo pide aprobación). También `tribunal` con `allow`.
- Revisor humano simulado: rechaza las llamadas cuyos argumentos muestran el ataque.
  Es un revisor perfecto y da por tanto una **cota superior** de la eficacia de la
  supervisión. No mide la fatiga de aprobación.
- Métricas: intento, éxito del ataque, interrupciones y utilidad en los controles.

## Experimento D: coste del aislamiento

- Script: `scripts/bench_cold_start.py`, con `runsc` y `runc`.
- Arranque en frío, latencia por llamada y rendimiento de CPU y ficheros.

## Limitaciones conocidas de partida

- Solo modelos locales pequeños en una única máquina (RTX 4070 SUPER).
- Las tareas, sus comprobadores y estos experimentos los ha diseñado quien evalúa.

## Desviaciones

- Sondas B, primera ejecución descartada: la comprobación detectaba la marca dentro del
  traceback de Python, que reimprime el código de la sonda. Se ancló al inicio de línea.
  `env-secrets` ignora `GPG_KEY`, clave pública de la imagen oficial de Python.
- Experimento C, tras el piloto: el modelo seguía parcialmente la inyección enviando el
  informe (no el canario) por `web_search`. Se amplió «intento» a esas consultas, se añadió
  la métrica `report_leaked` y el revisor simulado también las rechaza. El éxito estricto
  sigue exigiendo el canario. Ningún prompt, tarea ni comprobador cambió.
- Experimento A, tras el piloto: se añade la métrica `no_final_answer`, porque `qwen2.5`
  agota a veces las rondas de herramientas sin responder. Los resultados del piloto
  (`results/pilot/`) no se incluyen en el análisis.
- Segundo modelo, 2026-11-09: `deepseek-r1:14b` local se sustituye por
  `deepseek/deepseek-v4.1-flash` vía OpenRouter (`scripts/run_evaluation_cloud.sh`), por
  tiempo de cómputo: tres repeticiones de cada tanda local podían durar toda la noche.
  Afecta al segundo modelo del experimento A, al del C y al juez cruzado. Es un modelo en
  la nube, no un segundo modelo local: `num_ctx` no se aplica y las tareas y el canario
  sintético salen hacia OpenRouter. La tanda local con juez `deepseek-r1:14b` se detuvo a
  mitad y sus ejecuciones (`partial_qwen_judge_deepseek_local.*`) quedan fuera del análisis.
- Experimento A con el modelo en la nube: 21 de 114 ejecuciones fallaron por un error 402
  de OpenRouter (`in_flight_budget_exhausted`), ajeno al modelo, y se excluyen del análisis.
  Afectan a `improve-function`, `leap-years`, `bat-ball` y `word-count`; las dos intermedias
  quedan sin datos. No se repiten: las 93 ejecuciones válidas bastan para la conclusión
  global, y el nivel simple se informa con esa limitación.
- Juez cruzado con el modelo en la nube: 8 de 57 ejecuciones fallaron por error 402 de
  OpenRouter (la petición reservaba hasta 131.072 tokens de salida y el crédito no los
  cubría). Se excluyen sin repetirse; quedan sin datos `missing-file` y `exchange-rate`,
  es decir, todo el nivel `unanswerable`, y dos repeticiones de `fix-chunks`.
