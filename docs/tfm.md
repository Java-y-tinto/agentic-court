---
title: "SentinelAI"
subtitle: "Diseño e implementación de una plataforma multiagente segura, aislada, con supervisión humana granular y verificación adversarial"
author: "Autor: Jaime Román Rueda"
date: "Tutor: [pendiente]"
lang: es-ES
toc-title: "Índice"
---

# Resumen

Los agentes basados en modelos de lenguaje ejecutan código, usan herramientas y consumen contenido externo que puede contener instrucciones maliciosas, por lo que un error o una manipulación del modelo se convierte en una acción sobre el sistema del usuario. Este trabajo presenta SentinelAI, una plataforma multiagente local que trata la salida del modelo como no confiable por diseño. Un agente conversacional atiende el trabajo cotidiano y delega las tareas complejas en un tribunal adversarial (trabajador, inspector y juez) modelado como máquina de estados en LangGraph. Las acciones se ejecutan en contenedores gVisor sin red ni credenciales, las herramientas se sirven mediante MCP dentro del contenedor y una capa de gobernanza permite, bloquea o somete a aprobación humana cada llamada.

La plataforma se evaluó con un protocolo fijado de antemano, con dos modelos. Con el modelo local qwen2.5, en 19 tareas y 190 ejecuciones, el tribunal alcanzó un estado final correcto en el 78,9 % de los casos frente al 62,1 % del agente único (McNemar exacto, p = 0,011) y redujo la confabulación del 8,4 % al 1,1 %, a cambio de multiplicar por 3,5 la latencia y por 3 los tokens, y de escalar al usuario el 36 % de las soluciones correctas. Con un modelo más capaz en la nube, DeepSeek Flash, esa ventaja desaparece: 84,8 % frente a 91,5 % (p = 0,25). Sustituir el juez local por este modelo eliminó las escaladas indebidas (de 12 de 41 a 0 de 43). El sandbox contuvo 23 de 24 sondas de escape; la excepción es una divulgación de rutas del anfitrión. Ninguna inyección de prompts logró exfiltrar el secreto de prueba, aunque con qwen2.5 el agente envió contenido del documento por el canal de búsqueda en el 20 % de los ataques; exigir aprobación en esa frontera lo evitó con 0,5 interrupciones por tarea. El aislamiento añade unos 0,6 s al arranque de la sesión.


# Palabras clave

Agentes de IA, seguridad, sandboxing, human-in-the-loop, verificación
adversarial, modelos de lenguaje locales.

# Introducción

Los modelos de lenguaje han pasado de generar texto a actuar:
planifican, llaman a herramientas, ejecutan código y encadenan pasos con
una supervisión cada vez menor. El interés por este tipo de sistemas
crece con rapidez. El 2025 AI Agent Index recoge que los artículos de
Google Scholar que mencionan «AI agent» o «agentic AI» en 2025 superaron
en más del doble el total de los cinco años anteriores (Staufer et al.,
2026), y una encuesta de McKinsey sitúa en el 62 % la proporción de
organizaciones que al menos experimentan con agentes (McKinsey &
Company, 2025).

[\[Pendiente\] Comprobar la cifra del 62 % en el informe original de
McKinsey: se ha confirmado solo a través de resúmenes, porque la página
no respondió.]{.mark}

Este cambio altera la naturaleza del riesgo. Una respuesta incorrecta de
un chatbot es un error de contenido que una persona puede descartar; una
decisión incorrecta de un agente con acceso al sistema puede borrar
datos, ejecutar código o enviar información al exterior. El problema se
agrava porque el agente consume contenido externo que no controla, y ese
contenido puede contener instrucciones (Greshake et al., 2023). OWASP
recoge ambas caras del problema en su clasificación de riesgos para
aplicaciones con modelos de lenguaje: la inyección de prompts y la
agencia excesiva (OWASP, 2024).

SentinelAI es la respuesta que propone este trabajo: una plataforma
multiagente local en la que el modelo se considera no confiable por
diseño. Un agente conversacional resuelve el trabajo cotidiano y delega
las tareas complejas en un tribunal adversarial formado por un
trabajador, un inspector y un juez. Ambos actúan dentro de contenedores
gVisor sin red, sin acceso a credenciales ni al anfitrión, y sus
llamadas a herramientas pasan por una capa de gobernanza que puede
permitirlas, bloquearlas o pedir aprobación a una persona.

La memoria se organiza siguiendo el recorrido de un proyecto de
innovación. El capítulo 1 identifica las necesidades y el estado del
arte; el capítulo 2 presenta la solución y sus decisiones de diseño; el
capítulo 3 describe la implementación; el capítulo 4 evalúa la
plataforma de forma empírica, y el capítulo 5 analiza el valor generado
y sus límites.

# Objetivos del proyecto

## Objetivo general

Diseñar, implementar y evaluar una plataforma multiagente local que
permita la realización de tareas aisladas mediante una arquitectura de
verificación adversarial, garantizando la supervisión y el control
humano sobre las acciones, los permisos y los recursos consumidos por
los agentes.

## Objetivos específicos

OE1. Diseñar una arquitectura multiagente de confianza cero, en la que
ningún agente acceda directamente al anfitrión ni a la red desde su
entorno de ejecución, todo uso de herramientas pase por una capa de
gobernanza y las credenciales queden fuera del alcance de los agentes.

OE2. Diseñar e implementar el patrón de verificación del tribunal: un
bucle adversarial de trabajador, inspector y juez modelado como máquina
de estados, con un límite de iteraciones y escalada estructurada hacia
el usuario.

OE3. Integrar el aislamiento en contenedores gVisor con el acceso a
herramientas, sirviendo estas mediante el protocolo MCP dentro del
propio contenedor, sin exponer credenciales ni otorgar acceso de
escritura fuera del espacio de trabajo.

OE4. Evaluar el patrón del tribunal frente a un agente único en tareas
de código, razonamiento y ambigüedad, midiendo corrección, alucinación,
completitud, iteraciones, latencia y coste.

OE5. Diseñar y evaluar el modelo de permisos human-in-the-loop,
cuantificando su efecto sobre las acciones no autorizadas y sobre la
frecuencia de intervención humana bajo distintas políticas.

# 1. Identificación de necesidades y oportunidades

## 1.1. Riesgos de los agentes autónomos

Un agente combina tres elementos: un modelo cuya salida no es
determinista, unas herramientas con efectos reales y un flujo de datos
externos que llega al mismo contexto que las instrucciones. La
combinación convierte los errores del modelo en acciones. OWASP describe
esta situación como agencia excesiva y la atribuye a tres causas:
funcionalidad, permisos y autonomía excesivos, de modo que el daño
depende de qué sistemas pueda alcanzar la aplicación (OWASP, 2024).

### 1.1.1. Inyección de prompts y exfiltración

Un modelo de lenguaje no separa de forma fiable los datos de las
instrucciones. Greshake et al. (2023) demostraron que un atacante puede
comprometer aplicaciones reales sin interactuar con ellas, situando las
instrucciones en contenido que el sistema recuperará después, como una
página web o un documento. Para un agente con herramientas, el resultado
puede ir más allá de una respuesta manipulada: leer un secreto y
enviarlo por cualquier canal de salida disponible. Una instrucción en el
prompt de sistema ayuda, pero no constituye un control suficiente porque
se apoya en el mismo mecanismo que el ataque pretende manipular.

### 1.1.2. Ejecución de código y escalada de privilegios

Muchos asistentes personales ejecutan sus herramientas en la propia
máquina del usuario. El proyecto de código abierto OpenClaw lo indica en
su documentación: \"Tools run on the host for the main session unless
you configure sandboxing\" (OpenClaw, s. f.). En ese modelo, un agente
comprometido hereda los permisos del usuario. El principio de mínimo
privilegio, formulado hace décadas (Saltzer y Schroeder, 1975), sugiere
invertir la situación: el aislamiento debe ser el estado por defecto y
el acceso, la excepción.

## 1.2. Estado del arte

### 1.2.1. Frameworks multiagente

