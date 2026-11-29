"""Pestaña de resultados: pocas cifras, una comparación y la evolución con caídas."""
import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from plotly.subplots import make_subplots
from scipy import stats

from sim import BALANCER, POLICIES, simulate, validate

MINE = "Tu diseño"
BLUE, LIGHT, RED = "#1f6fb2", "#8ecae6", "#d62828"


def mean_ci(values):
    """Media entre réplicas y semiamplitud del intervalo de confianza al 95 %."""
    v = np.asarray(values, float)
    v = v[~np.isnan(v)]
    if len(v) < 2:
        return (v[0] if len(v) else np.nan), np.nan
    return v.mean(), stats.t.ppf(0.975, len(v) - 1) * v.std(ddof=1) / np.sqrt(len(v))


def summarize(r):
    t = 1000 * r.times
    return {"mean": t.mean() if len(t) else np.nan,
            "p95": np.percentile(t, 95) if len(t) else np.nan,
            "lost": 100 * r.lost / max(r.arrived, 1),
            "availability": 100 * r.availability}


def run(design, cfg, bar):
    variants = [MINE] + (POLICIES if cfg["compare"] else [])
    out = {"design": design, "cfg": cfg, "rows": {}, "first": None, "servers": []}
    total, done = len(variants) * cfg["reps"], 0
    for variant in variants:
        rows = []
        for seed in range(cfg["reps"]):
            bar.progress(done / total, f"{variant}: réplica {seed + 1} de {cfg['reps']}")
            r = simulate(design, cfg["horizon"], cfg["warmup"], seed,
                         None if variant == MINE else variant)
            rows.append(summarize(r))
            if variant == MINE:
                out["servers"].append(r.servers)
                if seed == 0:
                    out["first"] = (r.samples, r.downtime)
            done += 1
        out["rows"][variant] = pd.DataFrame(rows)
    bar.empty()
    return out


def comparison_chart(res):
    names, means, p95s = [], [], []
    for variant, df in res["rows"].items():
        names.append(variant)
        means.append(mean_ci(df["mean"]))
        p95s.append(mean_ci(df["p95"]))
    fig = go.Figure()
    for label, values, color in [("Media", means, LIGHT), ("p95", p95s, BLUE)]:
        y = [m for m, _ in values]
        h = [0 if np.isnan(x) else x for _, x in values]
        fig.add_bar(x=names, y=y, name=label, marker_color=color,
                    error_y=dict(type="data", symmetric=False, array=h,
                                 arrayminus=np.minimum(h, y)))
    fig.update_layout(barmode="group", height=360, margin=dict(t=10, b=10),
                      yaxis_title="Tiempo de respuesta (ms)",
                      legend=dict(orientation="h", y=1.12))
    return fig


def timeline(res):
    samples, downtime = res["first"]
    t, inside, _ = zip(*samples)
    rows = 2 if downtime else 1
    fig = make_subplots(rows=rows, cols=1, shared_xaxes=True, vertical_spacing=0.08,
                        row_heights=[0.7, 0.3] if downtime else [1.0])
    fig.add_scatter(x=t, y=inside, mode="lines", line=dict(color=BLUE, width=1.3),
                    name="Peticiones en el sistema", row=1, col=1)
    if downtime:
        names = [s["name"] for s in res["servers"][0]]
        fig.add_bar(orientation="h", y=[n for n, _, _ in downtime],
                    base=[a for _, a, _ in downtime], x=[b - a for _, a, b in downtime],
                    marker_color=RED, name="Servidor caído",
                    customdata=[(a, b) for _, a, b in downtime],
                    hovertemplate="%{y}: de %{customdata[0]:.0f} s a %{customdata[1]:.0f} s<extra></extra>",
                    row=2, col=1)
        fig.update_yaxes(categoryorder="array", categoryarray=names[::-1], row=2, col=1)
    warmup = res["cfg"]["warmup"]
    if warmup:
        fig.add_vrect(x0=0, x1=warmup, fillcolor="gray", opacity=0.15, line_width=0)
    fig.update_yaxes(title_text="Peticiones", rangemode="tozero", row=1, col=1)
    fig.update_xaxes(title_text="Tiempo simulado (s)", row=rows, col=1)
    fig.update_layout(height=440 if downtime else 320, margin=dict(t=10, b=10),
                      showlegend=False)
    return fig


def render(design):
    errors = validate(design)
    has_balancer = any(b["kind"] == BALANCER for b in design["blocks"].values())

    a, b, c = st.columns([2, 2, 1], vertical_alignment="bottom")
    reps = a.slider("Réplicas", 2, 30, 5,
                    help="Cuántas veces se repite la simulación con números aleatorios distintos.")
    horizon = b.select_slider("Tiempo simulado por réplica (s)",
                              [500, 1000, 2000, 5000, 10000, 20000], 2000)
    compare = c.toggle("Comparar políticas", value=has_balancer, disabled=not has_balancer,
                       help="Repite la simulación aplicando cada política a todos los balanceadores.")
    cfg = {"reps": reps, "horizon": float(horizon), "warmup": horizon / 10,
           "compare": compare and has_balancer}

    if errors:
        st.warning("Arregla el diagrama en la pestaña **Diseño** antes de simular.")
        return
    if st.button("Simular", type="primary"):
        st.session_state["results"] = run(design, cfg, st.progress(0.0))

    res = st.session_state.get("results")
    if not res:
        st.info("Pulsa **Simular** para ver cómo se comporta tu diseño.")
        return
    if (res["design"], res["cfg"]) != (design, cfg):
        st.warning("Has cambiado el diseño o los ajustes: pulsa **Simular** para actualizar.")

    mine = res["rows"][MINE]
    mean, mean_h = mean_ci(mine["mean"])
    p95, p95_h = mean_ci(mine["p95"])
    m = st.columns(4)
    m[0].metric("Tiempo medio", f"{mean:.0f} ± {mean_h:.0f} ms",
                help="Desde que se crea la petición hasta que llega a la salida.")
    m[1].metric("p95", f"{p95:.0f} ± {p95_h:.0f} ms",
                help="El 95 % de las peticiones tarda esto o menos.")
    m[2].metric("Perdidas", f"{mine['lost'].mean():.2f} %")
    m[3].metric("Disponibilidad", f"{mine['availability'].mean():.1f} %",
                help="Fracción del tiempo que los servidores están funcionando.")
    st.caption("± : intervalo de confianza al 95 % entre réplicas. "
               f"Se descartan los primeros {res['cfg']['warmup']:.0f} s (warm-up).")

    if len(res["rows"]) > 1:
        st.subheader("Comparación de políticas")
        st.plotly_chart(comparison_chart(res), key="compare")

    left, right = st.columns([3, 1])
    with left:
        st.subheader("Evolución (primera réplica)")
        st.plotly_chart(timeline(res), key="timeline")
    with right:
        st.subheader("Servidores")
        names = [s["name"] for s in res["servers"][0]]
        util = np.mean([[s["utilization"] for s in rep] for rep in res["servers"]], axis=0)
        down = np.mean([[s["down"] for s in rep] for rep in res["servers"]], axis=0)
        table = pd.DataFrame({"Servidor": names, "Ocupado": util, "Caído": down})
        st.dataframe(table, hide_index=True, width="stretch",
                     column_config={
                         "Ocupado": st.column_config.ProgressColumn(format="percent", min_value=0, max_value=1),
                         "Caído": st.column_config.NumberColumn(format="percent")})
