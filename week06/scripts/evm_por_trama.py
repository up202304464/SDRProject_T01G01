#!/usr/bin/env python3
"""Week 06 - EVM dos DADOS de cada trama, com a modulacao e o nº de simbolos vindos do SIGNAL.

Resolve a limitacao da week05 (--nsym e --mod fixos): aqui cada trama usa o seu proprio
encoding (BPSK/QPSK/16-QAM/64-QAM) e nsym, descodificados do SIGNAL com signal_field.py.

Uso (a partir de week06/scripts, com signal_field.py na mesma pasta):
    python3 evm_por_trama.py ../data/vetores_s36.bin  --tag s36
    python3 evm_por_trama.py ../data/vetores_s100.bin --tag s100
    python3 evm_por_trama.py ../data/vetores_sim.bin  --tag sim
    python3 evm_por_trama.py ../data/vetores_s6.bin   --tag s6

Por trama: equalizacao LS pelas LTS -> pilotos corrigem a fase de cada simbolo, de duas formas
(fase constante = o que o Bloessl faz; regressao linear em k = week05) -> decisao dura ao ponto mais
proximo -> EVM rms = sqrt(mean|x - ponto|^2) (constelacoes de potencia media unitaria).
Nota: com decisao dura o EVM subestima o erro quando ha muitos simbolos errados (SNR baixo).
Tramas truncadas no fim do ficheiro (nao cabem os nsym simbolos) sao ignoradas.
"""
import argparse
import os
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import numpy as np
from signal_field import IDX_DAT, IDX_PIL, PIL_V, decode_signal

KS_PIL = np.array([-21, -7, 7, 21])
KS_DAT = np.array([k for k in range(-26, 27) if k != 0 and k not in (-21, -7, 7, 21)])
MOD = {0: "BPSK", 1: "BPSK", 2: "QPSK", 3: "QPSK", 4: "16-QAM", 5: "16-QAM", 6: "64-QAM", 7: "64-QAM"}
RATE_TXT = {0: "6", 1: "9", 2: "12", 3: "18", 4: "24", 5: "36", 6: "48", 7: "54"}
# limite do EVM do transmissor (norma 802.11a, tabela do "relative constellation error"), dB - a confirmar na cl. 18
LIM_TX = {0: -5, 1: -8, 2: -10, 3: -13, 4: -16, 5: -19, 6: -22, 7: -25}

L = np.array([1,1,-1,-1,1,1,-1,1,-1,1,1,1,1,1,1,-1,-1,1,1,-1,1,-1,1,1,1,1,
              0,1,-1,-1,1,1,-1,1,-1,1,-1,-1,-1,-1,-1,1,1,-1,-1,1,-1,1,-1,1,1,1,1])
LFULL = np.zeros(64)
LFULL[np.arange(-26, 27) + 32] = L


def polaridade():
    estado, out = 0x7F, []
    for _ in range(127):
        b = ((estado >> 6) ^ (estado >> 3)) & 1
        estado = ((estado << 1) | b) & 0x7F
        out.append(1 - 2 * b)
    return np.array(out)


POL = polaridade()


def fatia(x, mod):
    if mod == "BPSK":
        return np.sign(x.real) + 0j
    if mod == "QPSK":
        return (np.sign(x.real) + 1j * np.sign(x.imag)) / np.sqrt(2)
    lv = np.array([-3, -1, 1, 3]) / np.sqrt(10) if mod == "16-QAM" else np.arange(-7, 8, 2) / np.sqrt(42)
    q = lambda u: lv[np.abs(u[..., None] - lv).argmin(-1)]
    return q(x.real) + 1j * q(x.imag)


def evm_rms(x, mod):
    return float(np.sqrt(np.mean(np.abs(x - fatia(x, mod)) ** 2)))


def processa(v, evm_max=0.5):
    """Devolve lista de dicts (um por trama com SIGNAL valido e completa no ficheiro)."""
    usadas = [i for i in range(6, 59) if i != 32]
    a_, b_ = v[:-1][:, usadas], v[1:][:, usadas]
    c = np.abs(np.sum(np.conj(a_) * b_, axis=1)) / (np.linalg.norm(a_, axis=1) * np.linalg.norm(b_, axis=1) + 1e-12)
    cand = np.flatnonzero((c > 0.9) & np.r_[True, c[:-1] <= 0.9])
    cand = cand[cand + 3 <= len(v)]
    frames, proximo, truncadas = [], 0, 0
    for i in cand:
        if i < proximo:
            continue
        H = (v[i] + v[i + 1]) / 2 * LFULL
        H[LFULL == 0] = 1.0
        if np.min(np.abs(H[LFULL != 0])) < 1e-9:
            continue
        res, evm_sig, _ = decode_signal(v[i + 2] / H)
        if res is None or evm_sig > evm_max:
            continue
        ns = res["nsym"]
        proximo = i + 3 + ns
        if i + 3 + ns > len(v):
            truncadas += 1
            continue
        X = v[i + 3:i + 3 + ns] / H                               # (ns, 64) simbolos de dados
        pol = POL[(np.arange(ns) + 1) % 127]                      # p_1 ... (SIGNAL = p_0)
        z = X[:, IDX_PIL] * PIL_V * pol[:, None]
        ref = np.angle(z.sum(-1))
        resid = np.angle(z * np.exp(-1j * ref[:, None]))
        slope = resid @ KS_PIL / (KS_PIL @ KS_PIL)
        icpt = resid.mean(-1)
        Xd = X[:, IDX_DAT]
        const = Xd * np.exp(-1j * ref[:, None])
        reg = Xd * np.exp(-1j * (ref + icpt)[:, None] - 1j * slope[:, None] * KS_DAT[None, :])
        mod = MOD[res["encoding"]]
        frames.append(dict(inicio=int(i), encoding=res["encoding"], mod=mod, length=res["length"], nsym=ns,
                           evm_const=evm_rms(const, mod), evm_reg=evm_rms(reg, mod),
                           reg=reg, evm_sim=np.array([evm_rms(reg[n], mod) for n in range(ns)])))
    return frames, truncadas


