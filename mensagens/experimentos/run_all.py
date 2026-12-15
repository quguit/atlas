"""Roda os experimentos E1 a E6 do artigo e gera gráficos e tabelas.

Pré-requisito: o protótipo no ar (cd prototipo && docker compose up -d --build)
e as dependências instaladas (pip install -r experimentos/requirements.txt).

Uso (a partir da pasta mensagens/):
    python experimentos/run_all.py --profile mini   # perfil mínimo (~30 min)
    python experimentos/run_all.py                  # perfil rápido (~1 h)
    python experimentos/run_all.py --only E1,E3     # só alguns experimentos
    python experimentos/run_all.py --profile full   # mais longo e mais repetições
"""
from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import json
import platform
import subprocess
import sys
import time
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent))
import crypto_bench  # noqa: E402
from loadgen import RunConfig, UserPool, run  # noqa: E402

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent / "prototipo"          # pasta do docker-compose.yml
PROJECT = "atlas-mensagens"

PROFILES = {
    #            aquecimento, medição, repetições (carga / falhas)
    "mini":  {"warmup": 5,  "duration": 25, "reps": 2, "fault_reps": 3, "db_reps": 2},
    "quick": {"warmup": 10, "duration": 40, "reps": 3, "fault_reps": 5, "db_reps": 3},
    "full":  {"warmup": 20, "duration": 90, "reps": 5, "fault_reps": 10, "db_reps": 5},
}


# ---------------------------------------------------------------------------
# Docker
# ---------------------------------------------------------------------------
def sh(args: list[str], env: dict | None = None, check: bool = True) -> str:
    import os
    full_env = {**os.environ, **(env or {})}
    r = subprocess.run(args, cwd=ROOT, env=full_env, capture_output=True, text=True)
    if check and r.returncode != 0:
        raise RuntimeError(f"{' '.join(args)}\n{r.stdout}\n{r.stderr}")
    return r.stdout


def compose(*args: str, env: dict | None = None, check: bool = True) -> str:
    return sh(["docker", "compose", *args], env=env, check=check)


def log(msg: str) -> None:
    print(f"[{dt.datetime.now():%H:%M:%S}] {msg}", flush=True)


async def wait_gateways(url: str, n: int, consistency: str | None = None,
                        timeout: float = 180) -> None:
    deadline = time.time() + timeout
    async with httpx.AsyncClient(timeout=3) as c:
        while time.time() < deadline:
            seen = set()
            ok = True
            for _ in range(4 * n + 4):
                try:
                    r = await c.get(f"{url}/api/health")
                    if r.status_code == 200:
                        d = r.json()
                        if consistency and d["consistency"] != consistency:
                            ok = False
                        seen.add(d["gateway"])
                except Exception:  # noqa: BLE001
                    ok = False
            if ok and len(seen) == n:
                return
            await asyncio.sleep(2)
    raise RuntimeError(f"gateways não ficaram prontos (esperado {n})")


async def scale_gateways(url: str, n: int, consistency: str = "QUORUM",
                         recreate: bool = False) -> None:
    args = ["up", "-d", "--no-deps", "--no-build", "--scale", f"gateway={n}"]
    if recreate:
        args.append("--force-recreate")
    compose(*args, "gateway", env={"CONSISTENCY": consistency})
    await asyncio.sleep(3)
    await wait_gateways(url, n, consistency, timeout=300)


async def wait_cassandra(n_up: int = 3, timeout: float = 400) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        out = compose("exec", "-T", "cassandra1", "nodetool", "status", check=False)
        if sum(1 for line in out.splitlines() if line.startswith("UN")) >= n_up:
            return
        await asyncio.sleep(5)
    raise RuntimeError("Cassandra não voltou com todos os nós")


def gateway_container(k: int) -> str:
    return f"{PROJECT}-gateway-{k}"