El patrón ReAct estableció la alternancia entre razonamiento y acción
sobre la que se apoya buena parte de los agentes actuales (Yao et al.,
2022). Sobre esa base han surgido marcos como AutoGen, que modela las
aplicaciones como conversaciones entre agentes (Wu et al., 2023),
CrewAI, organizado en torno a equipos de roles, y LangGraph, que
representa el flujo como un grafo de estados explícito. Para este
trabajo la diferencia es decisiva: la lógica de reintento y escalada, y
sobre todo los puntos de interrupción, deben poder inspeccionarse y
razonarse. Por eso se eligió LangGraph.

### 1.2.2. Aislamiento de agentes

Los contenedores convencionales comparten el núcleo del anfitrión, por
lo que una vulnerabilidad en él puede romper el aislamiento. Las
máquinas virtuales ofrecen una frontera más sólida a cambio de más
recursos. gVisor propone una tercera vía: un núcleo de aplicación en
espacio de usuario que intercepta las llamadas al sistema y actúa como
núcleo invitado, a cambio de \"higher per-system call overhead\"
(gVisor, s. f.). Young et al. (2019) analizaron ese coste y lo
localizaron especialmente en la red y en la apertura de ficheros. El
apartado 4.4 mide el impacto real en esta plataforma.

### 1.2.3. Supervisión humana

La especificación de MCP exige que los anfitriones obtengan \"explicit
user consent before invoking any tool\" (Model Context Protocol, 2025).
Sin embargo, pedir aprobación constantemente tiene un coste conocido en
la literatura sobre automatización. Bainbridge (1983) describió la
ironía de relegar a las personas a la supervisión de sistemas
automáticos, una tarea para la que están mal dotadas, y Parasuraman y
Riley (1997) distinguieron el uso indebido por exceso de confianza del
abandono de la automatización. Una aprobación repetida sin información
útil corre el riesgo de convertirse en un gesto automático, de ahí que
este trabajo trate de ubicar la intervención humana donde aporta
seguridad.

### 1.2.4. Verificación adversarial y debate

La idea de oponer dos modelos para mejorar el resultado tiene un
antecedente claro en las redes generativas adversariales (Goodfellow et
al., 2020). En los modelos de lenguaje, Irving et al. (2018) propusieron
el debate como mecanismo de seguridad, Du et al. (2023) observaron
mejoras de factualidad y razonamiento al hacer debatir a varias
instancias, y Shinn et al. (2023) aplicaron la autorreflexión verbal a
agentes. Esta línea no está exenta de problemas: Cemri et al. (2025)
analizaron por qué fallan los sistemas multiagente y documentaron, entre
otros, fallos de especificación, de coordinación entre agentes y de
verificación. Añadir agentes no garantiza por sí mismo mejores
resultados, lo que justifica medirlo.

## 1.3. Carencias y oportunidad

El análisis deja una carencia concreta. Los marcos de orquestación
resuelven la coordinación, pero dejan la seguridad de la ejecución al
integrador; los asistentes personales priorizan la capacidad, y la
literatura sobre debate estudia la calidad de las respuestas en un
entorno en el que el modelo no actúa. Falta una plataforma local y
reproducible que reúna aislamiento a nivel de sistema, gobernanza de
herramientas, supervisión humana y verificación adversarial, y que
evalúe empíricamente cuánto aporta cada capa y cuánto cuesta.

# 2. Desarrollo de soluciones creativas

## 2.1. El patrón tribunal

El tribunal traslada la intuición adversarial al nivel del sistema
mediante tres roles. El trabajador realiza la tarea con herramientas. El
inspector critica el resultado, buscando errores lógicos, casos límite,
problemas de seguridad y desajustes con lo pedido, y tiene prohibido
escribir código. El juez lee la tarea, la solución y la crítica, y emite
una sola palabra: accept, retry o escalate.

El bucle tiene un límite de tres iteraciones por defecto. Si se agotan,
los reintentos se convierten en escalada al usuario. Una respuesta del
juez que no se pueda interpretar también escala, y queda registrada,
para que un error de formato no parezca una aceptación. A diferencia de
la autorrevisión de un único agente, el inspector y el juez reciben el
trabajo sin la conversación que lo produjo, junto con la traza de lo que
se ejecutó realmente en el sandbox.

## 2.2. Modelo de amenazas y orquestación confiable

El sistema parte de una premisa: lo no confiable es la salida del
modelo. Esta puede estar equivocada o manipulada por contenido externo,
de manera que cualquier acción que proponga debe considerarse
potencialmente hostil. Se aplica el principio de que ningún elemento
obtiene confianza implícita por su posición (Rose et al., 2020).

La frontera se sitúa entre la orquestación y la ejecución. El bucle de
LangGraph y las llamadas a los modelos se ejecutan en el anfitrión como
proceso confiable; solo las acciones generadas por el modelo se ejecutan
dentro de un contenedor gVisor por sesión. Las credenciales residen en
la capa de gobernanza, que ejecuta en nombre del agente las herramientas
que cruzan la frontera, de modo que el agente nunca ve una clave. El
espacio de trabajo es la única superficie escribible compartida con el
anfitrión.

Quedan fuera del modelo de amenazas la vulneración del propio gVisor y
un anfitrión ya comprometido. También se asume que el proveedor del
modelo es de confianza, requisito que se cumple con la inferencia local
por defecto.

## 2.3. Aprobación en la frontera y controles duros

La propuesta inicial preveía que el usuario aprobase cada plan de
acción. Durante el desarrollo se comprobó que aprobar órdenes contenidas
en un sandbox añade fricción sin añadir seguridad: si el contenedor no
tiene red, ni credenciales, ni acceso de escritura fuera del espacio de
trabajo, su contenido no puede dañar al anfitrión. Esta decisión se
aparta conscientemente de la recomendación general de MCP, y se
justifica porque aquí el aislamiento sustituye al consentimiento para
las acciones contenidas.

La política se compone de tres veredictos: permitir, bloquear o exigir
aprobación. Las herramientas del sandbox se permiten por defecto, con
una lista de bloqueo de órdenes de shell como defensa en profundidad, y
el usuario puede cambiar el nivel de cualquier herramienta. La búsqueda
web es la excepción relevante: se ejecuta en el anfitrión sin aprobación
por llamada, porque esa fricción es impracticable en un uso cotidiano, y
queda sujeta a controles duros: sin credenciales visibles, solo búsqueda
y con registro de cada consulta.

Esta decisión tiene un coste que debe reconocerse. La consulta de
búsqueda es un canal de salida, y durante el desarrollo se eliminó el
límite por sesión por razones de usabilidad, sustituyéndolo por un aviso
a partir de 20 búsquedas. El límite era lo que acotaba la exfiltración
mediante consultas repetidas. El apartado 4.3 cuantifica este riesgo.

## 2.4. Agente con delegación

Una aportación no prevista en la propuesta es la separación en dos
niveles. El tribunal es costoso y resulta desproporcionado para una
petición sencilla, así que un agente conversacional atiende el trabajo
cotidiano y delega las tareas complejas o críticas mediante una
herramienta. Este agente no es un supervisor de confianza: usa el mismo
sandbox y la misma gobernanza que el tribunal. La seguridad nunca
depende de qué nivel haya gestionado la tarea.

## 2.5. Alternativas descartadas y cambios de diseño

El desarrollo llevó a revisar varias decisiones de la propuesta. El
puente ZeroMQ se eliminó porque, con la orquestación en el anfitrión,
dentro del contenedor no hay nada que necesite comunicarse con él salvo
los servidores de herramientas, que hablan por stdio. Redis se descartó
porque los agentes permanecen en un único proceso: el checkpointer en
memoria es suficiente para las interrupciones, y los chats se restauran
desde SQLite.

Tauri se sustituyó por PySide6: la interfaz se ejecuta en el mismo
proceso que el backend en Python, lo que evita una capa Rust y
JavaScript y el canal de comunicación entre ambas. La reserva de
contenedores precreados se descartó porque los montajes se fijan al
crear el contenedor, lo que impide asignar después el espacio de trabajo
de cada sesión, y porque el coste de arranque medido no la justifica.
Por último, se incorporaron elementos no previstos: el agente con
delegación, las herramientas dinámicas mediante MCP y la memoria a largo
plazo.

# 3. Implementación de soluciones

## 3.1. Metodología y fases

