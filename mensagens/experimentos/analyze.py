"""Agrega os resultados brutos e gera gráficos (PDF) e tabelas (LaTeX).

Uso isolado:  python experimentos/analyze.py experimentos/resultados/<pasta>
"""
from __future__ import annotations

import csv
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

# t de Student (bicaudal, 95%) para n-1 graus de liberdade
_T95 = {1: 12.706, 2: 4.303, 3: 3.182, 4: 2.776, 5: 2.571, 6: 2.447, 7: 2.365,
        8: 2.306, 9: 2.262, 10: 2.228, 15: 2.131, 20: 2.086, 30: 2.042}


def ci95(values: list[float]) -> tuple[float, float]:
    v = np.asarray([x for x in values if x == x], dtype=float)
    if len(v) == 0:
        return float("nan"), float("nan")
    if len(v) == 1:
        return float(v[0]), 0.0
    t = _T95.get(len(v) - 1, 1.96)
    return float(v.mean()), float(t * v.std(ddof=1) / np.sqrt(len(v)))


def read_csv(path: Path) -> list[dict]:
    with path.open() as f:
        return list(csv.DictReader(f))


def pct(a, q) -> float:
    return float(np.percentile(a, q)) if len(a) else float("nan")


# ---------------------------------------------------------------------------
def run_metrics(raw: Path, stem: str) -> dict:
    audit = json.loads((raw / f"{stem}_audit.json").read_text())
    cfg = audit["config"]
    w0, w1 = cfg["warmup"], cfg["warmup"] + cfg["duration"]
    sends = [r for r in read_csv(raw / f"{stem}_sends.csv") if w0 <= float(r["t"]) <= w1]
    recvs = read_csv(raw / f"{stem}_recvs.csv")
    events = read_csv(raw / f"{stem}_events.csv")

    ok = [r for r in sends if r["status"] == "ok"]
    ack = np.array([float(r["ack_ms"]) for r in ok])
    push = np.array([float(r["e2e_ms"]) for r in recvs
                     if r["via"] == "push" and w0 <= float(r["t"]) <= w1])

    # recuperação: de cada desconexão até a reconexão seguinte do mesmo cliente
    fault_t = next((float(e["t"]) for e in events if e["event"] == "fault"), None)
    last_down: dict[str, float] = {}
    recovery = []
    for e in sorted(events, key=lambda e: float(e["t"])):
        if e["event"] == "disconnected":
            last_down[e["client"]] = float(e["t"])
        elif e["event"] == "connected" and e["client"] in last_down:
            recovery.append(float(e["t"]) - last_down.pop(e["client"]))
    recovery_from_fault = []
    if fault_t is not None:
        reconnected = defaultdict(list)
        for e in events:
            if e["event"] == "connected" and float(e["t"]) > fault_t:
                reconnected[e["client"]].append(float(e["t"]))
        recovery_from_fault = [min(v) - fault_t for v in reconnected.values()]

    return {
        "label": audit["label"], "rep": audit["rep"], "n_users": audit["n_users"],
        "sends": len(sends), "ok": len(ok),
        "error_pct": 100.0 * (len(sends) - len(ok)) / len(sends) if sends else float("nan"),
        "throughput": len(ok) / cfg["duration"],
        "ack_p50": pct(ack, 50), "ack_p95": pct(ack, 95),
        "e2e_p50": pct(push, 50), "e2e_p95": pct(push, 95), "e2e_p99": pct(push, 99),
        "e2e_mean": float(push.mean()) if len(push) else float("nan"),
        "clients_disconnected": len(recovery),
        "recovery_mean_s": float(np.mean(recovery)) if recovery else float("nan"),
        "recovery_max_s": float(np.max(recovery)) if recovery else float("nan"),
        "recovery_from_fault_max_s": (float(np.max(recovery_from_fault))
                                      if recovery_from_fault else float("nan")),
        "lost_durable": audit["lost_durable"], "not_delivered": audit["not_delivered"],
        "duplicate_pushes": audit["duplicate_pushes"],
        "duplicate_stored": audit["duplicate_stored"], "acked": audit["acked"],
    }


