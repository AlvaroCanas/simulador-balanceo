"""Motor de simulación de un diagrama de bloques.

Bloques:
- Generador: crea peticiones (llegadas de Poisson).
- Balanceador: reparte entre los servidores conectados a su salida.
- Servidor: atiende una petición a la vez (tiempo exponencial) y puede caerse.
- Salida: las peticiones terminan aquí; el tiempo de respuesta va de la
  creación a la salida.

Reglas de las caídas:
- La petición en curso pierde el trabajo hecho.
- El balanceador no se entera hasta pasado su retardo de detección y,
  mientras tanto, puede seguir enviando peticiones al servidor caído.
- Al detectarlo, las peticiones del servidor se pierden o se reasignan, según
  el balanceador. Si el servidor vuelve antes, las retoma desde cero.
- Un servidor sin balanceador delante conserva su cola hasta que lo reparan.
- Con cola central los servidores piden trabajo: una caída solo afecta a la
  petición en curso.
"""
import random
from collections import deque
from dataclasses import dataclass, field

import numpy as np
import simpy

GENERATOR, BALANCER, SERVER, SINK = "generator", "balancer", "server", "sink"
KIND_NAMES = {GENERATOR: "Generador", BALANCER: "Balanceador", SERVER: "Servidor", SINK: "Salida"}
POLICIES = ["Aleatorio", "Round robin", "Menos cargado", "Cola central"]
CENTRAL = "Cola central"
LOSE, REASSIGN = "Se pierden", "Se reasignan"
ON_FAILURE = [REASSIGN, LOSE]

DEFAULTS = {
    GENERATOR: {"rate": 30.0},
    BALANCER: {"policy": "Round robin", "detect": 2.0, "on_failure": REASSIGN},
    SERVER: {"rate": 10.0, "failures": False, "mtbf": 300.0, "mttr": 30.0},
    SINK: {},
}


# ---------------------------------------------------------------- diagrama
def links_of(design):
    out = {b: [] for b in design["blocks"]}
    inc = {b: [] for b in design["blocks"]}
    for src, dst in design["links"]:
        out[src].append(dst)
        inc[dst].append(src)
    return out, inc


def validate(design):
    """Devuelve la lista de problemas del diagrama (vacía si se puede simular)."""
    blocks = design["blocks"]
    out, inc = links_of(design)
    kind = {b: blocks[b]["kind"] for b in blocks}
    name = {b: blocks[b]["name"] for b in blocks}
    errors = []
    if not any(k == GENERATOR for k in kind.values()):
        errors.append("Falta un Generador.")
    if not any(k == SINK for k in kind.values()):
        errors.append("Falta una Salida.")
    for b in blocks:
        n, k, o, i = name[b], kind[b], out[b], inc[b]
        if k == GENERATOR:
            if len(o) != 1:
                errors.append(f"{n}: debe tener exactamente una conexión de salida.")
            elif kind[o[0]] not in (BALANCER, SERVER):
                errors.append(f"{n}: debe conectarse a un Balanceador o a un Servidor.")
        elif k == BALANCER:
            if not i:
                errors.append(f"{n}: no le llega ninguna conexión.")
            if not o:
                errors.append(f"{n}: conéctalo a uno o más servidores.")
            elif any(kind[t] != SERVER for t in o):
                errors.append(f"{n}: solo puede repartir entre Servidores.")
        elif k == SERVER:
            if not i:
                errors.append(f"{n}: no le llega ninguna conexión.")
            if len(o) != 1:
                errors.append(f"{n}: debe tener exactamente una conexión de salida.")
            if any(kind[s] == BALANCER for s in i) and len(i) > 1:
                errors.append(f"{n}: si lo alimenta un Balanceador, no puede tener otras entradas.")
        elif k == SINK and not i:
            errors.append(f"{n}: no le llega ninguna conexión.")
    if not errors and _has_cycle(out):
        errors.append("El diagrama tiene un ciclo: las peticiones darían vueltas sin fin.")
    return errors


def _has_cycle(out):
    state = {}

    def visit(b):
        state[b] = 1
        for t in out[b]:
            if state.get(t) == 1 or (t not in state and visit(t)):
                return True
        state[b] = 2
        return False

    return any(b not in state and visit(b) for b in out)


# ---------------------------------------------------------------- motor
@dataclass(eq=False)
class Request:
    created: float              # instante en que la crea el generador


class Server:
    def __init__(self, bid, block):
        self.id, self.name = bid, block["name"]
        self.rate = block["rate"]
        self.failures, self.mtbf, self.mttr = block["failures"], block["mtbf"], block["mttr"]
        self.queue = deque()        # propia, o la compartida si hay cola central
        self.next = None
        self.balancer = None
        self.current = self.job = None
        self.started = 0.0
        self.stuck = []             # petición interrumpida por una caída
        self.up, self.detected, self.epoch = True, False, 0
        self.down_since = None
        self.downtime = []
        self.busy = 0.0


