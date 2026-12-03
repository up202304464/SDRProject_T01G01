import argparse
import csv
import os
import zlib
import numpy as np
import matplotlib.pyplot as plt

# --- Constantes IEEE 802.11a ---
LTS_FREQ = np.array([
    1, 1, -1, -1, 1, 1, -1, 1, -1, 1, 1, 1, 1, 1, 1, -1, -1, 1, 1, -1, 1, -1, 1, 1, 1, 1,
    0,
    1, -1, -1, 1, 1, -1, 1, -1, 1, -1, -1, -1, -1, -1, 1, 1, -1, -1, 1, -1, 1, -1, 1, 1, 1, 1
], dtype=np.complex64)

ACTIVE_BINS = [32 + k for k in range(-26, 27) if k != 0]
PILOT_BINS = [32 - 21, 32 - 7, 32 + 7, 32 + 21]  # [11, 25, 39, 53]
DATA_BINS = [32 + k for k in range(-26, 27) if k not in (-21, -7, 0, 7, 21)]
PILOT_BASE = np.array([1, 1, 1, -1], dtype=np.float32)
K_AXIS = np.arange(64, dtype=np.float32) - 32.0

MCS_TABLE = {
    11: (0, "BPSK 1/2",   "BPSK",  1,  48,  24, "1/2"),
    15: (1, "BPSK 3/4",   "BPSK",  1,  48,  36, "3/4"),
    10: (2, "QPSK 1/2",   "QPSK",  2,  96,  48, "1/2"),
    14: (3, "QPSK 3/4",   "QPSK",  2,  96,  72, "3/4"),
     9: (4, "16-QAM 1/2", "16QAM", 4, 192,  96, "1/2"),
    13: (5, "16-QAM 3/4", "16QAM", 4, 192, 144, "3/4"),
     8: (6, "64-QAM 2/3", "64QAM", 6, 288, 192, "2/3"),
    12: (7, "64-QAM 3/4", "64QAM", 6, 288, 216, "3/4"),
}


def generate_pilot_polarity():
    """Sequência pseudoaleatória de 127 valores p_n (x^7 + x^4 + 1)."""
    reg = [1] * 7
    seq = []
    for _ in range(127):
        fb = reg[3] ^ reg[6]
        seq.append(-1.0 if fb else 1.0)
        reg = [fb] + reg[:6]
    return np.array(seq, dtype=np.float32)


PILOT_SEQ = generate_pilot_polarity()


def build_scrambler_lut():
    """Mapeia os primeiros 7 bits de saída do LFSR (x^7 + x^4 + 1) no estado inicial (1..127)."""
    lut = {}
    for init_state in range(1, 128):
        reg = [(init_state >> i) & 1 for i in range(7)]
        out7 = []
        for _ in range(7):
            fb = reg[3] ^ reg[6]
            out7.append(fb)
            reg = [fb] + reg[:6]
        lut[tuple(out7)] = init_state
    return lut


SCRAMBLER_LUT = build_scrambler_lut()


def descramble(bits, init_state):
    """Aplica XOR com a sequência gerada a partir de init_state."""
    reg = [(init_state >> i) & 1 for i in range(7)]
    out = np.empty_like(bits)
    for idx, b in enumerate(bits):
        fb = reg[3] ^ reg[6]
        out[idx] = b ^ fb
        reg = [fb] + reg[:6]
    return out


def equalize_and_track(vec, H, sym_idx, cfo_rad, pilot_pol):
    """Equaliza pelo canal LS e compensa CFO residual + inclinação linear de fase (SFO) pelos 4 pilotos."""
    sym = (vec * np.exp(-1j * cfo_rad * (sym_idx * 80.0))) / H
    p_exp = PILOT_BASE * pilot_pol
    p_rx = sym[PILOT_BINS] * p_exp
    # Inclinação linear em k (SFO): pares (-21, +7) e (-7, +21) distam 28 subportadoras
    slope = np.angle(p_rx[2] * np.conj(p_rx[0]) + p_rx[3] * np.conj(p_rx[1])) / 28.0
    sym *= np.exp(-1j * slope * K_AXIS)
    # Fase comum residual nos 4 pilotos
    phi0 = np.angle(np.sum(sym[PILOT_BINS] * p_exp))
    sym *= np.exp(-1j * phi0)
    return sym