def aggregate(runs: list[dict]) -> dict[str, dict]:
    by = defaultdict(list)
    for r in runs:
        by[r["label"]].append(r)
    agg = {}
    keys = [k for k in runs[0] if k not in ("label", "rep")]
    for label, rs in by.items():
        a = {"reps": len(rs)}
        for k in keys:
            vals = [float(r[k]) for r in rs]
            m, h = ci95(vals)
            a[k], a[k + "_ci"] = m, h
            ok = [v for v in vals if v == v]
            a[k + "_min"] = min(ok) if ok else float("nan")
            a[k + "_max"] = max(ok) if ok else float("nan")
        a["lost_total"] = sum(r["lost_durable"] for r in rs)
        a["not_delivered_total"] = sum(r["not_delivered"] for r in rs)
        a["dup_push_total"] = sum(r["duplicate_pushes"] for r in rs)
        a["dup_stored_total"] = sum(r["duplicate_stored"] for r in rs)
        a["acked_total"] = sum(r["acked"] for r in rs)
        agg[label] = a
    return agg


# ---------------------------------------------------------------------------
def f(x, nd=1) -> str:
    return "--" if x != x else f"{x:.{nd}f}".replace(".", ",")


def pm(a: dict, k: str, nd=1) -> str:
    """Média e, entre colchetes, menor e maior valor entre as repetições."""
    if a["reps"] < 2:
        return f(a[k], nd)
    return f"{f(a[k], nd)} [{f(a[k + '_min'], nd)}; {f(a[k + '_max'], nd)}]"


def yerr(rows, k):
    """Barras de erro do menor ao maior valor entre repetições."""
    return [[a[k] - a[k + "_min"] for a in rows], [a[k + "_max"] - a[k] for a in rows]]


def write_tables(agg: dict, out: Path, e6: dict | None) -> None:
    out.mkdir(parents=True, exist_ok=True)

    rows = [(int(re.search(r"n(\d+)", l).group(1)), a) for l, a in agg.items()
            if l.startswith("E1_")]
    if rows:
        body = "\n".join(
            f"{n} & {pm(a,'e2e_p50')} & {pm(a,'e2e_p95')} & {pm(a,'e2e_p99')} & "
            f"{pm(a,'ack_p95')} & {f(a['error_pct'],2)} \\\\"
            for n, a in sorted(rows))
        (out / "e1_latencia.tex").write_text(
            "\\begin{tabular}{@{}rccccr@{}}\n\\toprule\n"
            "Usuários & p50 (ms) & p95 (ms) & p99 (ms) & Confirmação p95 (ms) & Erros (\\%) \\\\\n"
            "\\midrule\n" + body + "\n\\bottomrule\n\\end{tabular}\n")

    rows = [(int(l[-1]), a) for l, a in agg.items() if l.startswith("E2_g")]
    if rows:
        body = "\n".join(f"{g} & {pm(a,'throughput',0)} & {pm(a,'ack_p50')} & {pm(a,'ack_p95')} \\\\"
                         for g, a in sorted(rows))
        (out / "e2_vazao.tex").write_text(
            "\\begin{tabular}{@{}rccc@{}}\n\\toprule\n"
            "Gateways & Vazão (msg/s) & Confirmação p50 (ms) & Confirmação p95 (ms) \\\\\n"
            "\\midrule\n" + body + "\n\\bottomrule\n\\end{tabular}\n")

    lines = []
    names = {"E3_gateway": "1 gateway (\\textit{kill})", "E4_0nos": "Nenhuma (referência)",
             "E4_1no": "1 nó do Cassandra", "E4_2nos": "2 nós do Cassandra"}
    for label in ("E4_0nos", "E3_gateway", "E4_1no", "E4_2nos"):
        if label in agg:
            a = agg[label]
            rec = f(a["recovery_mean_s"], 2) if a["clients_disconnected"] > 0 else "--"
            lines.append(
                f"{names[label]} & {f(a['error_pct'],2)} & {f(a['e2e_p95'])} & {rec} & "
                f"{a['lost_total']}/{a['acked_total']} & {a['not_delivered_total']} & "
                f"{a['dup_stored_total']} \\\\")
    if lines:
        (out / "e3_e4_falhas.tex").write_text(
            "\\begin{tabular}{@{}lrrrrrr@{}}\n\\toprule\n"
            "Falha & Erros (\\%) & p95 (ms) & Reconexão (s) & Perdidas & Não entregues & Dupl. gravadas \\\\\n"
            "\\midrule\n" + "\n".join(lines) + "\n\\bottomrule\n\\end{tabular}\n")

    rows = [(l.split("_")[1], a) for l, a in agg.items() if l.startswith("E5_")]
    order = {"ONE": 0, "QUORUM": 1, "ALL": 2}
    if rows:
        body = "\n".join(
            f"{cl} & {pm(a,'ack_p50')} & {pm(a,'ack_p95')} & {pm(a,'e2e_p50')} & {pm(a,'e2e_p95')} \\\\"
            for cl, a in sorted(rows, key=lambda x: order.get(x[0], 9)))
        (out / "e5_consistencia.tex").write_text(
            "\\begin{tabular}{@{}lcccc@{}}\n\\toprule\n"
            "Nível & Confirmação p50 & Confirmação p95 & Ponta a ponta p50 & Ponta a ponta p95 \\\\\n"
            "\\midrule\n" + body + "\n\\bottomrule\n\\end{tabular}\n")

    if e6:
        nm = {"box_encrypt": "\\texttt{crypto\\_box} (cifrar)",
              "box_decrypt": "\\texttt{crypto\\_box} (decifrar)",
              "secretbox_encrypt": "\\texttt{crypto\\_secretbox} (cifrar)",
              "secretbox_decrypt": "\\texttt{crypto\\_secretbox} (decifrar)",
              "box_new_shared_key": "Derivar chave compartilhada (X25519)"}
        body = "\n".join(f"{nm[k]} & {f(e6[k]['us_mean'])} $\\pm$ {f(e6[k]['us_stdev'])} \\\\"
                         for k in nm if k in e6)
        (out / "e6_cripto.tex").write_text(
            "\\begin{tabular}{@{}lr@{}}\n\\toprule\n"
            f"Operação ({e6['message_bytes']} bytes) & Tempo ($\\mu$s) \\\\\n"
            "\\midrule\n" + body + "\n\\bottomrule\n\\end{tabular}\n")


