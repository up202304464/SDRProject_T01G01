"""Week 08 - Quantos erros corrige o Viterbi? (sec. 2.8)

Para cada trama cujo payload passa o CRC-32 no descodificador Python da week07, os bits
descodificados são de certeza os transmitidos. Volta-se a codificá-los (K = 7, g0 = 133, g1 = 171,
mais o puncturing do MCS) e compara-se com os bits hard desmodulados e desentrelaçados:
BER codificado = bits diferentes / bits codificados. A SNR de cada trama é estimada pelo EVM
dos símbolos de dados equalizados (decisão pelo ponto mais próximo).

Uso (a partir de week08/scripts/):
  python3 ber_pre_viterbi.py --fontes sim s36 pluto_hotspot_g40
Uma fonte "pluto_<tag>" lê week08/data/vetores_pluto_<tag>.bin e week08/notes/inicios_pluto_<tag>.csv;
as outras leem week07/data/vetores_<nome>.bin e week07/notes/inicios_<nome>.csv.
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
NIVEIS = {"BPSK": np.array([-1.0, 1.0]), "QPSK": np.array([-1.0, 1.0]) / np.sqrt(2),
          "16QAM": np.array([-3.0, -1.0, 1.0, 3.0]) / np.sqrt(10), "64QAM": np.arange(-7.0, 8.0, 2.0) / np.sqrt(42)}
G0, G1 = 0o133, 0o171


def codificar(bits):
    """Codificador convolucional K = 7 (mesma convenção da treliça do payload_decoder)."""
    s = 0
    out = np.empty(2 * len(bits), dtype=np.uint8)
    for i, b in enumerate(bits):
        reg = (int(b) << 6) | s
        out[2 * i] = bin(reg & G0).count("1") & 1
        out[2 * i + 1] = bin(reg & G1).count("1") & 1
        s = reg >> 1
    return out


def puncture(coded, rate):
    if rate == "1/2":
        return coded
    keep = {"2/3": [1, 1, 1, 0], "3/4": [1, 1, 1, 0, 0, 1]}[rate]
    mask = np.resize(np.array(keep, dtype=bool), len(coded))
    return coded[mask]


def decisao(z, mod):
    niv = NIVEIS[mod]
    if mod == "BPSK":
        return niv[np.argmin(np.abs(z.real[:, None] - niv[None, :]), axis=1)] + 0j
    re = niv[np.argmin(np.abs(z.real[:, None] - niv[None, :]), axis=1)]
    im = niv[np.argmin(np.abs(z.imag[:, None] - niv[None, :]), axis=1)]
    return re + 1j * im


def ber_trama(vectors, idx0, idx_end):
    """Repete decode_frame da week07, guardando os bits codificados e os símbolos equalizados."""
    if idx0 + 3 > idx_end:
        return None
    lts1, lts2, sig_vec = vectors[idx0], vectors[idx0 + 1], vectors[idx0 + 2]
    cfo = np.angle(np.vdot(lts1[pd.ACTIVE_BINS], lts2[pd.ACTIVE_BINS])) / 64.0
    lts2c = lts2 * np.exp(-1j * cfo * 64.0)
    H = np.ones(64, dtype=np.complex64)
    for b, ref in zip(pd.ACTIVE_BINS, pd.LTS_FREQ[pd.LTS_FREQ != 0]):
        H[b] = (lts1[b] + lts2c[b]) / (2.0 * ref)
    sig = pd.equalize_and_track(sig_vec, H, 2, cfo, pd.PILOT_SEQ[0])
    sd = pd.viterbi_decode(pd.deinterleave_symbol(pd.demodulate_symbol(sig[pd.DATA_BINS], "BPSK"), 48, 1))
    rate_val = int(sd[0] + 2 * sd[1] + 4 * sd[2] + 8 * sd[3])
    if rate_val not in pd.MCS_TABLE or int(np.sum(sd[:17]) % 2) != sd[17]:
        return None
    length = sum(int(sd[5 + b]) << b for b in range(12))
    if length < 14:
        return None
    enc, _, mod, n_bpsc, n_cbps, n_dbps, rate = pd.MCS_TABLE[rate_val]
    n_sym = (16 + 8 * length + 6 + n_dbps - 1) // n_dbps
    if idx0 + 3 + n_sym > idx_end:
        return None
    coded, syms = [], []
    for s in range(n_sym):
        eq = pd.equalize_and_track(vectors[idx0 + 3 + s], H, 3 + s, cfo, pd.PILOT_SEQ[(s + 1) % 127])
        z = eq[pd.DATA_BINS]
        syms.append(z)
        coded.append(pd.deinterleave_symbol(pd.demodulate_symbol(z, mod), n_cbps, n_bpsc))
    coded = np.concatenate(coded)
    n_info = 16 + 8 * length + 6
    vit = pd.viterbi_decode(pd.depuncture(coded, rate)[:2 * n_info])
    st = pd.SCRAMBLER_LUT.get(tuple(int(x) for x in vit[:7]), 0)
    if st == 0:
        return None
    psdu = pd.bits_to_bytes(pd.descramble(vit[:16 + 8 * length], st)[16:])
    import zlib
    if (zlib.crc32(psdu[:-4]) & 0xFFFFFFFF) != int.from_bytes(psdu[-4:], "little"):
        return None
    ref = puncture(codificar(vit[:n_info]), rate)
    m = min(len(ref), len(coded))
    erros = int(np.sum(ref[:m] != coded[:m]))
    z = np.concatenate(syms)
    zh = decisao(z, mod)
    evm2 = np.mean(np.abs(z - zh) ** 2) / np.mean(np.abs(zh) ** 2)
    return {"encoding": enc, "length": length, "n_sym": n_sym, "bits": m, "erros": erros,
            "ber": erros / m, "snr_evm_db": float(-10 * np.log10(max(evm2, 1e-12)))}


def caminhos(fonte):
    if fonte.startswith("pluto_"):
        tag = fonte[len("pluto_"):]
        return (os.path.join(W8, "data", f"vetores_pluto_{tag}.bin"),
                os.path.join(W8, "notes", f"inicios_pluto_{tag}.csv"))
    return (os.path.join(BASE, "week07", "data", f"vetores_{fonte}.bin"),
            os.path.join(BASE, "week07", "notes", f"inicios_{fonte}.csv"))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--fontes", nargs="+", default=["sim", "s36"])
    ap.add_argument("--max-tramas", type=int, default=None)
    args = ap.parse_args()
    for d in ("notes", "figures"):
        os.makedirs(os.path.join(W8, d), exist_ok=True)

    todas = []
    for fonte in args.fontes:
        vec_p, ini_p = caminhos(fonte)
        if not (os.path.exists(vec_p) and os.path.exists(ini_p)):
            print(f"[{fonte}] falta {vec_p} ou {ini_p}")
            continue
        vectors = np.fromfile(vec_p, dtype=np.complex64).reshape(-1, 64)
        frames = pd.load_frame_starts(ini_p)[:args.max_tramas]
        ok = 0
        for n, fr in enumerate(frames):
            fim = frames[n + 1]["vec_idx"] if n + 1 < len(frames) else len(vectors)
            r = ber_trama(vectors, fr["vec_idx"], min(fim, len(vectors)))
            if r:
                ok += 1
                r.update(fonte=fonte, frame_id=fr["frame_id"])
                todas.append(r)
        sel = [r for r in todas if r["fonte"] == fonte]
        com_erros = sum(r["erros"] > 0 for r in sel)
        print(f"[{fonte}] {len(frames)} tramas, {ok} com CRC OK; {com_erros} tinham erros antes do Viterbi; "
              f"BER máx corrigido {max([r['ber'] for r in sel], default=0):.4f}")

    if not todas:
        return
    out_csv = os.path.join(W8, "notes", "ber_pre_viterbi.csv")
    cols = ["fonte", "frame_id", "encoding", "length", "n_sym", "snr_evm_db", "bits", "erros", "ber"]
    with open(out_csv, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(cols)
        for r in todas:
            w.writerow([round(r[c], 6) if isinstance(r[c], float) else r[c] for c in cols])

    resumo = os.path.join(W8, "notes", "ber_pre_viterbi_resumo.csv")
    with open(resumo, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["fonte", "mcs", "tramas_crc_ok", "tramas_com_erros", "ber_mediano", "ber_max", "snr_evm_med_db"])
        for fonte in args.fontes:
            for e in range(8):
                s = [r for r in todas if r["fonte"] == fonte and r["encoding"] == e]
                if s:
                    b = np.array([r["ber"] for r in s])
                    w.writerow([fonte, pd.MCS_TABLE[[k for k, v in pd.MCS_TABLE.items() if v[0] == e][0]][1], len(s),
                                int(np.sum(b > 0)), f"{np.median(b):.5f}", f"{b.max():.5f}",
                                round(float(np.median([r["snr_evm_db"] for r in s])), 2)])

    piso = 1e-5
    fig, ax = plt.subplots(figsize=(9, 5))
    marc = ["o", "s", "^", "D", "v", "P"]
    nomes = {v[0]: v[1] for v in pd.MCS_TABLE.values()}
    for k, fonte in enumerate(args.fontes):
        for e in range(8):
            s = [r for r in todas if r["fonte"] == fonte and r["encoding"] == e]
            if s:
                ax.scatter([r["snr_evm_db"] for r in s], [max(r["ber"], piso) for r in s], s=14, alpha=0.6,
                           marker=marc[k % len(marc)], color=f"C{e}", label=f"{fonte} - {nomes[e]} (n={len(s)})")
    ax.set_yscale("log")
    ax.axhline(piso, color="gray", lw=0.8, ls=":")
    ax.text(ax.get_xlim()[0], piso * 1.3, " sem erros (BER = 0)", fontsize=8, color="gray")
    ax.set_xlabel("SNR estimada pelo EVM dos dados (dB)")
    ax.set_ylabel("BER antes do Viterbi (bits codificados)")
    ax.set_title("Week 08 - Erros corrigidos pelo Viterbi em tramas com CRC-32 OK", fontweight="bold")
    ax.grid(True, which="both", ls="--", alpha=0.4)
    ax.legend(fontsize=7, loc="upper right")
    plt.tight_layout()
    out = os.path.join(W8, "figures", "week08_ber_pre_viterbi.png")
    plt.savefig(out, dpi=150)
    plt.close()
    print("CSV:", out_csv, resumo, "\nFigura:", out)


if __name__ == "__main__":
    main()