def demodulate_symbol(syms, mod):
    """Converte 48 símbolos complexos equalizados em bits codificados (hard decision)."""
    bits = []
    if mod == "BPSK":
        for z in syms:
            bits.append(1 if z.real >= 0 else 0)
    elif mod == "QPSK":
        for z in syms:
            bits.append(1 if z.real >= 0 else 0)
            bits.append(1 if z.imag >= 0 else 0)
    elif mod == "16QAM":
        scale = np.sqrt(10.0)
        for z in syms:
            for val in (z.real * scale, z.imag * scale):
                if val < -2.0:
                    bits.extend((0, 0))
                elif val < 0.0:
                    bits.extend((0, 1))
                elif val < 2.0:
                    bits.extend((1, 1))
                else:
                    bits.extend((1, 0))
    elif mod == "64QAM":
        scale = np.sqrt(42.0)
        levels = [
            (-6.0, (0, 0, 0)), (-4.0, (0, 0, 1)), (-2.0, (0, 1, 1)), (0.0, (0, 1, 0)),
            ( 2.0, (1, 1, 0)), ( 4.0, (1, 1, 1)), ( 6.0, (1, 0, 1))
        ]
        for z in syms:
            for val in (z.real * scale, z.imag * scale):
                mapped = (1, 0, 0)
                for thresh, code in levels:
                    if val < thresh:
                        mapped = code
                        break
                bits.extend(mapped)
    return np.array(bits, dtype=np.uint8)