def write_figures(agg: dict, raw: Path, out: Path) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams.update({"font.size": 10, "font.family": "serif", "figure.dpi": 150})
    out.mkdir(parents=True, exist_ok=True)

    rows = sorted((int(re.search(r"n(\d+)", l).group(1)), a) for l, a in agg.items()
                  if l.startswith("E1_"))
    if rows:
        fig, ax = plt.subplots(figsize=(5, 3))
        xs = [n for n, _ in rows]
        for k, mk, ls in (("e2e_p50", "o", "-"), ("e2e_p95", "s", "--"), ("e2e_p99", "^", ":")):
            ax.errorbar(xs, [a[k] for _, a in rows], yerr=yerr([a for _, a in rows], k),
                        marker=mk, linestyle=ls, color="black", capsize=3,
                        label=k.split("_")[1])
        ax.set_xlabel("Usuários simultâneos (1 msg/s cada)")
        ax.set_ylabel("Latência ponta a ponta (ms)")
        ax.set_xticks(xs)
        ax.grid(alpha=.3)
        ax.legend(frameon=False)
        fig.tight_layout()
        fig.savefig(out / "e1_latencia.pdf")
        plt.close(fig)

    rows = sorted((int(l[-1]), a) for l, a in agg.items() if l.startswith("E2_g"))
    if rows:
        fig, ax = plt.subplots(figsize=(4, 3))
        ax.bar([str(g) for g, _ in rows], [a["throughput"] for _, a in rows],
               yerr=yerr([a for _, a in rows], "throughput"), color="0.6", edgecolor="black",
               capsize=4)
        ax.set_xlabel("Gateways")
        ax.set_ylabel("Vazão (mensagens/s)")
        ax.grid(axis="y", alpha=.3)
        fig.tight_layout()
        fig.savefig(out / "e2_vazao.pdf")
        plt.close(fig)

    order = ["ONE", "QUORUM", "ALL"]
    rows = {l.split("_")[1]: a for l, a in agg.items() if l.startswith("E5_")}
    if rows:
        cls = [c for c in order if c in rows]
        x = np.arange(len(cls))
        fig, ax = plt.subplots(figsize=(4.5, 3))
        for j, (k, hatch, name) in enumerate((("ack_p50", "", "confirmação p50"),
                                              ("ack_p95", "//", "confirmação p95"))):
            ax.bar(x + (j - .5) * .38, [rows[c][k] for c in cls], .38,
                   yerr=yerr([rows[c] for c in cls], k), color="0.75" if j == 0 else "0.45",
                   edgecolor="black", hatch=hatch, capsize=3, label=name)
        ax.set_xticks(x, cls)
        ax.set_ylabel("Latência (ms)")
        ax.set_xlabel("Nível de consistência")
        ax.grid(axis="y", alpha=.3)
        ax.legend(frameon=False)
        fig.tight_layout()
        fig.savefig(out / "e5_consistencia.pdf")
        plt.close(fig)

    stem = "E3_gateway_r0"
    if (raw / f"{stem}_sends.csv").exists():
        sends = read_csv(raw / f"{stem}_sends.csv")
        recvs = read_csv(raw / f"{stem}_recvs.csv")
        events = read_csv(raw / f"{stem}_events.csv")
        fault_t = next((float(e["t"]) for e in events if e["event"] == "fault"), None)
        tmax = int(max(float(r["t"]) for r in sends)) + 1
        bins = np.arange(0, tmax + 1)
        push = np.histogram([float(r["t"]) for r in recvs if r["via"] == "push"], bins)[0]
        sync = np.histogram([float(r["t"]) for r in recvs if r["via"] == "sync"], bins)[0]
        disc = np.histogram([float(e["t"]) for e in events if e["event"] == "disconnected"], bins)[0]
        fig, ax = plt.subplots(figsize=(5.5, 3))
        ax.plot(bins[:-1], push, color="black", label="entregues (push)")
        ax.bar(bins[:-1], sync, color="0.6", label="recuperadas (cursor)")
        ax.bar(bins[:-1], disc, color="0.2", width=.4, label="desconexões")
        if fault_t is not None:
            ax.axvline(fault_t, color="black", linestyle="--", linewidth=1)
            ax.text(fault_t + .5, ax.get_ylim()[1] * .9, "kill", fontsize=9)
        ax.set_xlabel("Tempo (s)")
        ax.set_ylabel("Eventos por segundo")
        ax.legend(frameon=False, fontsize=8, loc="lower left")
        ax.grid(alpha=.3)
        fig.tight_layout()
        fig.savefig(out / "e3_linha_do_tempo.pdf")
        plt.close(fig)


