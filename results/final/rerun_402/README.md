# Repetición de las ejecuciones fallidas por error 402

Las 29 ejecuciones que fallaron el 2026-11-09/10 por errores 402 de OpenRouter (crédito),
repetidas el 2026-12-07. Las 29 terminaron sin error. Los ficheros originales de
`results/final/` no se han modificado.

## Ficheros

- `benchmark_cloud_rerun.*`: 21 ejecuciones del experimento A con `deepseek-v4.1-flash`.
- `benchmark_qwen_judge_cloud_rerun.*`: 8 ejecuciones de `qwen2.5` con juez en la nube.
- `*_combined.*`: cada tanda original completa (114 y 57), con las fallidas sustituidas.
- `summary.json`: estadísticas de los cuatro CSV, con las funciones de `scripts/analyze_results.py`.
- `raw/`: salida original de cada invocación y registros. El índice `rep` empieza ahí en 0;
  en los demás ficheros es el de la ejecución sustituida.

## Diferencias con las tandas originales

- `max_tokens=16384` por llamada al modelo en la nube (antes se reservaban hasta 131.072).
  En la tanda de juez cruzado solo afecta al juez.
- En 27 de las 29 ejecuciones ningún rol llegó a 16.384 tokens de salida en total, así que el
  límite no pudo actuar. En las dos de `improve-function` con tribunal (rep 1 y 2) pudo truncar
  alguna llamada; no se registró el motivo de parada. Ambas pasaron el comprobador.
- Ejecutadas cuatro semanas después: el proveedor pudo cambiar el modelo servido.
- Modelos, temperatura, tareas, comprobadores y código del sistema, sin cambios.