def deinterleave_symbol(rx_bits, n_cbps, n_bpsc):
    """Reverte a permutação de dois passos por símbolo OFDM."""
    s = max(n_bpsc // 2, 1)
    out = np.empty(n_cbps, dtype=np.uint8)
    for k in range(n_cbps):
        i = (n_cbps // 16) * (k % 16) + (k // 16)
        j = s * (i // s) + (i + n_cbps - (16 * i // n_cbps)) % s
        out[k] = rx_bits[j]
    return out


def depuncture(bits, rate_str):
    if rate_str == "1/2":
        return list(bits)
    elif rate_str == "2/3":
        out = []
        for idx in range(0, len(bits) - 2, 3):
            out.extend([int(bits[idx]), int(bits[idx + 1]), int(bits[idx + 2]), None])
        return out
    elif rate_str == "3/4":
        out = []
        for idx in range(0, len(bits) - 3, 4):
            out.extend([int(bits[idx]), int(bits[idx + 1]), int(bits[idx + 2]), None, None, int(bits[idx + 3])])
        return out
    raise ValueError(f"Taxa desconhecida: {rate_str}")


def build_viterbi_trellis():
    """Pré-calcula vetores da treliça de 64 estados (K=7) para NumPy."""
    ns = np.arange(64, dtype=np.int32)
    prev_s0 = (ns & 0x1F) << 1
    prev_s1 = prev_s0 | 1
    inp = ns >> 5
    g0, g1 = 0o133, 0o171

    def branch_bits(prev_s):
        reg = (inp << 6) | prev_s
        b0 = np.array([bin(int(r) & g0).count("1") & 1 for r in reg], dtype=np.int32)
        b1 = np.array([bin(int(r) & g1).count("1") & 1 for r in reg], dtype=np.int32)
        return b0, b1

    e0_b0, e0_b1 = branch_bits(prev_s0)
    e1_b0, e1_b1 = branch_bits(prev_s1)
    return prev_s0, prev_s1, e0_b0, e0_b1, e1_b0, e1_b1


PREV_S0, PREV_S1, E0_B0, E0_B1, E1_B0, E1_B1 = build_viterbi_trellis()


def viterbi_decode(depunctured_bits):
    """Descodificador de Viterbi vetorizado em NumPy (decisão dura, estado final 0)."""
    n_steps = len(depunctured_bits) // 2
    INF = 10**9
    pm = np.full(64, INF, dtype=np.int32)
    pm[0] = 0
    prev_states = np.zeros((n_steps, 64), dtype=np.int32)

    for t in range(n_steps):
        r0 = depunctured_bits[2 * t]
        r1 = depunctured_bits[2 * t + 1]
        d0 = (0 if r0 is None else (E0_B0 ^ r0)) + (0 if r1 is None else (E0_B1 ^ r1))
        d1 = (0 if r0 is None else (E1_B0 ^ r0)) + (0 if r1 is None else (E1_B1 ^ r1))
        c0 = pm[PREV_S0] + d0
        c1 = pm[PREV_S1] + d1
        choose1 = c1 < c0
        pm = np.where(choose1, c1, c0)
        prev_states[t] = np.where(choose1, PREV_S1, PREV_S0)

    state = 0
    decoded = np.zeros(n_steps, dtype=np.uint8)
    for t in range(n_steps - 1, -1, -1):
        decoded[t] = state >> 5
        state = prev_states[t, state]
    return decoded


def bits_to_bytes(bits):
    """Empacota bits em bytes (LSB primeiro, norma IEEE 802.11)."""
    n_bytes = len(bits) // 8
    arr = bits[:n_bytes * 8].reshape(n_bytes, 8)
    weights = (1 << np.arange(8, dtype=np.uint8))
    return bytes((arr * weights).sum(axis=1).astype(np.uint8))


def detect_frames(vectors):
    """Localiza inícios de trama pela correlação com a sequência LTS conhecida."""
    lts_ref = np.zeros(64, dtype=np.complex64)
    lts_ref[ACTIVE_BINS] = LTS_FREQ[LTS_FREQ != 0]
    ref_norm = np.linalg.norm(lts_ref)

    n_vec = len(vectors)
    corr = np.zeros(n_vec, dtype=np.float32)
    for i in range(n_vec):
        v_norm = np.linalg.norm(vectors[i])
        if v_norm > 1e-9:
            corr[i] = np.abs(np.vdot(lts_ref, vectors[i])) / (ref_norm * v_norm)

    starts = []
    i = 0
    while i < n_vec - 3:
        if corr[i] > 0.72 and corr[i + 1] > 0.72:
            starts.append(i)
            i += 3
        else:
            i += 1
    return starts


def decode_frame(vectors, idx0, idx_end):
    """Descodifica uma trama que começa no vetor idx0 (LTS1) e não pode passar de idx_end.

    idx_end é o início da trama seguinte (ou o fim do ficheiro): o Sync Long corta a trama
    quando chega uma nova deteção, e o Decode MAC do GNU Radio descarta-a nesse caso.
    """
    res = {"signal_ok": 0, "encoding": -1, "length": -1, "truncada": 0,
           "service_ok": 0, "crc_ok": 0, "fcs": "", "init_state": 0}
    if idx0 + 3 > idx_end:
        return res
    lts1, lts2, sig_vec = vectors[idx0], vectors[idx0 + 1], vectors[idx0 + 2]

    # CFO residual entre LTS1 e LTS2 (separadas por 64 amostras)
    cfo_rad = np.angle(np.vdot(lts1[ACTIVE_BINS], lts2[ACTIVE_BINS])) / 64.0
    lts2_corr = lts2 * np.exp(-1j * cfo_rad * 64.0)

    # Estimativa de canal LS
    H = np.ones(64, dtype=np.complex64)
    for b, ref_val in zip(ACTIVE_BINS, LTS_FREQ[LTS_FREQ != 0]):
        H[b] = (lts1[b] + lts2_corr[b]) / (2.0 * ref_val)

    # Equalização e rastreio piloto do SIGNAL (símbolo 2, p_0 = +1)
    sig_eq = equalize_and_track(sig_vec, H, 2, cfo_rad, PILOT_SEQ[0])
    sig_bits = demodulate_symbol(sig_eq[DATA_BINS], "BPSK")
    sig_deint = deinterleave_symbol(sig_bits, 48, 1)
    sig_dec = viterbi_decode(sig_deint)

    # RATE transmitido R1..R4 com o LSB primeiro (como em frame_equalizer_impl.cc e signal_field.py):
    # BPSK 1/2 = 1101 -> 11. A leitura MSB-first dava 13 (16-QAM 3/4) e a modulação errada.
    rate_val = int(sig_dec[0] + sig_dec[1] * 2 + sig_dec[2] * 4 + sig_dec[3] * 8)
    parity = int(np.sum(sig_dec[:17]) % 2)
    if rate_val not in MCS_TABLE or parity != sig_dec[17]:
        return res

    length = sum(int(sig_dec[5 + b]) << b for b in range(12))
    if length == 0:
        return res

    enc_id, mcs_name, mod, n_bpsc, n_cbps, n_dbps, rate_str = MCS_TABLE[rate_val]
    res.update(signal_ok=1, encoding=enc_id, length=length)
    n_sym = (16 + 8 * length + 6 + n_dbps - 1) // n_dbps
    if idx0 + 3 + n_sym > idx_end:
        res["truncada"] = 1
        return res

    coded_bits = []
    for s_idx in range(n_sym):
        sym_eq = equalize_and_track(
            vectors[idx0 + 3 + s_idx], H, 3 + s_idx, cfo_rad, PILOT_SEQ[(s_idx + 1) % 127]
        )
        b_demod = demodulate_symbol(sym_eq[DATA_BINS], mod)
        b_deint = deinterleave_symbol(b_demod, n_cbps, n_bpsc)
        coded_bits.append(b_deint)

    all_coded = np.concatenate(coded_bits)
    depunc = depuncture(all_coded, rate_str)
    # Só SERVICE + PSDU + 6 tail bits: o codificador volta ao estado 0 no fim da cauda;
    # os bits de pad que se seguem são baralhados e não terminam a treliça.
    n_info = 16 + 8 * length + 6
    vit_bits = viterbi_decode(depunc[:2 * n_info])

    first7 = tuple(int(x) for x in vit_bits[:7])
    init_state = SCRAMBLER_LUT.get(first7, 0)
    if init_state == 0:
        return res

    descrambled = descramble(vit_bits[:16 + 8 * length], init_state)
    if np.all(descrambled[:16] == 0):
        res["service_ok"] = 1

    psdu = bits_to_bytes(descrambled[16 : 16 + 8 * length])
    if len(psdu) >= 14:
        calc_crc = zlib.crc32(psdu[:-4]) & 0xFFFFFFFF
        recv_crc = int.from_bytes(psdu[-4:], "little")
        if calc_crc == recv_crc:
            res.update(crc_ok=1, fcs=f"{calc_crc:08x}", init_state=init_state)
    return res


def load_frame_starts(path):
    """Lê inicios_<amostra>.csv (bloco WiFi Frame Index Logger): uma linha por tag wifi_start."""
    with open(path, newline="", encoding="utf-8") as f:
        return [{"frame_id": int(r["frame_id"]), "vec_idx": int(r["vec_idx"]),
                 "freq_offset_hz": float(r["freq_offset_hz"])} for r in csv.DictReader(f)]


def load_gr_packets(path):
    """Lê telemetria_<amostra>.csv: uma linha por PDU com CRC OK no WiFi Decode MAC, por ordem."""
    with open(path, newline="", encoding="utf-8") as f:
        return [{"pkt_id": int(r["pkt_id"]), "encoding": int(r["encoding"]),
                 "frame_bytes": int(r["frame_bytes"]), "subtype": r["subtype"],
                 "freq_offset_hz": float(r["freq_offset_hz"]),
                 "fcs": r.get("fcs_hex", "") or ""} for r in csv.DictReader(f)]


def match_gr_to_frames(frames, gr_pkts, tol_hz):
    """Associa cada PDU do GNU Radio à sua trama (tag wifi_start).

    O 'frequency offset' da PDU é o valor da tag wifi_start do Sync Long x bw/(2*pi)
    (frame_equalizer_impl.cc), por isso é igual ao freq_offset_hz do logger da mesma trama.
    As PDU saem pela mesma ordem das tramas, logo a procura avança sempre para a frente.
    """
    gr_of_frame = {}
    sem_par = []
    j = 0
    for pkt in gr_pkts:
        k = j
        while k < len(frames) and abs(frames[k]["freq_offset_hz"] - pkt["freq_offset_hz"]) > tol_hz:
            k += 1
        if k == len(frames):
            sem_par.append(pkt["pkt_id"])
            continue
        gr_of_frame[frames[k]["frame_id"]] = pkt
        j = k + 1
    return gr_of_frame, sem_par


def count_gr_signal_ok(log_path):
    """N.º de tramas com SIGNAL válido no GNU Radio (tags 'encoding' do Frame Equalizer no Tag Debug)."""
    if not os.path.exists(log_path):
        return -1
    with open(log_path, encoding="utf-8", errors="ignore") as f:
        return sum(1 for line in f if "Key: encoding" in line)


def process_recording(name, vec_path, starts_csv, telem_csv, log_path, out_csv, tol_hz):
    for p in (vec_path, starts_csv, telem_csv):
        if not os.path.exists(p):
            print(f"[{name}] Ficheiro não encontrado: {p}")
            return None

    vectors = np.fromfile(vec_path, dtype=np.complex64).reshape(-1, 64)
    frames = load_frame_starts(starts_csv)
    gr_pkts = load_gr_packets(telem_csv)
    gr_of_frame, sem_par = match_gr_to_frames(frames, gr_pkts, tol_hz)

    st = {"name": name, "tramas": len(frames), "signal_ok_py": 0,
          "signal_ok_gr": count_gr_signal_ok(log_path), "truncadas_py": 0,
          "service_ok": 0, "crc_ok_py": 0, "crc_ok_gr": len(gr_pkts),
          "ambos": 0, "so_gr": 0, "so_py": 0, "nenhum": 0,
          "gr_sem_par": len(sem_par), "fcs_diferente": 0, "scrambler_states": []}

    with open(out_csv, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["frame_id", "vec_idx", "freq_offset_hz", "py_signal_ok", "py_encoding",
                    "py_length", "py_truncada", "py_crc_ok", "py_fcs", "gr_crc_ok", "gr_pkt_id",
                    "gr_encoding", "gr_frame_bytes", "gr_subtype", "gr_fcs", "categoria"])
        for n, fr in enumerate(frames):
            idx_end = frames[n + 1]["vec_idx"] if n + 1 < len(frames) else len(vectors)
            r = decode_frame(vectors, fr["vec_idx"], min(idx_end, len(vectors)))
            g = gr_of_frame.get(fr["frame_id"])
            gr_ok = 1 if g else 0

            st["signal_ok_py"] += r["signal_ok"]
            st["truncadas_py"] += r["truncada"]
            st["service_ok"] += r["service_ok"]
            st["crc_ok_py"] += r["crc_ok"]
            if r["crc_ok"]:
                st["scrambler_states"].append(r["init_state"])
            cat = {(1, 1): "ambos", (0, 1): "so_gr", (1, 0): "so_py", (0, 0): "nenhum"}[(r["crc_ok"], gr_ok)]
            st[cat] += 1
            if cat == "ambos" and g["fcs"] and g["fcs"] != r["fcs"]:
                st["fcs_diferente"] += 1

            w.writerow([fr["frame_id"], fr["vec_idx"], repr(fr["freq_offset_hz"]), r["signal_ok"],
                        r["encoding"], r["length"], r["truncada"], r["crc_ok"], r["fcs"], gr_ok,
                        g["pkt_id"] if g else "", g["encoding"] if g else "",
                        g["frame_bytes"] if g else "", g["subtype"] if g else "",
                        g["fcs"] if g else "", cat])
    return st


def main():
    parser = argparse.ArgumentParser(description="Comparação alinhada trama a trama: Python vs GNU Radio")
    parser.add_argument("--amostras", nargs="+", default=["sim", "s36", "s100", "s6"])
    parser.add_argument("--tol-hz", type=float, default=0.06,
                        help="tolerância no freq_offset_hz (0,06 Hz cobre o arredondamento antigo a 0,1 Hz)")
    args = parser.parse_args()

    base_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
    w7 = f"{base_dir}/week07"
    os.makedirs(f"{w7}/notes", exist_ok=True)
    os.makedirs(f"{w7}/figures", exist_ok=True)

    results = []
    hdr = ["Amostra", "Tramas", "SIG Py", "SIG GR", "CRC Py", "CRC GR", "Ambos", "Só GR", "Só Py", "Nenhum", "GR s/par", "FCS dif"]
    print(" | ".join(f"{h:>8}" for h in hdr))
    print("-" * 125)
    for name in args.amostras:
        st = process_recording(
            name,
            f"{w7}/data/vetores_{name}.bin",
            f"{w7}/notes/inicios_{name}.csv",
            f"{w7}/notes/telemetria_{name}.csv",
            f"{w7}/data/run_decode_{name}.log",
            f"{w7}/notes/alinhamento_{name}.csv",
            args.tol_hz,
        )
        if st:
            results.append(st)
            vals = [name, st["tramas"], st["signal_ok_py"], st["signal_ok_gr"], st["crc_ok_py"], st["crc_ok_gr"],
                    st["ambos"], st["so_gr"], st["so_py"], st["nenhum"], st["gr_sem_par"], st["fcs_diferente"]]
            print(" | ".join(f"{v:>8}" for v in vals))
    if not results:
        return

    summary_csv = f"{w7}/notes/resumo_payload_sec28_alinhado.csv"
    cols = ["tramas", "signal_ok_py", "signal_ok_gr", "truncadas_py", "service_ok", "crc_ok_py", "crc_ok_gr",
            "ambos", "so_gr", "so_py", "nenhum", "gr_sem_par", "fcs_diferente"]
    with open(summary_csv, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["amostra"] + cols)
        for st in results:
            w.writerow([st["name"]] + [st[c] for c in cols])

    real_samples = [r for r in results if r["name"] != "sim"]
    if real_samples:
        fig, axes = plt.subplots(1, len(real_samples), figsize=(14, 4), sharey=True, squeeze=False)
        axes = axes[0]
        fig.suptitle("Week 07 - Estados Iniciais do Scrambler Deduzidos do Campo SERVICE (1..127)", fontweight="bold")
        for ax, st in zip(axes, real_samples):
            ax.hist(st["scrambler_states"], bins=16, range=(1, 128), edgecolor="black", alpha=0.8)
            ax.set_title(f"Canal {st['name']} (n={len(st['scrambler_states'])})")
            ax.set_xlabel("Estado inicial LFSR (1..127)")
            ax.grid(True, linestyle="--", alpha=0.5)
        axes[0].set_ylabel("N.º de tramas válidas")
        plt.tight_layout()
        plt.savefig(f"{w7}/figures/week07_scrambler_estados.png", dpi=150)
        plt.close()

    fig, ax = plt.subplots(figsize=(10, 4.8))
    x = np.arange(len(results))
    wd = 0.26
    series = [("ambos", "CRC OK em ambos"), ("so_gr", "CRC OK só no GNU Radio"), ("so_py", "CRC OK só no Python")]
    for k, (key, label) in enumerate(series):
        bars = ax.bar(x + (k - 1) * wd, [r[key] for r in results], width=wd, label=label)
        ax.bar_label(bars, fontsize=8, padding=2)
    ax.set_xticks(x)
    ax.set_xticklabels([f"{r['name']}\n{r['tramas']} tramas" for r in results])
    ax.set_ylabel("Número de tramas")
    ax.set_title("Week 07 - Payload CRC-32: Python vs GNU Radio no mesmo conjunto de tramas", fontweight="bold")
    ax.legend(loc="upper right", fontsize=8)
    ax.grid(True, axis="y", linestyle="--", alpha=0.5)
    plt.tight_layout()
    plt.savefig(f"{w7}/figures/week07_validacao_crc_alinhada.png", dpi=150)
    plt.close()
    print(f"\nResumo: {summary_csv}")
    print("Figuras: week07_validacao_crc_alinhada.png, week07_scrambler_estados.png")


if __name__ == "__main__":
    main()
