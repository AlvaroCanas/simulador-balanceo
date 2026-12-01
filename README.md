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
   cambiar sus parámetros y pulsa **Aplicar** (sin Aplicar, el cambio no se guarda).
   Haz clic en una flecha para borrarla. El panel de la derecha avisa de lo que falta
   para poder simular.
2. **Resultados**: elige réplicas y tiempo simulado y pulsa **Simular**. El tiempo simulado
   está en segundos del sistema; los tiempos de respuesta, en milisegundos.

Para que las políticas se diferencien, las llegadas deben ser menores que la capacidad
total (utilización = llegadas / capacidad, idealmente entre el 70 % y el 90 %). Por encima
del 100 % las colas crecen sin límite y todas las políticas dan lo mismo.

### Plantillas y archivos

- **Plantillas**: *Básico*, *Dos niveles* y *Vacío*. Están escritas en `sim.py`
  (función `template()`), no son archivos. Cargar una sustituye el diagrama actual.
- **Descargar diseño (JSON)** / **Abrir diseño**: guardan y recuperan un diagrama. El
  diseño se pierde al recargar la página o reiniciar Streamlit, así que conviene
  guardarlo. Al abrir un JSON, los parámetros que falten toman su valor por defecto.

Formato del JSON: `blocks` (cada bloque con `kind`, `name`, `pos` y sus parámetros) y
`links` (pares `[origen, destino]`).

## Bloques

| Bloque | Qué hace | Parámetros |
|---|---|---|
| Generador | Crea peticiones (llegadas de Poisson) | Llegadas por segundo |
| Balanceador | Reparte entre los servidores conectados | Política, retardo de detección, qué hacer con las peticiones de un servidor caído |
| Servidor | Atiende una petición a la vez (tiempo exponencial) | Capacidad, si puede caerse, tiempo medio entre fallos y de reparación |
| Salida | Fin del recorrido; ahí se mide el tiempo de respuesta | |

Las caídas solo se simulan en los servidores con *Puede caerse* activado (se ven con
borde discontinuo).

### Reglas de conexión

| Conexión | Relación |
|---|---|
| Generador → Balanceador o Servidor | Cada generador tiene exactamente una salida |
| Varios generadores → un bloque | Permitido: las llegadas se suman |
| Balanceador → Servidores | Uno o varios, y solo Servidores |
| Servidor alimentado por un Balanceador | No puede tener otras entradas (pertenece a un solo balanceador) |
| Servidor → siguiente bloque | Exactamente una salida: Balanceador, Servidor o Salida |
| Varios bloques → Salida | Permitido |

No puede haber ciclos. Para repartir un mismo tráfico entre dos balanceadores, usad dos
generadores (con llegadas de Poisson es equivalente). Se pueden encadenar niveles (por
ejemplo, web y base de datos: plantilla *Dos niveles*).

## Archivos

| Archivo | Contenido |
|---|---|
| `app.py` | Página principal con las dos pestañas |
| `editor.py` | Pestaña de diseño: lienzo, botones y panel de propiedades |
| `resultados.py` | Pestaña de resultados: réplicas, cifras y gráficas |
| `sim.py` | Motor de simulación (SimPy), validación del diagrama y plantillas |
| `validar.py` | Comprobación del motor frente a la teoría de colas |

## Supuestos del modelo

- Al caer un servidor, la petición en curso empieza de cero.
- El balanceador no se entera de la caída hasta pasado su retardo de detección; mientras
  tanto puede seguir enviándole peticiones.
- Al detectarla, las peticiones de ese servidor se pierden o se reasignan, según el
  balanceador. Un servidor reparado vuelve a recibir trabajo al momento.
- Con *Cola central*, los servidores piden trabajo de una fila común: una caída solo
  afecta a la petición en curso.
- Si están caídos (y detectados) todos los servidores de un balanceador, las peticiones
  nuevas se pierden o esperan, según la misma opción del balanceador.
- Un servidor sin balanceador delante conserva su cola hasta que lo reparan.
- Se descarta el primer 10 % del tiempo simulado (warm-up).
- Los tiempos solo cuentan las peticiones completadas: mirad también las perdidas.
- *Comparar políticas* repite la simulación aplicando cada política a todos los
  balanceadores, con las mismas llegadas y caídas.

## Validación

Ejecutad `python validar.py` (o `uv run python validar.py`). Plantilla *Básico*
(4 servidores, 30 llegadas/s, 10 peticiones/s por servidor), 10 réplicas, sin caídas:

| Política | Media | p95 | Teoría (media) |
|---|---|---|---|
| Aleatorio | 400 ± 10 ms | 1203 ms | 400 ms |
| Round robin | 264 ± 3 ms | 786 ms | |
| Menos cargado | 168 ± 1 ms | 484 ms | |
| Cola central | 151 ± 1 ms | 410 ms | 151 ms |

Disponibilidad con caídas (300 s entre fallos, 30 s de reparación): 91,1 % simulada,
90,9 % teórica.

## Limitaciones conocidas

- El lienzo se encuadra al abrir la página. Si un bloque queda fuera de la vista, usad el
  botón de encuadrar (abajo a la izquierda del lienzo) o la rueda del ratón.
- Al soltar un bloque tras arrastrarlo, queda seleccionado: así se guarda su posición.
- A veces un bloque recién añadido no aparece en el lienzo aunque el panel lo muestre.
  Guardad el diseño en JSON, recargad la página y abridlo de nuevo.
- Ejecutad siempre con `streamlit run app.py`; con `python app.py` (o el botón ▶ de
  VS Code) no se abre la aplicación.