def copiar(tmp, destino):
    try:
        shutil.copyfile(tmp, destino)
    except OSError as e:
        alt = Path.cwd() / Path(destino).name
        shutil.copyfile(tmp, alt)
        print(f"AVISO: nao gravei {destino} ({e}); ficou em {alt}")
    finally:
        Path(tmp).unlink(missing_ok=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("bin")
    ap.add_argument("--tag", default="sim")
    ap.add_argument("--out", default="../figures")
    ap.add_argument("--evm-max", type=float, default=0.5, help="EVM maximo do SIGNAL para aceitar a trama")
    args = ap.parse_args()

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.colors import LogNorm

    v = np.fromfile(args.bin, np.complex64).reshape(-1, 64).astype(np.complex128)
    frames, trunc = processa(v, args.evm_max)
    print(f"{args.bin}: {len(frames)} tramas completas com SIGNAL valido ({trunc} truncadas ignoradas)")
    if not frames:
        raise SystemExit("Nenhuma trama.")

    encs = sorted(set(f["encoding"] for f in frames))
    print(f"\n{'enc':>3} {'mod':>7} {'Mb/s':>5} {'tramas':>7} {'EVM const [%]':>14} {'EVM regr [%]':>13} "
          f"{'EVM regr [dB]':>14} {'limite TX [dB]':>15}")
    linhas = []
    for e in encs:
        fs = [f for f in frames if f["encoding"] == e]
        ec = np.median([f["evm_const"] for f in fs])
        er = np.median([f["evm_reg"] for f in fs])
        print(f"{e:>3} {MOD[e]:>7} {RATE_TXT[e]:>5} {len(fs):>7} {100*ec:>14.1f} {100*er:>13.1f} "
              f"{20*np.log10(er):>14.1f} {LIM_TX[e]:>15}")
        linhas.append((e, len(fs), ec, er))
    print("(medianas por encoding; limite TX da norma so como referencia, a confirmar na clausula 18)")

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    # figura 1: constelacao dos dados por modulacao
    mods = [m for m in ["BPSK", "QPSK", "16-QAM", "64-QAM"] if any(f["mod"] == m for f in frames)]
    fig, ax = plt.subplots(1, len(mods), figsize=(4.6 * len(mods), 4.6), squeeze=False)
    for a, m in zip(ax[0], mods):
        fs = [f for f in frames if f["mod"] == m]
        pts = np.concatenate([f["reg"].ravel() for f in fs])
        a.hist2d(pts.real, pts.imag, bins=150, range=[[-1.6, 1.6], [-1.6, 1.6]], cmap="viridis",
                 norm=LogNorm(), cmin=1)
        a.set(title=f"{m} ({len(fs)} tramas)", xlabel="I", ylabel="Q", aspect="equal")
        a.axhline(0, color="k", lw=.5); a.axvline(0, color="k", lw=.5)
    plt.suptitle(f"Week 06 - dados equalizados por modulacao, regressao nos pilotos ({args.tag})", fontweight="bold")
    plt.tight_layout()
    tmp = Path(tempfile.gettempdir()) / f"_tmp_{os.getpid()}_a.png"
    plt.savefig(tmp, dpi=150); plt.close()
    copiar(tmp, out / f"week06_constelacao_dados_{args.tag}.png")

    # figura 2: EVM por encoding, fase constante vs regressao
    fig, ax = plt.subplots(1, 2, figsize=(11, 4.4))
    for k, (chave, tit) in enumerate([("evm_const", "Fase constante"), ("evm_reg", "Regressao linear")]):
        dados = [[100 * f[chave] for f in frames if f["encoding"] == e] for e in encs]
        ax[k].boxplot(dados, showfliers=False)
        ax[k].set_xticks(range(1, len(encs) + 1))
        ax[k].set_xticklabels([f"{e}\n{MOD[e]}\n{RATE_TXT[e]} Mb/s" for e in encs])
        ax[k].set(title=f"EVM rms dos dados - {tit}", ylabel="EVM rms [%]")
        ax[k].grid(True, ls="--", alpha=.5)
    plt.suptitle(f"Week 06 - EVM por encoding ({args.tag})", fontweight="bold")
    plt.tight_layout()
    tmp = Path(tempfile.gettempdir()) / f"_tmp_{os.getpid()}_b.png"
    plt.savefig(tmp, dpi=150); plt.close()
    copiar(tmp, out / f"week06_evm_por_encoding_{args.tag}.png")

    # CSV por trama
    tab = np.array([[k, f["inicio"], f["encoding"], f["length"], f["nsym"], f["evm_const"], f["evm_reg"]]
                    for k, f in enumerate(frames)])
    tmp = Path(tempfile.gettempdir()) / f"_tmp_{os.getpid()}.csv"
    np.savetxt(tmp, tab, delimiter=",", comments="", fmt=["%d"] * 5 + ["%.4f"] * 2,
               header="trama,inicio,encoding,length,nsym,evm_const_rms,evm_reg_rms")
    copiar(tmp, out / f"evm_por_trama_{args.tag}.csv")
    print(f"Figuras e CSV gravados em: {out.resolve()}")


if __name__ == "__main__":
    main()