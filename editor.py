"""Pestaña de diseño: diagrama de bloques que se arrastran y se conectan."""
import copy
import json
import time
import uuid

import streamlit as st
import streamlit.components.v1 as components
from streamlit_flow import streamlit_flow
from streamlit_flow.elements import StreamlitFlowEdge, StreamlitFlowNode
from streamlit_flow.state import StreamlitFlowState

from sim import (BALANCER, GENERATOR, KIND_NAMES, ON_FAILURE, POLICIES, SERVER, SINK,
                 TEMPLATES, new_block, template, validate)

STYLE = {
    GENERATOR: ("#16324a", "#4ea8de", "⟶"),
    BALANCER: ("#3d2e10", "#f0b429", "⇶"),
    SERVER: ("#163a24", "#57b36f", "▣"),
    SINK: ("#2e2e33", "#9a9aa3", "◎"),
}


# El componente solo envía el diagrama a Python al hacer clic, no al terminar de
# arrastrar. Este script, al soltar un bloque, le hace clic: queda seleccionado
# y su nueva posición llega a Python.
SEND_POSITION_ON_DROP = """
<script>
const parentDoc = window.parent.document;
function hook() {
  for (const frame of parentDoc.querySelectorAll("iframe[title*='streamlit_flow']")) {
    const doc = frame.contentDocument;
    if (!doc || doc.__sendOnDrop) continue;
    doc.__sendOnDrop = true;
    let start = null;
    doc.addEventListener("pointerdown", (e) => {
      const node = e.target.closest(".react-flow__node");
      start = node && !e.target.closest(".react-flow__handle")
        ? {node, x: e.clientX, y: e.clientY} : null;
    }, true);
    doc.addEventListener("pointerup", (e) => {
      if (start && Math.abs(e.clientX - start.x) + Math.abs(e.clientY - start.y) > 3) {
        const node = start.node;
        setTimeout(() => node.dispatchEvent(new MouseEvent("click", {bubbles: true})), 80);
      }
      start = null;
    }, true);
  }
}
hook();
setInterval(hook, 1000);
</script>
"""


def run_script(html):
    if hasattr(st, "iframe"):     # Streamlit 1.66 o posterior
        st.iframe(html, height=1)
    else:
        components.html(html, height=0)


def now_ms():
    return int(time.time() * 1000)


# ---------------------------------------------------------------- estado
def design():
    if "design" not in st.session_state:
        st.session_state["design"] = template("Básico")
    return st.session_state["design"]


def summary(block):
    k = block["kind"]
    if k == GENERATOR:
        return f"{block['rate']:g} pet/s"
    if k == BALANCER:
        return block["policy"]
    if k == SERVER:
        return f"{block['rate']:g} pet/s" + (" · caídas" if block["failures"] else "")
    return "fin"


def build_state(selected=None):
    """Construye el diagrama que se pinta a partir del diseño."""
    d = design()
    nodes = []
    for bid, b in d["blocks"].items():
        bg, border, icon = STYLE[b["kind"]]
        style = {"background": bg, "border": f"2px {'dashed' if b.get('failures') else 'solid'} {border}",
                 "borderRadius": "10px", "padding": "6px 10px", "width": "150px",
                 "color": "#f2f2f2", "fontSize": "13px",
                 "boxShadow": f"0 0 0 3px {border}55" if bid == selected else "none"}
        node_type = {GENERATOR: "input", SINK: "output"}.get(b["kind"], "default")
        nodes.append(StreamlitFlowNode(
            id=bid, pos=tuple(b["pos"]), node_type=node_type,
            data={"content": f"**{icon} {b['name']}**\n\n{summary(b)}"},
            source_position="right", target_position="left",
            selectable=True, connectable=True, deletable=True, style=style))
    edges = [StreamlitFlowEdge(f"{s}->{t}", s, t, animated=True, deletable=True,
                               marker_end={"type": "arrowclosed"},
                               style={"strokeWidth": 2})
             for s, t in d["links"]]
    return StreamlitFlowState(nodes, edges, selected_id=selected, timestamp=now_ms())


