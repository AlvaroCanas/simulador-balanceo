"""Simulador de balanceo de carga. Ejecutar con: streamlit run app.py"""
import streamlit as st

import editor
import resultados

st.set_page_config(page_title="Simulador de balanceo de carga", page_icon="🖧", layout="wide")
st.title("Simulador de balanceo de carga")
st.caption("Diseña el sistema arrastrando bloques y simula qué pasa cuando se caen servidores.")

design_tab, results_tab = st.tabs(["Diseño", "Resultados"])
with design_tab:
    design = editor.render()
with results_tab:
    resultados.render(design)