class Balancer:
    def __init__(self, bid, block, policy, rng):
        self.id, self.name = bid, block["name"]
        self.policy = policy or block["policy"]
        self.detect, self.on_failure = block["detect"], block["on_failure"]
        self.servers, self.turn = [], 0
        self.central = self.policy == CENTRAL
        self.central_queue = deque()
        self.waiting = deque()      # sin ningún servidor disponible
        self.rng = rng


class Network:
    def __init__(self, design, seed=1, warmup=0.0, policy=None, sample_every=1.0):
        blocks = design["blocks"]
        out, inc = links_of(design)
        self.env = simpy.Environment()
        self.warmup = warmup
        self.arrived = self.completed = self.lost = self.inside = 0
        self.times, self.samples = [], []

        # Un generador de números aleatorios para cada fuente de azar. Así, al
        # cambiar la política, las llegadas y las caídas son las mismas.
        def stream(name):
            return random.Random(f"{seed}-{name}")

        self.rng_work = stream("trabajo")
        self.nodes, self.servers, self.balancers = {}, [], []
        order = list(blocks)
        for bid in (b for b in order if blocks[b]["kind"] == SERVER):
            server = Server(bid, blocks[bid])
            self.nodes[bid] = server
            self.servers.append(server)
        for bid in (b for b in order if blocks[b]["kind"] == BALANCER):
            bal = Balancer(bid, blocks[bid], policy, stream(f"reparto-{bid}"))
            self.nodes[bid] = bal
            self.balancers.append(bal)
        for bid in order:
            if blocks[bid]["kind"] == SINK:
                self.nodes[bid] = SINK
        for server in self.servers:
            server.next = self.nodes[out[server.id][0]]
        for bal in self.balancers:
            bal.servers = [self.nodes[t] for t in out[bal.id]]
            for server in bal.servers:
                server.balancer = bal
                if bal.central:
                    server.queue = bal.central_queue

        for bid in (b for b in order if blocks[b]["kind"] == GENERATOR):
            target = self.nodes[out[bid][0]]
            self.env.process(self._arrivals(blocks[bid]["rate"], target, stream(f"llegadas-{bid}")))
        for server in self.servers:
            self.env.process(self._failure_cycle(server, stream(f"caidas-{server.id}")))
        self.env.process(self._sampler(sample_every))

    # ---------- llegadas y rutas ----------
    def _arrivals(self, rate, target, rng):
        while True:
            yield self.env.timeout(rng.expovariate(rate))
            request = Request(self.env.now)
            self.inside += 1
            self.arrived += self._measured(request)
            self._send(request, target)

    def _send(self, request, node):
        if node is SINK:
            self.inside -= 1
            if self._measured(request):
                self.completed += 1
                self.times.append(self.env.now - request.created)
        elif isinstance(node, Balancer):
            self._dispatch(node, request)
        else:
            node.queue.append(request)
            self._start(node)

    def _dispatch(self, bal, request):
        if bal.central:
            bal.central_queue.append(request)
            for server in bal.servers:
                self._start(server)
                if not bal.central_queue:
                    break
            return
        server = self._choose(bal)
        if server is None:
            if bal.on_failure == LOSE:
                self._lose(request)
            else:
                bal.waiting.append(request)
            return
        server.queue.append(request)
        self._start(server)

    def _choose(self, bal):
        candidates = [s for s in bal.servers if not s.detected]
        if not candidates:
            return None
        if bal.policy == "Aleatorio":
            return bal.rng.choice(candidates)
        if bal.policy == "Round robin":
            while True:
                server = bal.servers[bal.turn % len(bal.servers)]
                bal.turn += 1
                if not server.detected:
                    return server
        return min(candidates, key=self.load)

    def load(self, server):
        own = 0 if server.balancer and server.balancer.central else len(server.queue)
        return own + len(server.stuck) + (server.current is not None)

    # ---------- servicio ----------
    def _start(self, server):
        if server.up and server.current is None and server.queue:
            server.current = server.queue.popleft()
            server.started = self.env.now
            server.job = self.env.process(self._serve(server, server.current))

    def _serve(self, server, request):
        try:
            yield self.env.timeout(self.rng_work.expovariate(server.rate))
        except simpy.Interrupt:
            return
        self._add_busy(server)
        server.current = server.job = None
        self._send(request, server.next)
        self._start(server)

    def _add_busy(self, server):
        server.busy += max(0.0, self.env.now - max(server.started, self.warmup))

    # ---------- caídas ----------
    def _failure_cycle(self, server, rng):
        while True:
            yield self.env.timeout(rng.expovariate(1 / server.mtbf))
            repair_time = rng.expovariate(1 / server.mttr)
            if server.failures and self._crash(server):
                yield self.env.timeout(repair_time)
                self._repair(server)

    def _crash(self, server):
        if not server.up:
            return False
        server.up = False
        server.epoch += 1
        server.down_since = self.env.now
        if server.current is not None:
            self._add_busy(server)
            server.job.interrupt()
            server.stuck.append(server.current)
            server.current = server.job = None
        if server.balancer:
            self.env.process(self._detect(server, server.epoch))
        return True

    def _detect(self, server, epoch):
        bal = server.balancer
        yield self.env.timeout(bal.detect)
        if server.up or server.epoch != epoch:
            return
        server.detected = True
        affected, server.stuck = server.stuck, []
        if not bal.central:
            affected += server.queue
            server.queue.clear()
        if bal.on_failure == LOSE:
            for request in affected:
                self._lose(request)
        elif bal.central:
            bal.central_queue.extendleft(reversed(affected))
            for other in bal.servers:
                self._start(other)
        else:
            for request in affected:
                self._dispatch(bal, request)

    def _repair(self, server):
        server.up = True
        server.detected = False
        server.downtime.append((server.down_since, self.env.now))
        server.queue.extendleft(reversed(server.stuck))
        server.stuck = []
        bal = server.balancer
        if bal:
            while bal.waiting:
                self._dispatch(bal, bal.waiting.popleft())
        self._start(server)

    # ---------- estadísticas ----------
    def _measured(self, request):
        return request.created >= self.warmup

    def _lose(self, request):
        self.inside -= 1
        self.lost += self._measured(request)

    def _sampler(self, every):
        while True:
            self.samples.append((self.env.now, self.inside, sum(s.up for s in self.servers)))
            yield self.env.timeout(every)


