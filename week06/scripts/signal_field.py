#!/usr/bin/env python3
"""Codificador/descodificador do campo SIGNAL do 802.11a (week06).

Replica a logica de frame_equalizer_impl.cc:
  equalize (BPSK) -> deinterleave -> Viterbi (BPSK 1/2) -> parse_signal.
Entrada: vetor de 64 subportadoras do simbolo SIGNAL ja equalizado pelo LTS
(ordem FFT-shift: indice = k + 32), ex.: X[:, 0] do comparacao_constelacao.py.
"""
import numpy as np

# subportadoras (indices FFT-shift = k+32)
IDX_PIL = np.array([11, 25, 39, 53])            # k = -21,-7,+7,+21
PIL_V = np.array([1, 1, 1, -1])
KS = [k for k in range(-26, 27) if k != 0 and k not in (-21, -7, 7, 21)]
IDX_DAT = np.array([k + 32 for k in KS])        # 48 portadoras de dados

# tabela RATE (r com R1 = bit 0, como em parse_signal) -> (encoding, mod, NDBPS, Mb/s 20 MHz)
RATE = {11: (0, 'BPSK 1/2', 24, 6), 15: (1, 'BPSK 3/4', 36, 9),
        10: (2, 'QPSK 1/2', 48, 12), 14: (3, 'QPSK 3/4', 72, 18),
        9: (4, '16QAM 1/2', 96, 24), 13: (5, '16QAM 3/4', 144, 36),
        8: (6, '64QAM 2/3', 192, 48), 12: (7, '64QAM 3/4', 216, 54)}

