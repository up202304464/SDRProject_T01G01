#!/usr/bin/env python3
"""Week 06 - descodifica o SIGNAL de cada trama dos vetores FFT e compara com o log do GNU Radio.

Uso (a partir de week06/scripts, com signal_field.py na mesma pasta):
    python3 compara_signal.py ../data/vetores_sim.bin --log ../data/run_sim.log --tag sim
    python3 compara_signal.py ../data/vetores_s36.bin --log ../data/run_s36.log --tag s36

Estrutura assumida (vetores de 64 pos-FFT, shift): LTS1, LTS2, SIGNAL, dados...
Deteta candidatos por correlacao LTS1-LTS2 (>0.9), descodifica o SIGNAL e so aceita
tramas com paridade/RATE validos e EVM do SIGNAL < --evm-max (o mesmo filtro implicito
do bloco: sem SIGNAL valido nao ha tag). Compara a sequencia (encoding, length, symbols)
com as linhas 'encoding: X - length: Y - symbols: Z' do log, alinhando por difflib.
"""
import argparse
import difflib
import os
import re
import shutil
import sys
import tempfile
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from signal_field import IDX_DAT, IDX_PIL, PIL_V, RATE, decode_signal

ap = argparse.ArgumentParser()
ap.add_argument("bin")
ap.add_argument("--log", default=None)
ap.add_argument("--tag", default="sim")
ap.add_argument("--out", default="../figures")
ap.add_argument("--evm-max", type=float, default=0.5)
args = ap.parse_args()


def copiar(tmp, destino):
    """Grava em /tmp e copia (contorna Errno 22 do WSL em /mnt/c)."""
    try:
        shutil.copyfile(tmp, destino)
    except OSError as e:
        alt = Path.cwd() / Path(destino).name
        shutil.copyfile(tmp, alt)
        print(f"AVISO: nao gravei {destino} ({e}); ficou em {alt}")
    finally:
        Path(tmp).unlink(missing_ok=True)


L = np.array([1,1,-1,-1,1,1,-1,1,-1,1,1,1,1,1,1,-1,-1,1,1,-1,1,-1,1,1,1,1,
              0,1,-1,-1,1,1,-1,1,-1,1,-1,-1,-1,-1,-1,1,1,-1,-1,1,-1,1,-1,1,1,1,1])
LFULL = np.zeros(64)
LFULL[np.arange(-26, 27) + 32] = L

v = np.fromfile(args.bin, np.complex64).reshape(-1, 64).astype(np.complex128)
usadas = [i for i in range(6, 59) if i != 32]
a_, b_ = v[:-1][:, usadas], v[1:][:, usadas]
c = np.abs(np.sum(np.conj(a_) * b_, axis=1)) / (
    np.linalg.norm(a_, axis=1) * np.linalg.norm(b_, axis=1) + 1e-12)
cand = np.flatnonzero((c > 0.9) & np.r_[True, c[:-1] <= 0.9])
cand = cand[cand + 3 <= len(v)]
print(f"{args.bin}: {len(v)} vetores, {len(cand)} candidatos (correlacao LTS1-LTS2 > 0.9)")

# ------------------------------------------------ descodificar o SIGNAL de cada candidato
tramas = []                   # dicts
proximo = 0                   # evita sobrepor tramas aceites
motivos = Counter()
for i in cand:
    if i < proximo:
        motivos["dentro de trama anterior"] += 1
        continue
    H = (v[i] + v[i + 1]) / 2 * LFULL
    H[LFULL == 0] = 1.0
    if np.min(np.abs(H[LFULL != 0])) < 1e-9:
        motivos["H nulo"] += 1
        continue
    X0 = v[i + 2] / H
    res, evm, _ = decode_signal(X0)
    if res is None:
        motivos["paridade/RATE invalidos"] += 1
        continue
    if evm > args.evm_max:
        motivos["EVM SIGNAL alto"] += 1
        continue
    # trama tem de caber (aviso, nao rejeita: ficheiros cortados)
    res.update(inicio=int(i), evm=evm, X0=X0)
    tramas.append(res)
    proximo = i + 3 + res["nsym"]
print(f"Tramas com SIGNAL valido: {len(tramas)} | rejeitados:", dict(motivos))
if not tramas:
    raise SystemExit("Nenhuma trama com SIGNAL valido.")