@dataclass
class Result:
    times: np.ndarray           # tiempos de respuesta de las completadas (s)
    arrived: int
    completed: int
    lost: int
    samples: list
    downtime: list              # (servidor, inicio, fin)
    servers: list = field(default_factory=list)   # utilización y tiempo caído

    @property
    def availability(self):
        if not self.servers:
            return 1.0
        return 1 - float(np.mean([s["down"] for s in self.servers]))


def simulate(design, horizon=2000.0, warmup=200.0, seed=1, policy=None):
    """Ejecuta una réplica. `policy` sustituye la de todos los balanceadores."""
    net = Network(design, seed=seed, warmup=warmup, policy=policy)
    net.env.run(until=horizon)
    measured = horizon - warmup
    downtime, servers = [], []
    for s in net.servers:
        intervals = s.downtime + ([(s.down_since, horizon)] if not s.up else [])
        downtime += [(s.name, a, b) for a, b in intervals]
        if s.current is not None:
            net._add_busy(s)
        down = sum(max(0.0, b - max(a, warmup)) for a, b in intervals)
        servers.append({"name": s.name, "utilization": s.busy / measured, "down": down / measured})
    return Result(np.array(net.times), net.arrived, net.completed, net.lost,
                  net.samples, downtime, servers)


# ---------------------------------------------------------------- plantillas
def new_block(kind, name, pos, **params):
    return {"kind": kind, "name": name, "pos": list(pos), **DEFAULTS[kind], **params}


def template(name):
    if name == "Vacío":
        return {"blocks": {}, "links": []}
    if name == "Dos niveles":
        b = {
            "g1": new_block(GENERATOR, "Generador 1", (0, 220), rate=20.0),
            "b1": new_block(BALANCER, "Balanceador web", (230, 220), policy="Menos cargado"),
            "s1": new_block(SERVER, "Web 1", (480, 80)),
            "s2": new_block(SERVER, "Web 2", (480, 220)),
            "s3": new_block(SERVER, "Web 3", (480, 360)),
            "b2": new_block(BALANCER, "Balanceador BD", (730, 220), policy=CENTRAL),
            "s4": new_block(SERVER, "BD 1", (980, 140), rate=15.0),
            "s5": new_block(SERVER, "BD 2", (980, 300), rate=15.0),
            "k1": new_block(SINK, "Salida", (1220, 220)),
        }
        links = [["g1", "b1"], ["b1", "s1"], ["b1", "s2"], ["b1", "s3"],
                 ["s1", "b2"], ["s2", "b2"], ["s3", "b2"],
                 ["b2", "s4"], ["b2", "s5"], ["s4", "k1"], ["s5", "k1"]]
        return {"blocks": b, "links": links}
    # Básico: el sistema del prototipo anterior
    b = {"g1": new_block(GENERATOR, "Generador 1", (0, 250)),
         "b1": new_block(BALANCER, "Balanceador 1", (240, 250))}
    for i in range(4):
        b[f"s{i + 1}"] = new_block(SERVER, f"Servidor {i + 1}", (500, 40 + 140 * i))
    b["k1"] = new_block(SINK, "Salida", (760, 250))
    links = [["g1", "b1"]] + [["b1", f"s{i}"] for i in range(1, 5)] + [[f"s{i}", "k1"] for i in range(1, 5)]
    return {"blocks": b, "links": links}


TEMPLATES = ["Básico", "Dos niveles", "Vacío"]