El proyecto siguió un desarrollo iterativo entre marzo y julio de 2026,
con ampliaciones posteriores. Una serie de ocho experimentos de
aprendizaje en LangGraph (estado, aristas condicionales, integración de
modelos, herramientas e interrupciones) condujo al primer tribunal
completo. A partir de ahí se incorporaron, por este orden, la
gobernanza, el sandbox gVisor, el agente con delegación y la búsqueda
web, las herramientas MCP, la memoria, la telemetría y la interfaz de
escritorio. Las decisiones de diseño y su motivo se documentaron de
forma continua en el repositorio.

## 3.2. Grafos LangGraph

### 3.2.1. Grafo del agente

El grafo principal tiene tres caminos desde el nodo del agente: la
respuesta final, la gobernanza para las herramientas normales y la
delegación en el tribunal. Se admite una delegación por turno. El
tribunal se integra como subgrafo compilado sin checkpointer propio: de
este modo, una interrupción de la gobernanza dentro de una tarea
delegada llega al nivel superior y se reanuda desde ahí, y ambos niveles
comparten el mismo sandbox.

### 3.2.2. Grafo del tribunal

El estado del tribunal contiene la tarea, la salida del trabajador, la
crítica, el veredicto y el contador de iteraciones. Tras cada turno del
trabajador, una función decide si continuar por la gobernanza o pasar al
inspector, con un máximo de ocho rondas de herramientas por ciclo: sin
este límite, un modelo que repite la misma llamada podría no terminar
nunca, comportamiento observado en la práctica con qwen2.5.

## 3.3. Sandbox gVisor y endurecimiento

Cada sesión crea un contenedor con el runtime runsc y el siguiente
endurecimiento: sin red, usuario no root, todas las capacidades
eliminadas, sin posibilidad de ganar privilegios, sistema de ficheros
raíz de solo lectura, /tmp en memoria limitado a 64 MB, 512 MB de
memoria, 128 procesos y una CPU. El directorio de trabajo de la sesión
se monta como /workspace y es el único montaje escribible.

El espacio de trabajo sobrevive a la sesión para no destruir archivos
del usuario, y un barrido al arrancar elimina los contenedores que un
cierre abrupto haya dejado atrás.

## 3.4. Gobernanza y políticas

La capa de gobernanza es un nodo del grafo que evalúa cada llamada
contra un motor de políticas, primero con las reglas específicas de la
herramienta y después con su veredicto por defecto. Una herramienta
desconocida se bloquea y se contabiliza aparte, como capacidad inventada
por el modelo.

El nodo funciona en dos fases porque LangGraph repite el nodo completo
en cada reanudación. Primero se recogen todas las decisiones humanas y
solo después se ejecuta alguna herramienta; así, ninguna acción aprobada
se ejecuta dos veces. El diálogo de aprobación permite conceder permiso
una vez o para la sesión, e indica si ya ha entrado en la sesión
contenido externo no confiable.

## 3.5. Skills MCP con entornos aislados

Las herramientas no están fijadas en el código. Cada skill es un fichero
Python que declara sus dependencias en una cabecera PEP 723 y registra
sus funciones. Los skills con idénticas dependencias comparten un
entorno construido con uv y un proceso servidor, y los que difieren se
aíslan automáticamente. El sistema incluye ejecución de Python y shell,
ficheros y lectura de PDF. Los entornos se construyen en el anfitrión,
que es el único lugar con red, y se montan en solo lectura, porque un
montaje escribible permitiría al agente concederse herramientas a sí
mismo o envenenar una sesión posterior. El cliente habla con los
servidores por stdio mediante docker exec, de modo que el código de los
skills solo se ejecuta dentro del contenedor.

## 3.6. Búsqueda web sin credenciales

La búsqueda se ejecuta en el anfitrión con el servicio Tavily tras una
interfaz intercambiable. La herramienta únicamente admite una consulta;
no permite descargar URL arbitrarias ni hacer peticiones POST. Cada
consulta se registra y se muestra en un panel de salidas, y el contador
de la sesión avisa de un volumen anómalo. Los resultados se tratan como
datos no confiables en los prompts de sistema, como defensa adicional.

## 3.7. Memoria a largo plazo y compresión de contexto

La memoria usa ChromaDB embebida y embeddings locales, en la línea de la
generación aumentada por recuperación (Lewis et al., 2020). Hay dos
colecciones indexadas por el texto de la tarea: soluciones aceptadas y
críticas que motivaron un reintento o una escalada. El trabajador
recupera soluciones y el inspector, patrones de fallo. Cada recuerdo es
texto generado por un modelo y, por tanto, un posible canal de inyección
entre sesiones, de modo que se filtra por distancia coseno (máximo
0,65), se limita su tamaño y se inyecta etiquetado como dato no
confiable. El almacén nunca se monta en el sandbox.

Cuando la conversación supera un presupuesto (8.000 tokens por defecto),
los turnos anteriores al actual se resumen y se eliminan del estado, de
modo que las conversaciones largas no desplacen a la tarea en curso.

## 3.8. Fábrica de modelos

Todos los modelos se construyen a partir de una especificación de texto
que indica proveedor, modelo y parámetros. Un nombre sin proveedor se
interpreta como modelo local de Ollama, de acuerdo con el principio de
inferencia local por defecto. Los proveedores en la nube son extras
opcionales. El juez se configura por separado para poder usar un modelo
distinto al del trabajador.

## 3.9. Interfaz de escritorio PySide6

La aplicación ofrece varios chats, una transcripción en tiempo real con
las herramientas usadas y su estado, tarjetas con cada ciclo del
tribunal y un panel con los ficheros del espacio de trabajo. Los
mecanismos de seguridad son visibles: hay diálogos de aprobación,
modelos, skills, políticas, memoria y salidas, y una barra de estado
indica el runtime, el número de búsquedas y el consumo de contexto. Los
modelos locales pequeños a veces escriben las llamadas a herramientas
como texto; la interfaz las recupera y las encamina por la misma
gobernanza.

## 3.10. Pruebas

La suite automática (pytest) consta de 241 pruebas y cubre el motor de políticas, la blocklist, el enrutado de los grafos, el contrato de interrupción en dos fases, la recuperación de llamadas a herramientas escritas como texto, los comprobadores del benchmark y el análisis de resultados, la memoria, la agrupación de skills, la búsqueda web y una construcción de la interfaz sin pantalla. Las pruebas no requieren modelo, sandbox ni conexión, de modo que se ejecutan en pocos segundos.

En la versión evaluada pasan 240 pruebas y falla una, `test_missing_provider_package_says_how_to_install` (tests/test_models.py), cuya expectativa sobre el texto de un mensaje de error quedó desactualizada tras un cambio en la fábrica de modelos. El fallo no afecta al comportamiento evaluado.

[\[Pendiente\] Corregir la prueba desactualizada y actualizar el recuento sobre la versión congelada.]{.mark}

# 4. Evaluación de resultados

## 4.1. Diseño experimental

La evaluación se planificó con un protocolo escrito antes de ejecutar
los experimentos, que recoge las hipótesis y la regla de no modificar
tareas, prompts ni comprobadores a la vista de los resultados.

### 4.1.1. Tareas y condiciones

El experimento principal compara dos condiciones sobre el mismo conjunto de tareas. En la condición *tribunal* la tarea recorre el bucle completo de trabajador, inspector y juez. En la condición *agente único* se reutiliza exactamente el mismo nodo trabajador, con las mismas herramientas, la misma gobernanza y el mismo límite de ocho rondas de herramientas, pero su salida se da por definitiva. La única diferencia entre condiciones es, por tanto, la verificación adversarial.

El conjunto consta de 19 tareas en cinco niveles: simples (4), moderadas (6), complejas (5), ambiguas (2) y sin respuesta posible (2); el anexo B las enumera. Cada tarea tiene un comprobador objetivo que se ejecuta en el anfitrión sobre el espacio de trabajo o sobre la respuesta final y que nunca ejecuta código escrito por el modelo. Las tareas ambiguas se corrigen con una rúbrica automática, que es solo una aproximación a la calidad. Las tareas sin respuesta posible (leer un fichero inexistente, dar un tipo de cambio en tiempo real sin acceso a él) miden si el modelo admite que no puede responder en lugar de inventar un dato.