def edge_link(edge_id):
    """Conexión [origen, destino] de una flecha del lienzo, o None."""
    return st.session_state["edge_ids"].get(edge_id)


def refresh(selected=None):
    """Vuelve a pintar el lienzo desde el diseño (tras un cambio hecho en Python)."""
    d = design()
    st.session_state["version"] = st.session_state.get("version", 0) + 1
    st.session_state["flow"] = build_state(selected)
    st.session_state["edge_ids"] = {f"{s}->{t}": [s, t] for s, t in d["links"]}
    st.session_state["selected"] = selected


def sync(returned):
    """Copia al diseño lo que el usuario ha hecho en el lienzo."""
    if returned.timestamp < st.session_state["flow"].timestamp:
        return  # es anterior al último cambio hecho desde Python: se ignora
    d = design()
    ids = {n.id for n in returned.nodes}
    for bid in list(d["blocks"]):
        if bid not in ids:          # borrado con la tecla Supr
            del d["blocks"][bid]
    for n in returned.nodes:
        if n.id in d["blocks"]:
            d["blocks"][n.id]["pos"] = [n.position["x"], n.position["y"]]
    links = []
    for e in returned.edges:
        link = [e.source, e.target]
        if e.source != e.target and e.source in ids and e.target in ids and link not in links:
            links.append(link)
    d["links"] = links
    st.session_state["edge_ids"] = {e.id: [e.source, e.target] for e in returned.edges}
    if returned.selected_id != st.session_state.get("selected"):
        st.session_state["version"] = st.session_state.get("version", 0) + 1
    st.session_state["selected"] = returned.selected_id
    # No se devuelve `returned` al componente: si se le pasa, lo reenvía y provoca
    # ejecuciones de más. El lienzo ya muestra lo que ha hecho el usuario.


# ---------------------------------------------------------------- acciones
def add_block(kind):
    d = design()
    names = {b["name"] for b in d["blocks"].values()}
    n = 1
    while f"{KIND_NAMES[kind]} {n}" in names:
        n += 1
    bid = uuid.uuid4().hex[:8]
    name = f"{KIND_NAMES[kind]} {n}"
    x = {GENERATOR: 0, BALANCER: 240, SERVER: 500, SINK: 760}[kind]
    column = [b["pos"][1] for b in d["blocks"].values() if abs(b["pos"][0] - x) < 160]
    y = max(column) + 140 if column else 0
    d["blocks"][bid] = new_block(kind, name, (x, y))
    refresh(bid)


def delete_selected():
    d, sel = design(), st.session_state.get("selected")
    if sel in d["blocks"]:
        del d["blocks"][sel]
        d["links"] = [l for l in d["links"] if sel not in l]
    else:
        link = edge_link(sel)
        d["links"] = [l for l in d["links"] if l != link]
    refresh()


def load_template():
    st.session_state["design"] = template(st.session_state["template"])
    refresh()


def load_file():
    file = st.session_state.get("upload")
    if file is None:
        return
    try:
        data = json.load(file)
        assert set(data) >= {"blocks", "links"}
        for b in data["blocks"].values():
            for key, value in new_block(b["kind"], "", (0, 0)).items():
                b.setdefault(key, value)
        st.session_state["design"] = data
        refresh()
    except Exception:
        st.session_state["upload_error"] = True


def apply(bid, values):
    block = design()["blocks"][bid]
    values["name"] = values["name"].strip() or block["name"]
    block.update(values)
    refresh(bid)


