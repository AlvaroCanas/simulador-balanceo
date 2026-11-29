"""Validación con la plantilla básica (4 servidores, 30 llegadas/s, 10 pet/s por servidor)."""
import numpy as np

from resultados import mean_ci, summarize
from sim import BALANCER, POLICIES, SERVER, simulate, template

REPS = 10
for title, failures in [("Sin caídas (teoría: aleatorio 400 ms, cola central 151 ms)", False),
                        ("Con caídas: MTBF 300 s, reparación 30 s, detección 2 s", True)]:
    print(f"\n{title}")
    design = template("Básico")
    for b in design["blocks"].values():
        if b["kind"] == SERVER:
            b["failures"] = failures
    for policy in POLICIES:
        runs = [summarize(simulate(design, seed=s, policy=policy)) for s in range(REPS)]
        mean, half = mean_ci([r["mean"] for r in runs])
        print(f"{policy:14s} media {mean:7.1f} ± {half:6.1f} ms   p95 {np.mean([r['p95'] for r in runs]):6.0f} ms")

design = template("Básico")
for b in design["blocks"].values():
    if b["kind"] == SERVER:
        b["failures"] = True
up = [simulate(design, horizon=20000, seed=s).availability for s in range(5)]
print(f"\nDisponibilidad simulada {np.mean(up):.1%} | teórica {300 / 330:.1%}")