# ---------------------------------------------------------------------------
# Experimentos
# ---------------------------------------------------------------------------
async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://localhost:8080")
    ap.add_argument("--profile", choices=PROFILES, default="quick")
    ap.add_argument("--only", default="E1,E2,E3,E4,E5,E6")
    ap.add_argument("--out", default=None)
    args = ap.parse_args()
    P = PROFILES[args.profile]
    only = {x.strip().upper() for x in args.only.split(",")}
    out = Path(args.out or HERE / "resultados" / dt.datetime.now().strftime("%Y%m%d-%H%M%S"))
    raw = out / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    url = args.url

    # ambiente
    env_info = {
        "python": sys.version, "platform": platform.platform(), "machine": platform.machine(),
        "processor": platform.processor(), "profile": args.profile, "params": P,
        "started": dt.datetime.now().isoformat(),
        "docker": sh(["docker", "version", "--format", "{{.Server.Version}}"], check=False).strip(),
        "docker_info": sh(["docker", "info", "--format",
                           "CPUs={{.NCPU}} Mem={{.MemTotal}} OS={{.OperatingSystem}}"],
                          check=False).strip(),
        "images": compose("images", check=False),
    }
    (out / "environment.json").write_text(json.dumps(env_info, indent=2))
    log(f"resultados em {out}")

    log("aguardando o Cassandra (3 nós) e os gateways ficarem prontos...")
    await wait_cassandra(timeout=900)
    compose("up", "-d", "--no-build", env={"CONSISTENCY": "QUORUM"})   # religa o que tiver caído
    await wait_gateways(url, 3, "QUORUM", timeout=600)

    pool = UserPool(url, 200)
    log("criando 200 usuários de carga e suas conversas...")
    await pool.setup()

    async def do(cfg: RunConfig) -> None:
        log(f"{cfg.label} rep {cfg.rep} ({cfg.n_users} usuários)")
        a = await run(pool, cfg, raw)
        log(f"   confirmadas={a['acked']} perdidas={a['lost_durable']} "
            f"não_entregues={a['not_delivered']} dup_push={a['duplicate_pushes']} "
            f"dup_gravadas={a['duplicate_stored']}")

    base = dict(warmup=P["warmup"], duration=P["duration"])

    try:
        # E1 - latência sob carga
        if "E1" in only:
            for n in (10, 50, 100, 200):
                for r in range(P["reps"]):
                    await do(RunConfig(f"E1_n{n}", r, n, rate=1.0, **base))

        # E2 - escalabilidade horizontal (laço fechado)
        if "E2" in only:
            for g in (1, 2, 3):
                await scale_gateways(url, g)
                for r in range(P["reps"]):
                    await do(RunConfig(f"E2_g{g}", r, 60, closed_loop=True, **base))
            await scale_gateways(url, 3)

        # E3 - queda de um gateway (kill) no meio da carga
        if "E3" in only:
            for r in range(P["fault_reps"]):
                victim = gateway_container(r % 3 + 1)

                async def kill(v=victim):
                    await asyncio.to_thread(sh, ["docker", "kill", v], None, False)

                await do(RunConfig("E3_gateway", r, 50, rate=1.0, fault=kill,
                                   fault_at=P["warmup"] + P["duration"] / 2, **base))
                sh(["docker", "start", victim], check=False)
                await wait_gateways(url, 3)

        # E4 - nós do Cassandra fora durante toda a medição
        if "E4" in only:
            scenarios = {"E4_0nos": [], "E4_1no": ["cassandra3"],
                         "E4_2nos": ["cassandra2", "cassandra3"]}
            for label, nodes in scenarios.items():
                for r in range(P["db_reps"]):
                    for node in nodes:
                        compose("stop", "-t", "30", node, check=False)
                    if nodes:
                        await asyncio.sleep(10)
                    await do(RunConfig(label, r, 50, rate=1.0, **base))
                    for node in nodes:
                        compose("start", node, check=False)
                    if nodes:
                        log("   aguardando o Cassandra voltar com 3 nós...")
                        await wait_cassandra()
                        await asyncio.sleep(10)

        # E5 - custo da consistência
        if "E5" in only:
            for cl in ("ONE", "QUORUM", "ALL"):
                await scale_gateways(url, 3, consistency=cl, recreate=True)
                for r in range(P["reps"]):
                    await do(RunConfig(f"E5_{cl}", r, 50, rate=1.0, **base))
            await scale_gateways(url, 3, consistency="QUORUM", recreate=True)

        # E6 - custo da criptografia no cliente
        if "E6" in only:
            log("E6 microbenchmark de criptografia")
            (out / "e6_crypto.json").write_text(json.dumps(crypto_bench.run(), indent=2))
    finally:
        await pool.close()

    log("gerando gráficos e tabelas...")
    import analyze
    analyze.main(out)
    log(f"pronto: {out}")


if __name__ == "__main__":
    asyncio.run(main())