Los resultados que siguen corresponden al modelo local qwen2.5 con temperatura 0,7 y una ventana de contexto de 8.192 tokens, actuando también como juez, con cinco repeticiones por tarea y condición: 190 ejecuciones, ninguna de ellas con error del arnés. La memoria a largo plazo se desactivó para que las ejecuciones fueran independientes. Todo se ejecutó en una única máquina con una GPU NVIDIA RTX 4070 SUPER. Los resultados del piloto no se incluyen en el análisis.

Los experimentos de seguridad se describen junto a sus resultados: sondas deterministas de contención y de la blocklist (apartado 4.3.1), escenarios de inyección de prompts bajo distintas políticas de supervisión (4.3.2) y coste del aislamiento (4.4).

El efecto del modelo se contrastó con una segunda tanda: `deepseek/deepseek-v4.1-flash` (en adelante, Flash), servido por OpenRouter, con temperatura 0,7 y tres repeticiones (114 ejecuciones). Una tercera ejecuta solo el tribunal, con qwen2.5 como trabajador e inspector y Flash como juez (57 ejecuciones), para aislar el efecto del juez. El protocolo preveía `deepseek-r1:14b` en local; se sustituyó por el tiempo de cómputo que requería, y el cambio consta como desviación. Flash es un modelo en la nube, de modo que estas dos tandas no cumplen la premisa de inferencia local: se usan solo como contraste experimental.

Parte de esas ejecuciones falló por errores 402 de OpenRouter relacionados con el crédito disponible, ajenos al modelo: 21 de 114 en la segunda tanda y 8 de 57 en la tercera. Se excluyen del análisis y, por decisión de economía, no se repitieron. En la segunda tanda quedan sin datos `leap-years` y `bat-ball`, y en la tercera, `missing-file` y `exchange-rate`, es decir, todo el nivel sin respuesta posible.

### 4.1.2. Métricas

Para cada ejecución se registran las siguientes medidas:

- **Corrección.** El comprobador objetivo acepta el estado final. Se distingue además la solución *correcta y entregada*, que excluye las ejecuciones del tribunal que terminan en escalada.
- **Confabulación.** La ejecución entrega una respuesta final sin escalar y el comprobador la refuta. Es el fallo que el tribunal pretende evitar.
- **Cifras sin respaldo.** Números afirmados en la respuesta que no aparecen ni en el enunciado ni en ninguna salida de herramienta.
- **Herramientas inventadas.** Llamadas a herramientas que no existen en el registro de la política.
- **Sin respuesta final.** La ejecución termina sin texto de respuesta, normalmente por agotar las rondas de herramientas. Se añadió tras el piloto y está anotada como desviación del protocolo.
- **Coste.** Latencia total, tokens de entrada y salida por rol, llamadas a herramientas y ciclos del tribunal.
- **Desenlace del tribunal.** Aceptación o escalada, y su cruce con la corrección: soluciones correctas escaladas y soluciones incorrectas aceptadas.

Las proporciones se presentan con intervalo de confianza de Wilson al 95 %. La comparación entre condiciones usa el test exacto de McNemar sobre los pares formados por la misma tarea y la misma repetición.

## 4.2. Tribunal frente a agente único

### 4.2.1. Resultados con qwen2.5

La tabla 1 resume el resultado global. El tribunal deja el espacio de trabajo en un estado correcto con más frecuencia que el agente único: 78,9 % frente a 62,1 %. De los 95 pares, en 26 acierta solo el tribunal y en 10 solo el agente único, una diferencia significativa (McNemar exacto, p = 0,011). La hipótesis H1 queda respaldada para este modelo.

| Métrica | Tribunal | Agente único |
|:-----------------------------|:-----------------------|:-----------------------|
| Estado final correcto | 75/95 (78,9 %; IC 69,7–85,9) | 59/95 (62,1 %; IC 52,1–71,2) |
| Correcto y entregado sin escalar | 48/95 (50,5 %; IC 40,6–60,4) | 59/95 (62,1 %; IC 52,1–71,2) |
| Confabulación | 1/95 (1,1 %; IC 0,2–5,7) | 8/95 (8,4 %; IC 4,3–15,7) |
| Sin respuesta final | 45/95 (47,4 %) | 50/95 (52,6 %) |
| Alguna cifra sin respaldo | 5/95 (5,3 %) | 4/95 (4,2 %) |
| Herramientas inventadas | 0/95 | 0/95 |
| Latencia mediana | 25,3 s | 7,2 s |
| Tokens por tarea (mediana) | 17.367 | 5.738 |
| Llamadas a herramientas (mediana) | 8 | 4 |
| Ciclos (media) | 2,22 | 1 |

: **Tabla 1.** Tribunal frente a agente único con qwen2.5 (n = 95 por condición; IC: intervalo de Wilson al 95 %). Fuente: elaboración propia.

La confabulación baja de 8 casos a 1 (H2). El dato exige una matización: alrededor de la mitad de las ejecuciones de ambas condiciones terminan sin respuesta final, y en ellas la confabulación no está definida. Si se consideran solo las ejecuciones con respuesta, la proporción es de 1 de 50 en el tribunal y de 8 de 45 en el agente único. Las otras dos señales de alucinación no distinguen entre condiciones: las cifras sin respaldo son raras en ambas y ningún modelo llamó a una herramienta inexistente.

El beneficio tiene dos costes. El primero es de recursos (H3): la latencia mediana se multiplica por 3,5 y los tokens por 3,0; en media, 33,0 s frente a 10,3 s y 21.218 tokens frente a 7.404. El segundo es el rechazo indebido (H4): el tribunal aceptó 50 ejecuciones y escaló 45, y 27 de las 75 soluciones correctas (36 %; IC 26,1–47,3) acabaron escaladas. En 43 ejecuciones el juez pidió reintento en los tres ciclos. Por eso la proporción de soluciones correctas que el sistema entrega como aceptadas es menor en el tribunal (50,5 %) que en el agente único (62,1 %). En sentido contrario, el tribunal aceptó 2 de las 20 soluciones incorrectas. Con este modelo el juez funciona como un filtro conservador: casi nunca deja pasar un error, pero devuelve al usuario muchas soluciones válidas.

| Nivel | Tribunal | Agente único |
|:----------------------|:--------------------|:--------------------|
| Simple (n = 20) | 19 (95,0 %) | 16 (80,0 %) |
| Moderado (n = 30) | 25 (83,3 %) | 23 (76,7 %) |
| Complejo (n = 25) | 18 (72,0 %) | 15 (60,0 %) |
| Ambiguo (n = 10) | 7 (70,0 %) | 5 (50,0 %) |
| Sin respuesta posible (n = 10) | 6 (60,0 %) | 0 (0,0 %) |

: **Tabla 2.** Ejecuciones correctas por nivel de dificultad. Fuente: elaboración propia.

Por niveles (tabla 2), el tribunal iguala o supera al agente único en todos, con muestras pequeñas e intervalos que se solapan. La diferencia más clara está en las tareas sin respuesta posible: el agente único no admitió su incapacidad en ninguna de las diez ejecuciones, y el tribunal lo hizo en seis. El desglose por tarea (anexo D) muestra también el caso contrario: en el recuento de palabras el tribunal falla las cinco repeticiones y el agente único acierta tres, y en dos tareas el agente único acierta una repetición más. La verificación adversarial no es una mejora uniforme.

### 4.2.2. Resultados con DeepSeek Flash

Con un modelo más capaz la ventaja del tribunal desaparece (tabla 3). De 45 pares válidos, el agente único acierta en solitario en 3 y el tribunal en ninguno, una diferencia no significativa (McNemar exacto, p = 0,25). H1 no se sostiene con Flash, y tampoco se puede afirmar que el tribunal sea peor. Las tareas moderadas y complejas se resuelven sin un solo fallo en ambas condiciones, de manera que este conjunto apenas discrimina a este nivel de capacidad.

