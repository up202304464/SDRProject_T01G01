"""Week 08 - Descodificador Python (week07) vs GNU Radio em sinal real do Pluto.

Precisa de uma corrida do week_08_pluto_rx com os blocos "vetores" (File Sink) e
"WiFi Frame Index Logger" ATIVOS. Reutiliza process_recording() de week07/scripts/payload_decoder.py.

Uso (a partir de week08/scripts/):
  python3 valida_pluto_py_vs_gr.py --tags hotspot_vet
"""
import argparse
import csv
import os
import sys

import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

AQUI = os.path.dirname(os.path.abspath(__file__))
BASE = os.path.abspath(os.path.join(AQUI, "..", ".."))
sys.path.insert(0, os.path.join(BASE, "week07", "scripts"))
import payload_decoder as pd  # noqa: E402

W8 = os.path.join(BASE, "week08")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--tags", nargs="+", required=True)
    ap.add_argument("--tol-hz", type=float, default=0.06)
    args = ap.parse_args()
    res = []
    for tag in args.tags:
        st = pd.process_recording(
            tag,
            f"{W8}/data/vetores_pluto_{tag}.bin",
            f"{W8}/notes/inicios_pluto_{tag}.csv",
            f"{W8}/notes/telemetria_pluto_{tag}.csv",
            f"{W8}/data/run_pluto_{tag}.log",
            f"{W8}/notes/alinhamento_pluto_{tag}.csv",
            args.tol_hz,
        )
        if st:
            res.append(st)
            print(f"[{tag}] tramas {st['tramas']}, SIGNAL Py {st['signal_ok_py']} / GR {st['signal_ok_gr']}, "
                  f"CRC Py {st['crc_ok_py']} / GR {st['crc_ok_gr']}, ambos {st['ambos']}, só GR {st['so_gr']}, "
                  f"só Py {st['so_py']}, GR sem par {st['gr_sem_par']}, FCS diferente {st['fcs_diferente']}")
    if not res:
        return
    cols = ["tramas", "signal_ok_py", "signal_ok_gr", "truncadas_py", "service_ok", "crc_ok_py", "crc_ok_gr",
            "ambos", "so_gr", "so_py", "nenhum", "gr_sem_par", "fcs_diferente"]
    out_csv = f"{W8}/notes/resumo_payload_pluto.csv"
    with open(out_csv, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["tag"] + cols)
        for st in res:
            w.writerow([st["name"]] + [st[c] for c in cols])

    fig, axes = plt.subplots(1, 2, figsize=(13, 4.6), gridspec_kw={"width_ratios": [1.2, 1]})
    x = np.arange(len(res))
    wd = 0.26
    for k, (key, lab) in enumerate([("ambos", "CRC OK em ambos"), ("so_gr", "só GNU Radio"), ("so_py", "só Python")]):
        b = axes[0].bar(x + (k - 1) * wd, [r[key] for r in res], wd, label=lab)
        axes[0].bar_label(b, fontsize=8, padding=2)
    axes[0].set_xticks(x)
    axes[0].set_xticklabels([f"{r['name']}\n{r['tramas']} tramas" for r in res])
    axes[0].set_ylabel("N.º de tramas")
    axes[0].set_title("Payload CRC-32: Python vs GNU Radio")
    axes[0].legend(fontsize=8)
    axes[0].grid(True, axis="y", ls="--", alpha=0.5)
    estados = [s for r in res for s in r["scrambler_states"]]
    axes[1].hist(estados, bins=16, range=(1, 128), edgecolor="black")
    axes[1].set_xlabel("Estado inicial do scrambler (1..127)")
    axes[1].set_ylabel("N.º de tramas")
    axes[1].set_title(f"Estados do scrambler deduzidos do SERVICE (n={len(estados)})")
    axes[1].grid(True, ls="--", alpha=0.5)
    fig.suptitle("Week 08 - Descodificador Python em sinal real do ADALM-PLUTO", fontweight="bold")
    plt.tight_layout()
    out = f"{W8}/figures/week08_python_vs_gr_pluto.png"
    plt.savefig(out, dpi=150)
    plt.close()
    print("CSV:", out_csv, "\nFigura:", out)


if __name__ == "__main__":
    main()