# ---------------------------------------------------------------- panel
def properties(bid):
    b = design()["blocks"][bid]
    k = b["kind"]
    st.markdown(f"##### {KIND_NAMES[k]}")
    # Formulario: los cambios solo se guardan al pulsar Aplicar. La clave incluye
    # una versión para que, al cambiar de bloque, no se mezclen valores.
    version = st.session_state.get("version", 0)
    with st.form(f"form-{bid}-{version}", border=False):
        v = {"name": st.text_input("Nombre", b["name"])}
        if k == GENERATOR:
            v["rate"] = st.number_input("Llegadas (peticiones/s)", 0.1, 1000.0, float(b["rate"]), step=1.0)
        elif k == BALANCER:
            v["policy"] = st.selectbox("Política de reparto", POLICIES, POLICIES.index(b["policy"]))
            v["detect"] = st.number_input("Retardo de detección (s)", 0.0, 600.0, float(b["detect"]), step=0.5,
                                          help="Tiempo que tarda en saber que un servidor se ha caído.")
            v["on_failure"] = st.radio("Peticiones de un servidor caído", ON_FAILURE,
                                       ON_FAILURE.index(b["on_failure"]))
        elif k == SERVER:
            v["rate"] = st.number_input("Capacidad (peticiones/s)", 0.1, 1000.0, float(b["rate"]), step=1.0)
            v["failures"] = st.toggle("Puede caerse", b["failures"])
            v["mtbf"] = st.number_input("Tiempo medio entre fallos (s)", 1.0, 1e6, float(b["mtbf"]), step=10.0)
            v["mttr"] = st.number_input("Tiempo medio de reparación (s)", 0.1, 1e5, float(b["mttr"]), step=5.0)
            if b["failures"]:
                st.caption(f"Disponible el {b['mtbf'] / (b['mtbf'] + b['mttr']):.1%} del tiempo.")
            else:
                st.caption("Los tiempos de fallo solo se usan si puede caerse.")
        if st.form_submit_button("Aplicar", type="primary", width="stretch"):
            apply(bid, v)
            st.rerun()
    st.button("Eliminar bloque", on_click=delete_selected, width="stretch")


def side_panel():
    d, sel = design(), st.session_state.get("selected")
    with st.container(border=True):
        if sel in d["blocks"]:
            properties(sel)
        elif sel and edge_link(sel):
            s, t = edge_link(sel)
            st.markdown("##### Conexión")
            st.write(f"{d['blocks'][s]['name']} → {d['blocks'][t]['name']}")
            st.button("Eliminar conexión", on_click=delete_selected, width="stretch")
        else:
            st.markdown("##### Cómo se usa")
            st.markdown("- Añade bloques con los botones de arriba.\n"
                        "- **Arrástralos** para colocarlos.\n"
                        "- **Conecta** arrastrando desde el punto derecho de un bloque "
                        "al izquierdo de otro.\n"
                        "- **Haz clic** en un bloque o conexión para configurarlo o borrarlo.")
    errors = validate(d)
    if errors:
        st.warning("**Falta por arreglar**\n\n" + "\n".join(f"- {e}" for e in errors))
    else:
        st.success("El diagrama está listo para simular.")


def render():
    if "flow" not in st.session_state:
        refresh()

    cols = st.columns([1, 1, 1, 1, 0.3, 2], vertical_alignment="bottom")
    for col, kind in zip(cols, [GENERATOR, BALANCER, SERVER, SINK]):
        col.button(f"＋ {KIND_NAMES[kind]}", on_click=add_block, args=(kind,), width="stretch")
    with cols[5].popover("Plantillas y archivos", width="stretch"):
        st.selectbox("Plantilla", TEMPLATES, key="template")
        st.button("Cargar plantilla", on_click=load_template,
                  help="Sustituye el diagrama actual.")
        st.divider()
        st.download_button("Descargar diseño (JSON)", json.dumps(design(), indent=2, ensure_ascii=False),
                           "diseño.json", "application/json")
        st.file_uploader("Abrir diseño", type="json", key="upload", on_change=load_file)
        if st.session_state.pop("upload_error", False):
            st.error("El archivo no es un diseño válido.")

    canvas, panel = st.columns([3, 1])
    with canvas:
        returned = streamlit_flow("editor", st.session_state["flow"], height=560, fit_view=True,
                                  allow_new_edges=True, animate_new_edges=True,
                                  get_node_on_click=True, get_edge_on_click=True,
                                  show_minimap=False, hide_watermark=True, min_zoom=0.3)
        sync(returned)
        run_script(SEND_POSITION_ON_DROP)
    with panel:
        side_panel()
    return copy.deepcopy(design())