PERM = np.array([3 * (i % 16) + i // 16 for i in range(48)])  # interleaver BPSK


# 133 e 171 (octal) da norma: taps em x_n, x_{n-2}, x_{n-3}, x_{n-5}, x_{n-6} (A) e
# x_n, x_{n-1}, x_{n-2}, x_{n-3}, x_{n-6} (B). Com o bit mais recente no LSB do estado,
# as mascaras sao os polinomios invertidos: 0o155 e 0o117.
G0, G1 = 0o155, 0o117


def _par(x):
    return bin(x).count('1') & 1


def conv_encode(bits):
    """K=7, g0=133, g1=171 (octal), taxa 1/2, estado inicial 0."""
    g0, g1, s, out = G0, G1, 0, []
    for b in bits:
        s = ((s << 1) | int(b)) & 0x7F
        out += [_par(s & g0), _par(s & g1)]
    return np.array(out, dtype=np.uint8)


def viterbi(coded, nbits):
    """Viterbi de decisao dura; coded tem 2*nbits bits."""
    g0, g1 = G0, G1
    INF = 10 ** 9
    pm = np.full(64, INF)
    pm[0] = 0
    back = np.zeros((nbits, 64), dtype=np.int16)
    bit_in = np.zeros((nbits, 64), dtype=np.uint8)
    for t in range(nbits):
        r0, r1 = coded[2 * t], coded[2 * t + 1]
        npm = np.full(64, INF)
        for s in range(64):
            if pm[s] >= INF:
                continue
            for b in (0, 1):
                full = ((s << 1) | b) & 0x7F
                ns = full & 0x3F
                m = pm[s] + (_par(full & g0) != r0) + (_par(full & g1) != r1)
                if m < npm[ns]:
                    npm[ns] = m
                    back[t, ns] = s
                    bit_in[t, ns] = b
        pm = npm
    s = 0                      # SIGNAL termina com 6 zeros -> estado final 0
    out = np.zeros(nbits, dtype=np.uint8)
    for t in range(nbits - 1, -1, -1):
        out[t] = bit_in[t, s]
        s = back[t, s]
    return out


def build_signal_bits(rate_r, length):
    """24 bits: RATE(4, bit0 primeiro), reservado, LENGTH(12 LSB), paridade, cauda."""
    b = [(rate_r >> i) & 1 for i in range(4)] + [0] + [(length >> i) & 1 for i in range(12)]
    b.append(sum(b) & 1)
    return np.array(b + [0] * 6, dtype=np.uint8)


def modulate_signal(bits24):
    """bits -> 48 coded -> interleave -> BPSK (1 -> +1, 0 -> -1) -> 64 portadoras."""
    c = conv_encode(bits24)
    inter = np.zeros(48, dtype=np.uint8)
    inter[PERM] = c            # inverso de d_deinterleaved[i] = rx[PERM[i]]
    X = np.zeros(64, dtype=complex)
    X[IDX_DAT] = 2.0 * inter - 1
    X[IDX_PIL] = PIL_V         # polaridade p0 = +1
    return X


def parse_signal(bits):
    """Igual a parse_signal() do C++. Devolve dict ou None."""
    r = sum(int(bits[i]) << i for i in range(4))
    length = sum(int(bits[i]) << (i - 5) for i in range(5, 17))
    par = 0
    for i in range(17):
        par ^= int(bits[i])
    if par != int(bits[17]):
        return None
    if r not in RATE:
        return None
    enc, mod, ndbps, mbps = RATE[r]
    nsym = int(np.ceil((16 + 8 * length + 6) / ndbps))
    return dict(r=r, encoding=enc, mod=mod, mbps=mbps, length=length, nsym=nsym,
                reserved=int(bits[4]), tail_ok=not np.any(bits[18:24]))


def decode_signal(X0):
    """X0: 64 subportadoras (ja equalizadas pelo LTS). Corrige fase pelos pilotos."""
    ph = np.angle(np.sum(X0[IDX_PIL] * PIL_V))
    Xc = X0 * np.exp(-1j * ph)
    soft = Xc[IDX_DAT].real
    hard = (soft > 0).astype(np.uint8)          # decisao dura, como o bloco
    deint = hard[PERM]                           # d_deinterleaved[i] = rx[PERM[i]]
    bits = viterbi(deint, 24)
    res = parse_signal(bits)
    evm = float(np.mean((np.abs(soft) - 1) ** 2 + Xc[IDX_DAT].imag ** 2))
    return res, evm, bits


if __name__ == '__main__':
    # teste INDEPENDENTE do codificador (o ida-e-volta sozinho nao detecta polinomios trocados):
    # resposta ao impulso da norma: A = 1011011 (133 octal), B = 1111001 (171 octal)
    _o = [int(x) for x in conv_encode([1, 0, 0, 0, 0, 0, 0])]
    assert _o[0::2] == [1, 0, 1, 1, 0, 1, 1] and _o[1::2] == [1, 1, 1, 1, 0, 0, 1], _o
    print('codificador: resposta ao impulso igual a da norma (133/171)')
    imp = conv_encode([1, 0, 0, 0, 0, 0, 0])      # resposta ao impulso = 133 e 171 octal
    assert ''.join(map(str, imp[0::2])) == '1011011' and ''.join(map(str, imp[1::2])) == '1111001'
    rng = np.random.default_rng(1)
    ok = tot = 0
    for r in RATE:
        for length in (14, 32, 100, 1500, 4095):
            for snr_db in (30, 10, 6):
                X = modulate_signal(build_signal_bits(r, length))
                sig = 10 ** (-snr_db / 20)
                n = sig * (rng.normal(size=64) + 1j * rng.normal(size=64)) / np.sqrt(2)
                rot = np.exp(1j * rng.uniform(-0.3, 0.3))
                res, evm, _ = decode_signal((X + n) * rot)
                tot += 1
                good = res is not None and res['r'] == r and res['length'] == length
                if snr_db == 30:
                    assert good, (r, length, res)
                ok += good
    print(f'self-test: {ok}/{tot} corretos (30 dB: 100% obrigatorio)')
    print(decode_signal(modulate_signal(build_signal_bits(11, 100)))[0])