def write_summary(agg: dict, out: Path, e6: dict | None) -> None:
    lines = ["# Resumo dos experimentos", ""]
    cols = ["reps", "n_users", "throughput", "error_pct", "ack_p50", "ack_p95", "e2e_p50",
            "e2e_p95", "e2e_p99", "recovery_mean_s", "recovery_max_s", "lost_total",
            "not_delivered_total", "dup_push_total", "dup_stored_total", "acked_total"]
    lines.append("| rótulo | " + " | ".join(cols) + " |")
    lines.append("|---" * (len(cols) + 1) + "|")
    for label in sorted(agg):
        a = agg[label]
        lines.append(f"| {label} | " + " | ".join(
            f"{a[c]:.2f}" if isinstance(a[c], float) else str(a[c]) for c in cols) + " |")
    if e6:
        lines += ["", "## E6 (µs por operação)", ""]
        for k, v in e6.items():
            if isinstance(v, dict):
                lines.append(f"- {k}: {v['us_mean']:.2f} ± {v['us_stdev']:.2f}")
    (out / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main(results_dir: Path) -> None:
    results_dir = Path(results_dir)
    raw = results_dir / "raw"
    stems = sorted(p.name[: -len("_audit.json")] for p in raw.glob("*_audit.json"))
    runs = [run_metrics(raw, s) for s in stems]
    (results_dir / "runs.json").write_text(json.dumps(runs, indent=2))
    e6p = results_dir / "e6_crypto.json"
    e6 = json.loads(e6p.read_text()) if e6p.exists() else None
    agg = aggregate(runs) if runs else {}
    (results_dir / "summary.json").write_text(json.dumps(agg, indent=2))
    write_tables(agg, results_dir / "tabelas", e6)
    write_figures(agg, raw, results_dir / "figuras")
    write_summary(agg, results_dir, e6)
    print((results_dir / "summary.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