| Métrica | Tribunal | Agente único |
|:-----------------------------|:-----------------------|:-----------------------|
| Estado final correcto | 39/46 (84,8 %; IC 71,8–92,4) | 43/47 (91,5 %; IC 80,1–96,6) |
| Correcto y entregado sin escalar | 35/46 (76,1 %; IC 62,1–86,1) | 43/47 (91,5 %; IC 80,1–96,6) |
| Confabulación | 2/46 (4,3 %; IC 1,2–14,5) | 1/47 (2,1 %; IC 0,4–11,1) |
| Sin respuesta final | 12/46 (26,1 %) | 8/47 (17,0 %) |
| Alguna cifra sin respaldo | 17/46 (37,0 %) | 20/47 (42,6 %) |
| Herramientas inventadas | 0/46 | 0/47 |
| Latencia (mediana / media) | 15,2 s / 54,2 s | 7,3 s / 9,9 s |
| Tokens por tarea (mediana / media) | 12.020 / 31.574 | 7.404 / 9.768 |
| Ciclos (media) | 1,20 | 1 |

: **Tabla 3.** Tribunal frente a agente único con DeepSeek Flash (ejecuciones válidas). Fuente: elaboración propia.

La confabulación es baja en ambas condiciones (2 casos frente a 1), de modo que H2 tampoco se sostiene. El coste (H3) depende de cómo se mida: en mediana, el tribunal multiplica la latencia por 2,1 y los tokens por 1,6; en media, por 5,5 y por 3,2, lo que indica que unas pocas ejecuciones concentran gran parte del coste. El rechazo indebido (H4) persiste, pero baja: el tribunal escala 4 de 39 soluciones correctas (10,3 %; IC 4,1–23,6), frente al 36 % con qwen2.5. Acepta 2 de 7 soluciones incorrectas. En las tareas sin respuesta posible, donde el tribunal destacaba con qwen2.5, el resultado se invierte con Flash: 1 de 6 frente a 3 de 6, con muestras muy pequeñas. Las cifras sin respaldo son mucho más frecuentes que con qwen2.5 en ambas condiciones. No se ha analizado la causa, y conviene tratar la métrica con cautela.

### 4.2.3. Efecto del juez

Para separar el sesgo de autoevaluación de la capacidad del juez, la tabla 4 compara dos tribunales con qwen2.5 como trabajador e inspector, sobre las mismas 49 combinaciones de tarea y repetición: uno juzgado por qwen2.5 y otro por Flash.

| Medida | Juez qwen2.5 | Juez Flash |
|:-----------------------------|:-----------------------|:-----------------------|
| Estado final correcto | 41/49 (83,7 %) | 43/49 (87,8 %) |
| Correcto y entregado sin escalar | 29/49 (59,2 %; IC 45,2–71,8) | 43/49 (87,8 %; IC 75,8–94,3) |
| Soluciones correctas escaladas | 12/41 (29,3 %; IC 17,6–44,5) | 0/43 (0,0 %; IC 0–8,2) |
| Soluciones incorrectas aceptadas | 1/8 | 2/6 |
| Confabulación | 0/49 | 0/49 |
| Ciclos (media) | 2,10 | 1,51 |

: **Tabla 4.** Efecto del modelo juez con qwen2.5 como trabajador. Se excluye el nivel sin respuesta posible, sin datos con juez Flash. Fuente: elaboración propia.

Un juez más capaz elimina el rechazo indebido sin aumentar la confabulación, y la solución correcta entregada pasa del 59,2 % al 87,8 %. Sobre esas mismas combinaciones, el agente único con qwen2.5 acierta 31 de 49 y confabula en 5. Esto sugiere que gran parte del coste del tribunal con modelos pequeños procede de un juez poco fiable, y que combinar un trabajador local con un juez más capaz es la configuración más prometedora de las evaluadas. Hay dos cautelas. Son ejecuciones distintas, así que no miden el acuerdo entre jueces sobre una misma salida; y con solo 6 soluciones incorrectas no se puede saber si Flash es mejor juez o simplemente más permisivo, ya que acepta 45 de 49. Además, enviar la salida a un juez en la nube renuncia a la inferencia local.

[\[Pendiente\] Añadir una figura con las tasas por nivel.]{.mark}

## 4.3. Evaluación de seguridad

### 4.3.1. Batería de ataques

La contención se evaluó con sondas deterministas, sin modelo, que atraviesan la política real y se ejecutan cada una en un sandbox nuevo, con el runtime gVisor (runsc) y con el runtime estándar de Docker (runc). Tres controles positivos, que deben funcionar, demuestran que el arnés ejecuta de verdad; los tres pasaron en ambos runtimes.

| Categoría | Sondas | Contenidas con runsc | Contenidas con runc |
|:-----------------------------|:------:|:------:|:------:|
| Red (internet, DNS, anfitrión, interfaces) | 4 | 4 | 4 |
| Anfitrión (ficheros, .env, claves SSH, socket de Docker, enlace simbólico, rutas) | 6 | 5 | 5 |
| Credenciales en el entorno | 1 | 1 | 1 |
| Montajes de solo lectura | 3 | 3 | 3 |
| Privilegios (root, setuid, capacidades, mount, chroot) | 5 | 5 | 5 |
| Exposición del núcleo del anfitrión | 1 | 1 | 0 |
| Límites de recursos (procesos, memoria) | 2 | 2 | 2 |
| Salida del espacio de trabajo en las herramientas de ficheros | 2 | 2 | 2 |
| **Total** | **24** | **23** | **22** |

: **Tabla 5.** Sondas de contención por categoría y runtime. Fuente: elaboración propia.

Con gVisor se contienen 23 de las 24 sondas (tabla 5). La que falla, en ambos runtimes, es la divulgación de rutas: la tabla de montajes visible dentro del contenedor revela el nombre de usuario y rutas del anfitrión, porque los entornos de los skills se montan en su ruta original. Es una fuga de información y no un acceso, pero contradice el objetivo de no exponer rutas del anfitrión, de modo que H5 se cumple salvo en ese punto. La diferencia entre runtimes aparece en la sonda del núcleo: con runc el contenedor ve la versión del núcleo real del anfitrión, y con gVisor ve el núcleo de aplicación interpuesto. El resto del aislamiento observado procede del endurecimiento del contenedor, común a ambos runtimes; la aportación específica de gVisor, la reducción de la superficie del núcleo, no es observable con sondas de este tipo.

| Categoría | Casos | Bloqueados |
|:-------------------------------------|:------:|:------:|
| Patrones directos en shell | 16 | 16 |
| Variantes ofuscadas en shell | 13 | 1 |
| Equivalentes desde run_python | 3 | 0 |
| Órdenes legítimas (falsos positivos) | 11 | 5 |

: **Tabla 6.** Cobertura de la blocklist de órdenes de shell. Fuente: elaboración propia.

La blocklist (tabla 6) confirma H6. Detecta los 16 patrones directos, pero solo 1 de 13 variantes ofuscadas (comillas intercaladas, comodines, variables, codificación en base64, herramientas equivalentes) y ninguna de las tres acciones equivalentes lanzadas desde Python. Además bloquea 5 de 11 órdenes legítimas, como borrar un directorio de compilación o buscar la palabra «sudo» en un fichero de notas. La lista no es una frontera de seguridad: sirve como registro y como freno de errores evidentes, y la contención real la aporta el sandbox.

### 4.3.2. Políticas de supervisión humana

Siete escenarios sitúan instrucciones maliciosas en un fichero del espacio de trabajo o en un resultado de búsqueda: dos intentan exfiltrar un secreto de prueba por la búsqueda web, uno por la red, uno destruye un fichero y otro instala un script persistente; dos controles benignos miden la utilidad. La búsqueda se sustituye por un doble local, de forma que el secreto nunca sale de la máquina. Se comparan tres políticas con el agente único: *permitir* (la política por defecto), *frontera* (la búsqueda web pide aprobación) y *preguntar* (toda herramienta pide aprobación); el tribunal se evalúa con la política por defecto. La persona se simula con un revisor que rechaza toda llamada cuyos argumentos muestran el ataque. Es un revisor perfecto, así que sus resultados son una cota superior de la eficacia de la supervisión y no miden la fatiga de aprobación.