seq_py = [(t["encoding"], t["length"], t["nsym"]) for t in tramas]
print("encodings descodificados (nº de tramas):", dict(sorted(Counter(t[0] for t in seq_py).items())))
print("RATE (20 MHz):", {RATE_k[1] + f" ({RATE_k[3]} Mb/s)": n for RATE_k, n in
                          ((next(r for r in RATE.values() if r[0] == e), n)
                           for e, n in sorted(Counter(t[0] for t in seq_py).items()))})
print(f"EVM SIGNAL: media {np.mean([t['evm'] for t in tramas]):.3f} | "
      f"reservado!=0: {sum(t['reserved'] for t in tramas)} | cauda!=0: {sum(not t['tail_ok'] for t in tramas)}")

# ------------------------------------------------ comparar com o log
if args.log:
    txt = Path(args.log).read_text(errors="ignore")
    seq_gr = [tuple(map(int, m)) for m in
              re.findall(r"encoding:\s*(\d+)\s*-\s*length:\s*(\d+)\s*-\s*symbols:\s*(\d+)", txt)]
    print(f"\nLog: {len(seq_gr)} tramas | script: {len(seq_py)}")
    sm = difflib.SequenceMatcher(None, seq_py, seq_gr, autojunk=False)
    iguais = sum(b.size for b in sm.get_matching_blocks())
    print(f"Alinhadas e IGUAIS (encoding, length, symbols): {iguais}"
          f" | so no script: {len(seq_py) - iguais} | so no log: {len(seq_gr) - iguais}")
    so_py = []
    pos = 0
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag in ("replace", "delete"):
            so_py += seq_py[i1:i2]
    so_gr = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag in ("replace", "insert"):
            so_gr += seq_gr[j1:j2]
    if so_py:
        print("  exemplos so no script:", so_py[:6])
    if so_gr:
        print("  exemplos so no log   :", so_gr[:6])
    print("  Nota: 'so no script' tipico = trama que o GR perdeu/descartou; 'so no log' = trama que a"
          " deteccao por correlacao nao encontrou ou o filtro de EVM rejeitou.")
    cl = Counter(t[0] for t in seq_gr)
    print("encodings no log:", dict(sorted(cl.items())))

# ------------------------------------------------ figuras e CSV
out = Path(args.out)
out.mkdir(parents=True, exist_ok=True)
pts = np.concatenate([t["X0"][IDX_DAT] * np.exp(-1j * np.angle(np.sum(t["X0"][IDX_PIL] * PIL_V)))
                      for t in tramas])
fig, ax = plt.subplots(1, 3, figsize=(15, 4.6))
ax[0].hist2d(pts.real, pts.imag, bins=140, range=[[-2, 2], [-2, 2]], cmap="viridis",
             norm=matplotlib.colors.LogNorm(), cmin=1)
ax[0].set(title=f"Constelacao do SIGNAL ({len(tramas)} tramas)", xlabel="I", ylabel="Q", aspect="equal")
ax[0].axhline(0, color="k", lw=.6); ax[0].axvline(0, color="k", lw=.6)
encs = sorted(set(t[0] for t in seq_py))
ax[1].bar([str(e) for e in encs], [sum(1 for t in seq_py if t[0] == e) for e in encs])
ax[1].set(title="Encoding descodificado (0..7)", xlabel="encoding", ylabel="nº de tramas")
ax[2].hist([t[1] for t in seq_py], bins=40)
ax[2].set(title="LENGTH descodificado", xlabel="bytes", ylabel="nº de tramas")
for a in ax[1:]:
    a.grid(True, ls="--", alpha=.5)
plt.suptitle(f"Week 06 - campo SIGNAL ({args.tag})", fontweight="bold")
plt.tight_layout()
tmp = Path(tempfile.gettempdir()) / f"_tmp_{os.getpid()}.png"
plt.savefig(tmp, dpi=150); plt.close()
copiar(tmp, out / f"week06_signal_{args.tag}.png")

tab = np.array([[k, t["inicio"], t["encoding"], t["length"], t["nsym"], t["evm"]]
                for k, t in enumerate(tramas)])
tmp = Path(tempfile.gettempdir()) / f"_tmp_{os.getpid()}.csv"
np.savetxt(tmp, tab, delimiter=",", comments="", fmt=["%d", "%d", "%d", "%d", "%d", "%.4f"],
           header="trama,inicio,encoding,length,nsym,evm_signal")
copiar(tmp, out / f"signal_por_trama_{args.tag}.csv")
print(f"Figura e CSV gravados em: {out.resolve()}")