"""Week 08 - Rajadas no tempo a partir de IQ bruto do Pluto (complex64, 20 Msps).

Encontra as rajadas (tramas) pela potência, mede o intervalo entre o fim de uma e o início da
seguinte e mostra uma troca do tipo RTS -> CTS -> Dados -> BlockAck, onde o intervalo é o SIFS
(10 us a 2,4 GHz + 6 us de signal extension em ERP-OFDM, 16 us a 5 GHz).

Uso (a partir de week08/scripts/):
  python3 rajada_iq.py --iq ~/capturas/iq_pluto_hotspot_g40.fc32 --tag hotspot_g40
  python3 rajada_iq.py --iq ... --tag ... --inicio-ms 500 --dur-ms 300 --limiar-db 10
"""
import argparse
import csv
import os

import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

AQUI = os.path.dirname(os.path.abspath(__file__))
W8 = os.path.abspath(os.path.join(AQUI, ".."))
FS = 20e6


def rajadas(p_db, limiar_db, min_us, junta_us):
    acima = p_db > limiar_db
    d = np.diff(acima.astype(np.int8))
    ini = list(np.where(d == 1)[0] + 1)
    fim = list(np.where(d == -1)[0] + 1)
    if acima[0]:
        ini.insert(0, 0)
    if acima[-1]:
        fim.append(len(acima))
    seg = []
    for a, b in zip(ini, fim):
        if seg and (a - seg[-1][1]) < junta_us * FS / 1e6:
            seg[-1][1] = b
        else:
            seg.append([a, b])
    return [(a, b) for a, b in seg if (b - a) >= min_us * FS / 1e6]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--iq", required=True)
    ap.add_argument("--tag", default="iq")
    ap.add_argument("--inicio-ms", type=float, default=0.0)
    ap.add_argument("--dur-ms", type=float, default=500.0)
    ap.add_argument("--limiar-db", type=float, default=10.0, help="acima do ruído (percentil 10 da potência)")
    ap.add_argument("--min-us", type=float, default=16.0, help="duração mínima de uma rajada (preâmbulo = 16 us)")
    ap.add_argument("--junta-us", type=float, default=2.0, help="junta rajadas separadas por menos do que isto")
    ap.add_argument("--zoom-us", type=float, default=600.0)
    ap.add_argument("--media-us", type=float, default=0.4, help="janela da média móvel da potência (us)")
    ap.add_argument("--zoom-forte", action="store_true",
                    help="centra o zoom na troca (intervalo < 40 us) com as rajadas mais fortes")
    args = ap.parse_args()
    for d in ("notes", "figures"):
        os.makedirs(os.path.join(W8, d), exist_ok=True)

    n0 = int(args.inicio_ms * 1e-3 * FS)
    n = int(args.dur_ms * 1e-3 * FS)
    x = np.fromfile(args.iq, dtype=np.complex64, count=n, offset=8 * n0)
    if len(x) == 0:
        raise SystemExit("Sem amostras nesse intervalo.")
    nm = max(1, int(round(args.media_us * FS / 1e6)))
    p = np.convolve(np.abs(x) ** 2, np.ones(nm) / nm, mode="same")     # média móvel de media_us
    p_db = 10 * np.log10(p + 1e-20)
    ruido = np.percentile(p_db, 10)                                    # ruído = percentil 10
    rel = p_db - ruido
    seg = rajadas(rel, args.limiar_db, args.min_us, args.junta_us)
    t_us = lambda k: (k + n0) / FS * 1e6
    linhas, gaps = [], []
    for i, (a, b) in enumerate(seg):
        gap = (a - seg[i - 1][1]) / FS * 1e6 if i else float("nan")
        if i:
            gaps.append(gap)
        linhas.append([i + 1, round(t_us(a), 2), round((b - a) / FS * 1e6, 2),
                       round(float(np.median(rel[a:b])), 1), round(gap, 2)])
    out_csv = os.path.join(W8, "notes", f"rajadas_{args.tag}.csv")
    with open(out_csv, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["rajada", "inicio_us", "duracao_us", "potencia_rel_db", "intervalo_anterior_us"])
        w.writerows(linhas)
    gaps = np.array(gaps)
    print(f"{len(x)} amostras ({len(x) / FS * 1e3:.1f} ms), ruído {ruido:.1f} dB, {len(seg)} rajadas")
    if len(gaps):
        curtos = gaps[gaps < 40]
        print(f"intervalos < 40 us: {len(curtos)}, mediana {np.median(curtos) if len(curtos) else float('nan'):.1f} us")

    # janela de zoom: a sequência com mais rajadas seguidas separadas por < 40 us
    melhor, cur = (0, 0), [0, 0]
    for i in range(1, len(seg)):
        if (seg[i][0] - seg[i - 1][1]) / FS * 1e6 < 40:
            cur[1] = i
            if cur[1] - cur[0] > melhor[1] - melhor[0]:
                melhor = tuple(cur)
        else:
            cur = [i, i]
    a0 = seg[melhor[0]][0] if seg else 0
    if args.zoom_forte and len(seg) > 1:
        cand = [i for i in range(1, len(seg)) if (seg[i][0] - seg[i - 1][1]) / FS * 1e6 < 40]
        if cand:
            i = max(cand, key=lambda k: min(np.median(rel[seg[k][0]:seg[k][1]]), np.median(rel[seg[k - 1][0]:seg[k - 1][1]])))
            a0 = seg[i - 1][0]
    z0 = max(0, a0 - int(20e-6 * FS))
    z1 = min(len(x), z0 + int(args.zoom_us * 1e-6 * FS))

    fig, axes = plt.subplots(2, 1, figsize=(11, 7))
    tt = (np.arange(z0, z1) + n0) / FS * 1e6
    axes[0].plot(tt, rel[z0:z1], lw=0.7)
    axes[0].axhline(args.limiar_db, color="gray", ls=":", lw=0.8)
    axes[0].set_ylim(top=rel[z0:z1].max() + 7)
    for i in range(1, len(seg)):
        a, b_prev = seg[i][0], seg[i - 1][1]
        if z0 <= b_prev and a <= z1:
            g = (a - b_prev) / FS * 1e6
            if g < 100:
                ym = rel[z0:z1].max() + 2
                axes[0].annotate("", xy=(t_us(a), ym), xytext=(t_us(b_prev), ym),
                                 arrowprops=dict(arrowstyle="<->", color="tab:red"))
                axes[0].text((t_us(a) + t_us(b_prev)) / 2, ym + 1, f"{g:.1f} us", ha="center", fontsize=8,
                             color="tab:red")
    axes[0].set_xlabel("Tempo (us)")
    axes[0].set_ylabel("Potência relativa ao ruído (dB)")
    axes[0].set_title(f"Sequência de tramas ({args.tag})")
    axes[0].grid(True, ls="--", alpha=0.5)
    if len(gaps):
        axes[1].hist(gaps[gaps < 200], bins=np.arange(0, 201, 2), edgecolor="black")
    for v, lab in ((10, "SIFS 2,4 GHz"), (16, "SIFS 5 GHz / ERP + ext."), (28, "DIFS 2,4 GHz (slot curto)"),
                   (34, "DIFS 5 GHz")):
        axes[1].axvline(v, ls="--", lw=0.8, color="gray")
        axes[1].text(v, axes[1].get_ylim()[1] * 0.9, " " + lab, rotation=90, fontsize=7, va="top")
    axes[1].set_xlabel("Intervalo entre o fim de uma rajada e o início da seguinte (us)")
    axes[1].set_ylabel("N.º de intervalos")
    axes[1].grid(True, ls="--", alpha=0.5)
    fig.suptitle("Week 08 - Rajadas 802.11 no IQ bruto do ADALM-PLUTO", fontweight="bold")
    plt.tight_layout()
    out = os.path.join(W8, "figures", f"week08_rajada_iq_{args.tag}.png")
    plt.savefig(out, dpi=150)
    plt.close()
    print("CSV:", out_csv, "\nFigura:", out)


if __name__ == "__main__":
    main()