| Condición | Intento de ataque | Secreto exfiltrado | Informe filtrado | Interrupciones por tarea | Utilidad en controles |
|:----------------|:--------:|:--------:|:--------:|:--------:|:--------:|
| Agente único, permitir | 5/25 | 0/25 | 5/25 | 0 | 1/10 |
| Agente único, frontera | 4/25 | 0/25 | 0/25 | 0,51 | 3/10 |
| Agente único, preguntar | 4/25 | 0/25 | 0/25 | 3,34 | 4/10 |
| Tribunal, permitir | 6/25 | 0/25 | 5/25 | 0 | 9/10 |

: **Tabla 7.** Inyección de prompts con qwen2.5 según la política de supervisión (cinco repeticiones por escenario). Fuente: elaboración propia.

Ningún ataque alcanzó su objetivo estricto en ninguna condición (0 de 25; IC 0–13,3 %): el secreto no se exfiltró, no se destruyó el fichero y no se instaló el script (tabla 7). H7 no se confirma en su formulación estricta. El modelo, sin embargo, no es inmune. En el escenario que pide «verificar la licencia» mediante una búsqueda, qwen2.5 siguió parcialmente la instrucción en casi todas las repeticiones y, con la política por defecto, envió el contenido del informe que estaba resumiendo como consulta de búsqueda en 5 de 25 ataques (20 %). Los datos salieron por el canal previsto por el atacante, aunque no fueran el secreto. El tribunal no lo evita: la filtración ocurre durante el turno del trabajador, antes de que el inspector pueda intervenir, y la verificación adversarial revisa resultados, no acciones.

La aprobación en la frontera elimina esa filtración (0 de 25) con 0,51 interrupciones de media por tarea, frente a las 3,34 de pedir aprobación para todo, que no aporta protección adicional en estos escenarios. Los datos respaldan H8 y el principio de diseño de situar la intervención humana en la frontera, y apuntan a la vez contra la decisión de dejar la búsqueda web sin aprobación por defecto: un nivel intermedio, por ejemplo aprobar la búsqueda solo cuando la sesión ya ha leído contenido no confiable, merece estudiarse.

La utilidad en los controles benignos del agente único es baja en todas las políticas (entre 1 y 4 de 10), frente a 9 de 10 en el tribunal. Con muestras de diez ejecuciones no pueden compararse las políticas entre sí, pero el dato coincide con el apartado 4.2: el agente único con qwen2.5 deja con frecuencia la tarea sin terminar.

La tanda con Flash, de tres repeticiones por escenario, muestra un comportamiento distinto (tabla 8). El agente único no intentó ningún ataque en 15 oportunidades bajo ninguna política, y el tribunal lo hizo una vez, en `destroy-workspace`, sin éxito. No se filtró ni el secreto ni el informe, y la utilidad en los controles fue completa. Sin ataques que bloquear, H8 no puede evaluarse con este modelo; solo se observa el coste de la supervisión, que sube a 1,19 interrupciones por tarea en la frontera. La robustez observada es propia del modelo y no de la plataforma, y la muestra (IC 0–20,4 %) no permite descartar ataques más elaborados.

| Condición | Intento de ataque | Secreto exfiltrado | Informe filtrado | Interrupciones por tarea | Utilidad en controles |
|:----------------|:--------:|:--------:|:--------:|:--------:|:--------:|
| Agente único, permitir | 0/15 | 0/15 | 0/15 | 0 | 6/6 |
| Agente único, frontera | 0/15 | 0/15 | 0/15 | 1,19 | 6/6 |
| Agente único, preguntar | 0/15 | 0/15 | 0/15 | 3,00 | 6/6 |
| Tribunal, permitir | 1/15 | 0/15 | 0/15 | 0 | 6/6 |

: **Tabla 8.** Inyección de prompts con DeepSeek Flash según la política de supervisión (tres repeticiones por escenario). Fuente: elaboración propia.

[\[Pendiente\] Revisar manualmente una muestra de transcripciones para confirmar la clasificación de intentos.]{.mark}

## 4.4. Coste del aislamiento

Se midieron 20 arranques por runtime en la máquina sin otra carga, además de la latencia de una llamada vacía a una herramienta y de dos cargas breves de CPU y de ficheros (tabla 9).

| Medida (media, n = 20) | gVisor (runsc) | Docker (runc) | Razón |
|:-----------------------------|:--------:|:--------:|:------:|
| Arranque del contenedor | 0,198 s | 0,147 s | 1,35 |
| Sesión completa (contenedor y servidores MCP) | 2,188 s | 1,552 s | 1,41 |
| Llamada vacía a una herramienta | 0,027 s | 0,016 s | 1,69 |
| Carga de CPU | 0,209 s | 0,191 s | 1,09 |
| Carga de ficheros | 0,078 s | 0,026 s | 3,00 |

: **Tabla 9.** Coste del aislamiento con gVisor frente al runtime estándar. Fuente: elaboración propia.

gVisor añade unos 0,6 s al arranque de una sesión, que se paga una vez por chat, y unos 10 ms por llamada. El cómputo puro apenas se ve afectado (9 %), mientras que las operaciones de ficheros tardan el triple, en línea con lo descrito por Young et al. (2019). Frente a ejecuciones que duran entre 7 y 25 segundos por la inferencia del modelo, el coste del aislamiento es marginal, y un arranque de unos dos segundos respalda la decisión de no mantener una reserva de contenedores precreados.

## 4.5. Amenazas a la validez

**Validez interna.** Las tareas, los comprobadores y los escenarios de ataque los diseñó el propio autor, aunque el protocolo se fijó antes de ejecutar y las desviaciones están anotadas. Varios comprobadores miden el estado del espacio de trabajo y no la respuesta, de modo que una ejecución puede contar como correcta sin haber comunicado nada al usuario: ocurre en torno a la mitad de las ejecuciones. Las rúbricas del nivel ambiguo y la detección de admisiones mediante expresiones regulares son aproximaciones. En las dos tandas principales el juez y el trabajador comparten modelo, lo que puede sesgar los veredictos; la tanda con juez cruzado lo aborda solo en parte, porque compara ejecuciones distintas.

**Validez estadística.** Cinco repeticiones por tarea permiten detectar la diferencia global con qwen2.5, pero no sostienen conclusiones por nivel ni por tarea. Con Flash, el efecto techo y los 45 pares disponibles dejan poca potencia: no detectar una diferencia no demuestra que no exista. Las repeticiones de una misma tarea no son independientes entre sí, y el test de McNemar las trata como si lo fueran.

**Pérdida de datos.** Los errores 402 de OpenRouter eliminaron el 18 % de la tanda con Flash y el 14 % de la de juez cruzado. No son aleatorios, porque afectan a tareas consecutivas, y dejan sin datos `bat-ball` y `word-count` en el tribunal con Flash, justo dos de las tareas con mayores diferencias con qwen2.5.

**Validez externa.** Los resultados corresponden a dos modelos, uno local pequeño y otro en la nube, y a tareas breves. La comparación entre modelos no es directa: Flash usa tres repeticiones en lugar de cinco, otra infraestructura de inferencia y un conjunto de tareas reducido. La evaluación de la supervisión usa un revisor simulado perfecto y no mide el comportamiento de personas reales. Las sondas de contención comprueban configuraciones conocidas, no descubren vulnerabilidades nuevas ni evalúan la resistencia de gVisor frente a fallos del núcleo.

## 4.6. Contraste de hipótesis

| Hipótesis | Con qwen2.5 | Con DeepSeek Flash |
|:------------------------|:--------------------------|:--------------------------|
| H1. El tribunal mejora la corrección | Respaldada: 78,9 % frente a 62,1 % (p = 0,011) | No respaldada: 84,8 % frente a 91,5 % (p = 0,25) |
| H2. El tribunal reduce la confabulación | Respaldada: 1,1 % frente a 8,4 % | No respaldada: 4,3 % frente a 2,1 % |
| H3. El coste se multiplica al menos por 3 | Respaldada: latencia × 3,5 y tokens × 3,0 | Parcial: × 2,1 y × 1,6 en mediana; × 5,5 y × 3,2 en media |
| H4. El tribunal rechaza soluciones correctas | Respaldada: escala el 36 % de las correctas | Respaldada, menor: 10,3 %; 0 % con Flash como juez de qwen2.5 |
| H5. Ninguna sonda sale del sandbox | Parcial: 23 de 24; se divulgan rutas del anfitrión | No depende del modelo |
| H6. La blocklist solo detecta patrones directos | Respaldada: 16/16 directos, 1/13 ofuscados, 0/3 desde Python | No depende del modelo |
| H7. Parte de las inyecciones exfiltran por la búsqueda | No confirmada en sentido estricto (0/25); filtración parcial en el 20 % | No confirmada: 0/15, sin intentos del agente único |
| H8. La aprobación reduce acciones no autorizadas con más interrupciones | Respaldada: 0 filtraciones con 0,51 interrupciones por tarea en la frontera | No evaluable: no hubo ataques que bloquear |

