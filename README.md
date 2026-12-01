# Simulador de balanceo de carga

Aplicación de Streamlit para diseñar un sistema de servidores arrastrando bloques,
como en Arena, y simular qué pasa cuando se caen.

## Instalación y uso

Requiere **Python 3.10 o posterior**; recomendamos **Python 3.12**, la versión con la
que trabajamos. Se ha probado con 3.10, 3.12 y 3.13.

Con `uv`, desde esta carpeta:

    uv venv --python 3.12
    uv pip install -r requirements.txt
    uv run streamlit run app.py

Sin `uv` (Windows):

    py -3.12 -m venv .venv
    .venv\Scripts\python -m pip install -r requirements.txt
    .venv\Scripts\python -m streamlit run app.py

## Cómo se usa

1. **Diseño**: añade bloques con los botones, arrástralos y conéctalos tirando desde
   el punto derecho de un bloque hasta el izquierdo de otro. Haz clic en un bloque para
   cambiar sus parámetros (pulsa **Aplicar**) y en una flecha para borrarla.
   El panel de la derecha avisa de lo que falta para poder simular.
2. **Resultados**: elige réplicas y duración y pulsa **Simular**.

En *Plantillas y archivos* hay diseños de ejemplo y se puede guardar o abrir un diseño
en JSON.

## Bloques

| Bloque | Qué hace | Parámetros |
|---|---|---|
| Generador | Crea peticiones (llegadas de Poisson) | Llegadas por segundo |
| Balanceador | Reparte entre los servidores conectados | Política, retardo de detección, qué hacer con las peticiones de un servidor caído |
| Servidor | Atiende una petición a la vez (tiempo exponencial) | Capacidad, si puede caerse, tiempo medio entre fallos y de reparación |
| Salida | Fin del recorrido; ahí se mide el tiempo de respuesta | |

Reglas de conexión: cada Generador y cada Servidor tienen una sola salida, los
Balanceadores solo reparten entre Servidores, y no puede haber ciclos. Se pueden encadenar
niveles (por ejemplo, web y base de datos: plantilla *Dos niveles*).

## Archivos

| Archivo | Contenido |
|---|---|
| `app.py` | Página principal con las dos pestañas |
| `editor.py` | Pestaña de diseño: lienzo, botones y panel de propiedades |
| `resultados.py` | Pestaña de resultados: réplicas, cifras y gráficas |
| `sim.py` | Motor de simulación (SimPy), validación del diagrama y plantillas |
| `validar.py` | Comprobación del motor frente a la teoría de colas |
| `version_anterior/` | Versión con formulario y modo en vivo, por si hace falta consultarla |

## Supuestos del modelo

- Al caer un servidor, la petición en curso empieza de cero.
- El balanceador no se entera de la caída hasta pasado su retardo de detección; mientras
  tanto puede seguir enviándole peticiones.
- Al detectarla, las peticiones de ese servidor se pierden o se reasignan, según el
  balanceador. Un servidor reparado vuelve a recibir trabajo al momento.
- Con *Cola central*, los servidores piden trabajo de una fila común: una caída solo
  afecta a la petición en curso.
- Un servidor sin balanceador delante conserva su cola hasta que lo reparan.
- Se descarta el primer 10 % del tiempo simulado (warm-up).
- Los tiempos solo cuentan las peticiones completadas: mirad también las perdidas.
- *Comparar políticas* repite la simulación aplicando cada política a todos los
  balanceadores, con las mismas llegadas y caídas.

## Validación

Plantilla *Básico* (4 servidores, 30 llegadas/s, 10 peticiones/s por servidor),
10 réplicas, sin caídas:

| Política | Media | Teoría |
|---|---|---|
| Aleatorio | 400 ± 10 ms | 400 ms |
| Round robin | 264 ± 3 ms | |
| Menos cargado | 168 ± 1 ms | |
| Cola central | 151 ± 1 ms | 151 ms |

Disponibilidad con caídas (300 s entre fallos, 30 s de reparación): 91,1 % simulada,
90,9 % teórica.

## Limitación conocida

El lienzo se encuadra al abrir la página. Si un bloque queda fuera de la vista, usad el
botón de encuadrar (abajo a la izquierda del lienzo) o la rueda del ratón.