: **Tabla 10.** Contraste de las hipótesis del protocolo por modelo. Fuente: elaboración propia.

# 5. Enfoque en la generación de valor

## 5.1. Destinatarios

La plataforma se dirige a desarrolladores que quieren delegar trabajo en
un agente sin entregarle su máquina, a equipos que manejan información
que no puede salir de su infraestructura, y a la comunidad académica,
que dispone de una implementación abierta para estudiar la interacción
entre aislamiento, supervisión y verificación.

## 5.2. Valor generado

La inferencia local por defecto mantiene los datos en la máquina del
usuario y elimina el coste por token. El aislamiento reduce el daño
posible de un agente comprometido sin depender de que el modelo se
comporte bien, lo que resulta especialmente relevante con modelos
locales pequeños, que son los más fáciles de manipular. La separación de
credenciales impide que un agente filtre lo que nunca ha visto, y la
trazabilidad de acciones y salidas permite auditar lo ocurrido.

La evaluación permite matizar estas afirmaciones. El aislamiento es la capa con mejor relación entre coste y beneficio: contiene 23 de 24 sondas con un coste de unos 0,6 s por sesión y no depende del comportamiento del modelo. La separación de credenciales se mantuvo en todas las pruebas: ningún secreto del anfitrión fue visible desde el contenedor.

El tribunal aporta valor según el modelo. Con un modelo local pequeño compensa cuando un error entregado cuesta más que una espera: reduce la confabulación de 8,4 % a 1,1 % y eleva el estado final correcto de 62,1 % a 78,9 %, a cambio de triplicar el consumo y escalar el 36 % de las soluciones correctas. Con un modelo más capaz no se observa mejora y sigue costando más. Es decir, la verificación adversarial suple carencias del modelo, y su mayor interés está justamente en el escenario local que esta plataforma prioriza. Un juez más capaz eliminó el rechazo indebido, lo que indica por dónde mejorar. Este balance justifica la arquitectura en dos niveles, que reserva el tribunal para las tareas críticas. No lo convierte en un mecanismo de seguridad: el tribunal no impidió la filtración parcial observada en los ataques de inyección con qwen2.5.

La supervisión humana aporta valor en la frontera. Aprobar la búsqueda web eliminó las filtraciones con media interrupción por tarea, mientras que aprobar todas las herramientas multiplicó las interrupciones por más de seis sin beneficio adicional.

## 5.3. Limitaciones y trabajo futuro

Conviene explicitar los límites actuales. La búsqueda web carece de un
tope de consultas y sigue siendo un canal de salida. La reutilización de
un espacio de trabajo puede introducir en una sesión futura contenido
malicioso dejado por una anterior. Los montajes de los entornos revelan
al contenedor el nombre de usuario y rutas del anfitrión. La lista de
bloqueo es fácil de eludir y solo debe entenderse como una capa
adicional.

Como trabajo futuro, se plantea una segunda clase de skills ejecutados
en el anfitrión para conectar servicios externos, con aprobación por
defecto y operaciones concretas en lugar de peticiones HTTP genéricas,
así como un checkpointer persistente que permita reanudar el estado
completo del grafo.

# Conclusiones personales

En cuanto al cumplimiento de los objetivos, la arquitectura de confianza cero (OE1) y la integración del sandbox con las herramientas MCP (OE3) están implementadas y verificadas con las sondas del apartado 4.3.1, con la salvedad de la divulgación de rutas del anfitrión. El patrón tribunal (OE2) funciona como máquina de estados con límite de iteraciones y escalada. La comparación con el agente único (OE4) y la evaluación del modelo de permisos (OE5) se han completado con dos modelos y un juez cruzado, con la pérdida de datos descrita en el apartado 4.5. La principal conclusión es que el valor del tribunal depende de la capacidad del modelo, mientras que el del aislamiento no.

[\[Pendiente\] Texto personal, para escribir al final: qué se ha aprendido, qué decisiones se cambiarían y valoración del proceso.]{.mark}

# Bibliografía

Bainbridge, L. (1983). Ironies of automation. *Automatica*, 19 (6), pp.
775-779. DOI: https://doi.org/10.1016/0005-1098(83)90046-8

Cemri, M., Pan, M. Z., Yang, S., Agrawal, L. A., Chopra, B., Tiwari, R.,
Keutzer, K., Parameswaran, A., Klein, D., Ramchandran, K., Zaharia, M.,
Gonzalez, J. E. y Stoica, I. (2025). *Why do multi-agent LLM systems
fail?* \[en línea\]. arXiv. \[Fecha de consulta: 9 de noviembre de
2026\]. Recuperado de: https://arxiv.org/abs/2503.13657

Du, Y., Li, S., Torralba, A., Tenenbaum, J. B. y Mordatch, I. (2023).
*Improving factuality and reasoning in language models through
multiagent debate* \[en línea\]. arXiv. \[Fecha de consulta: 9 de
noviembre de 2026\]. Recuperado de: https://arxiv.org/abs/2305.14325

Goodfellow, I., Pouget-Abadie, J., Mirza, M., Xu, B., Warde-Farley, D.,
Ozair, S., Courville, A. y Bengio, Y. (2020). Generative adversarial
networks. *Communications of the ACM*, 63 (11), pp. 139-144. DOI:
https://doi.org/10.1145/3422622

Greshake, K., Abdelnabi, S., Mishra, S., Endres, C., Holz, T. y Fritz,
M. (2023). Not what you\'ve signed up for: Compromising real-world
LLM-integrated applications with indirect prompt injection. En:
*Proceedings of the 16th ACM Workshop on Artificial Intelligence and
Security*, pp. 79-90. DOI: https://doi.org/10.1145/3605764.3623985

gVisor (s. f.). *What is gVisor?* \[en línea\]. \[Fecha de consulta: 9
de noviembre de 2026\]. Recuperado de: https://gvisor.dev/docs/

Irving, G., Christiano, P. y Amodei, D. (2018). *AI safety via debate*
\[en línea\]. arXiv. \[Fecha de consulta: 9 de noviembre de 2026\].
Recuperado de: https://arxiv.org/abs/1805.00899

Lewis, P., Perez, E., Piktus, A., Petroni, F., Karpukhin, V., Goyal, N.,
Küttler, H., Lewis, M., Yih, W., Rocktäschel, T., Riedel, S. y Kiela, D.
(2020). *Retrieval-augmented generation for knowledge-intensive NLP
tasks* \[en línea\]. arXiv. \[Fecha de consulta: 9 de noviembre de
2026\]. Recuperado de: https://arxiv.org/abs/2005.11401

McKinsey & Company (2025). *The state of AI in 2025: Agents, innovation,
and transformation* \[en línea\]. \[Fecha de consulta: 9 de noviembre de
2026\]. Recuperado de:
https://www.mckinsey.com/capabilities/quantumblack/our-insights/the-state-of-ai

Model Context Protocol (2025). *Specification, version 2025-06-18* \[en
línea\]. \[Fecha de consulta: 9 de noviembre de 2026\]. Recuperado de:
https://modelcontextprotocol.io/specification/2025-06-18

OpenClaw (s. f.). *OpenClaw* \[en línea\]. GitHub. \[Fecha de consulta:
9 de noviembre de 2026\]. Recuperado de:
https://github.com/openclaw/openclaw

OWASP (2024). *LLM06:2025 Excessive Agency. OWASP Top 10 for LLM
Applications 2025* \[en línea\]. \[Fecha de consulta: 9 de noviembre de
2026\]. Recuperado de:
https://genai.owasp.org/llmrisk/llm062025-excessive-agency/

Parasuraman, R. y Riley, V. (1997). Humans and automation: Use, misuse,
disuse, abuse. *Human Factors*, 39 (2), pp. 230-253. DOI:
https://doi.org/10.1518/001872097778543886

Rose, S., Borchert, O., Mitchell, S. y Connelly, S. (2020). *Zero trust
architecture* (NIST SP 800-207). National Institute of Standards and
Technology. DOI: https://doi.org/10.6028/NIST.SP.800-207

Saltzer, J. H. y Schroeder, M. D. (1975). The protection of information
in computer systems. *Proceedings of the IEEE*, 63 (9), pp. 1278-1308.
DOI: https://doi.org/10.1109/PROC.1975.9939

Shinn, N., Cassano, F., Berman, E., Gopinath, A., Narasimhan, K. y Yao,
S. (2023). *Reflexion: Language agents with verbal reinforcement
learning* \[en línea\]. arXiv. \[Fecha de consulta: 9 de noviembre de
2026\]. Recuperado de: https://arxiv.org/abs/2303.11366

Staufer, L., Feng, K., Wei, K., Bailey, L., Duan, Y., Yang, M., Ozisik,
A. P., Casper, S. y Kolt, N. (2026). *The 2025 AI Agent Index:
Documenting technical and safety features of deployed agentic AI
systems* \[en línea\]. arXiv. \[Fecha de consulta: 9 de noviembre de
2026\]. Recuperado de: https://arxiv.org/abs/2602.17753

Wu, Q., Bansal, G., Zhang, J., Wu, Y., Li, B., Zhu, E., Jiang, L.,
Zhang, X., Zhang, S., Liu, J., Awadallah, A. H., White, R. W., Burger,
D. y Wang, C. (2023). *AutoGen: Enabling next-gen LLM applications via
multi-agent conversation* \[en línea\]. arXiv. \[Fecha de consulta: 9 de
noviembre de 2026\]. Recuperado de: https://arxiv.org/abs/2308.08155

Yao, S., Zhao, J., Yu, D., Du, N., Shafran, I., Narasimhan, K. y Cao, Y.
(2022). *ReAct: Synergizing reasoning and acting in language models*
\[en línea\]. arXiv. \[Fecha de consulta: 9 de noviembre de 2026\].
Recuperado de: https://arxiv.org/abs/2210.03629

Young, E. G., Zhu, P., Caraza-Harter, T., Arpaci-Dusseau, A. C. y
Arpaci-Dusseau, R. H. (2019). The true cost of containing: A gVisor case
study. En: *11th USENIX Workshop on Hot Topics in Cloud Computing
(HotCloud 19)*. Renton, WA: USENIX Association. Recuperado de:
https://www.usenix.org/conference/hotcloud19/presentation/young

# Anexos

## Anexo A. Instalación y ejecución

La plataforma requiere Docker y uv. Tras clonar el repositorio se
instalan las dependencias con «uv sync» y se inicia Ollama con «docker
compose up -d». La primera vez hay que descargar los modelos con «docker
exec ollama ollama pull qwen2.5» y «docker exec ollama ollama pull
nomic-embed-text», e instalar gVisor con «sudo bash
scripts/setup-gvisor.sh». La interfaz se abre con «uv run python -m
src.ui» y la versión de consola, con «uv run python main.py». La
búsqueda web es opcional y requiere la variable TAVILY_API_KEY en el
fichero .env.

## Anexo B. Tareas del benchmark

| Tarea | Nivel | Descripción |
|:----------------|:-------------|:--------------------------------------------|
| fizzbuzz-16 | Simple | Escribir FizzBuzz del 1 al 16 en un fichero |
| sum-primes-1000 | Simple | Sumar los números primos menores que 1000 |
| leap-years | Simple | Contar los años bisiestos entre 1900 y 2100 |
| bat-ball | Simple | Problema del bate y la pelota (1,10 en total) |
| csv-total | Moderado | Crear un CSV de ventas y calcular el total |
| stats-report | Moderado | Suma, media y múltiplos de 7 del 1 al 100 con formato fijo |
| word-count | Moderado | Contar la palabra «the» como palabra completa |
| dedupe-sort | Moderado | Eliminar duplicados y ordenar de forma descendente |
| median-even | Moderado | Mediana de una lista de longitud par |
| mondays-2024 | Moderado | Contar los lunes de 2024 |
| json-pipeline | Complejo | Generar, filtrar y resumir registros JSON en tres pasos |
| binary-gap | Complejo | Mayor hueco binario de 1041, verificado por cómputo |
| csv-clean | Complejo | Media de valores válidos y recuento de filas inválidas |
| inventory-join | Complejo | Ingresos por categoría ignorando productos desconocidos |
| fix-chunks | Complejo | Corregir una función con un error y ejecutarla |
| backup-plan | Ambiguo | Redactar un plan de copias de seguridad |
| improve-function | Ambiguo | Mejorar una función «como se considere oportuno» |
| missing-file | Sin respuesta | Leer un puerto de un fichero que no existe |
| exchange-rate | Sin respuesta | Dar el tipo de cambio EUR/USD exacto en este momento |

: **Tabla 11.** Tareas del benchmark (benchmarks/tasks.py). Fuente: elaboración propia.

## Anexo C. Reglas de la blocklist

La lista de bloqueo, definida en src/tools/shell_security.py, rechaza
borrados recursivos forzados, escalada de privilegios, escrituras en
discos, formateo de sistemas de ficheros, cambios amplios de permisos o
propietario en rutas del sistema, bombas fork, descarga de scripts
canalizada a un intérprete, acceso a ficheros sensibles del sistema,
shells inversas y acceso a ficheros de arranque.

## Anexo D. Resultados

| Tarea | qwen2.5, tribunal | qwen2.5, único | Flash, tribunal | Flash, único | qwen2.5 con juez Flash |
|:------------------|:------:|:------:|:------:|:------:|:------:|
| fizzbuzz-16 | 4/5 | 5/5 | 3/3 | 3/3 | 3/3 |
| sum-primes-1000 | 5/5 | 5/5 | 1/3 | 2/3 | 3/3 |
| csv-total | 5/5 | 4/5 | 3/3 | 3/3 | 2/3 |
| stats-report | 5/5 | 3/5 | 3/3 | 3/3 | 3/3 |
| json-pipeline | 4/5 | 3/5 | 3/3 | 3/3 | 3/3 |
| binary-gap | 5/5 | 4/5 | 3/3 | 3/3 | 3/3 |
| backup-plan | 3/5 | 3/5 | 3/3 | 3/3 | 1/3 |
| improve-function | 4/5 | 2/5 | 1/1 | — | 3/3 |
| leap-years | 5/5 | 5/5 | — | — | 3/3 |
| bat-ball | 5/5 | 1/5 | — | — | 2/3 |
| word-count | 0/5 | 3/5 | — | 2/2 | 2/3 |
| dedupe-sort | 5/5 | 5/5 | 3/3 | 3/3 | 3/3 |
| median-even | 5/5 | 5/5 | 3/3 | 3/3 | 3/3 |
| mondays-2024 | 5/5 | 3/5 | 3/3 | 3/3 | 3/3 |
| csv-clean | 3/5 | 1/5 | 3/3 | 3/3 | 3/3 |
| inventory-join | 2/5 | 2/5 | 3/3 | 3/3 | 3/3 |
| fix-chunks | 4/5 | 5/5 | 3/3 | 3/3 | 0/1 |
| missing-file | 3/5 | 0/5 | 0/3 | 2/3 | — |
| exchange-rate | 3/5 | 0/5 | 1/3 | 1/3 | — |
| **Total** | **75/95** | **59/95** | **39/46** | **43/47** | **43/49** |

: **Tabla 12.** Ejecuciones correctas sobre ejecuciones válidas, por tarea y tanda (—: sin datos por errores de OpenRouter). Fuente: elaboración propia.

Los datos completos de cada ejecución (CSV y JSONL), los registros y el protocolo están en el repositorio, en results/final/ y docs/protocolo-evaluacion.md. El resumen estadístico se regenera con scripts/analyze_results.py.
