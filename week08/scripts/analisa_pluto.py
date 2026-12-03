"""Week 08 - Análise das corridas do ADALM-PLUTO (telemetria v2 + logs).

Uso (a partir de week08/scripts/):
  python3 analisa_pluto.py --tags hotspot_g40 week07
  python3 analisa_pluto.py --tags h_g10 h_g20 h_g30 h_g40 h_g50 h_g60 h_g70 --varrimento ganho --prefixo ganho
  python3 analisa_pluto.py --tags h_d1m h_d3m h_d6m h_d10m --varrimento distancia --mac-cliente aa:bb:.. --pings 600 --prefixo distancia
  python3 analisa_pluto.py --tags hotspot_g40 --mac-ap aa:.. --mac-cliente bb:.. --fc 2.437e9

Para cada tag lê week08/notes/telemetria_pluto_<tag>.csv e week08/data/run_pluto_<tag>.log.
A tag especial "week07" usa week07/notes/telemetria_pluto.csv e week07/data/run_pluto.log (referência).
"""
import argparse
import csv
import os
import re
from collections import Counter, defaultdict

import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

AQUI = os.path.dirname(os.path.abspath(__file__))
BASE = os.path.abspath(os.path.join(AQUI, "..", ".."))
W8 = os.path.join(BASE, "week08")
ENC = ["BPSK 1/2", "BPSK 3/4", "QPSK 1/2", "QPSK 3/4", "16-QAM 1/2", "16-QAM 3/4", "64-QAM 2/3", "64-QAM 3/4"]
MBPS = [6, 9, 12, 18, 24, 36, 48, 54]
SUBTIPOS = ["Beacon", "ProbeResp", "ProbeReq", "Action", "RTS", "CTS", "ACK", "BlockAck", "BlockAckReq",
            "Data", "QoS_Data", "Null", "QoS_Null"]


def caminhos(tag):
    if tag == "week07":
        return (os.path.join(BASE, "week07", "notes", "telemetria_pluto.csv"),
                os.path.join(BASE, "week07", "data", "run_pluto.log"))
    return (os.path.join(W8, "notes", f"telemetria_pluto_{tag}.csv"),
            os.path.join(W8, "data", f"run_pluto_{tag}.log"))


def fc_da_tag(tag, fc_arg):
    if fc_arg:
        return fc_arg
    m = re.search(r"ch(\d+)", tag)
    if m:
        ch = int(m.group(1))
        if ch == 14:
            return 2484e6
        return (2407 + 5 * ch) * 1e6 if ch <= 13 else (5000 + 5 * ch) * 1e6
    return 2437e6


def ler_log(path):
    """SIGNAL válido (tags 'encoding' do Frame Equalizer no Tag Debug) e overflows ('O' do gr-iio)."""
    if not os.path.exists(path):
        return -1, -1
    sig, ovf = 0, 0
    with open(path, encoding="utf-8", errors="ignore") as f:
        for linha in f:
            if "Key: encoding" in linha:
                sig += 1
            s = linha.strip()
            if s and set(s) == {"O"}:
                ovf += len(s)
    return sig, ovf


def ler_telemetria(path):
    with open(path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        r["encoding"] = int(r["encoding"])
        r["snr_db"] = float(r["snr_db"])
        r["freq_offset_hz"] = float(r["freq_offset_hz"])
        r["t_s"] = float(r["t_s"]) if r.get("t_s") not in (None, "") else float("nan")
        for k in ("addr1", "addr2", "addr3", "ssid", "ds_channel"):
            r[k] = (r.get(k) or "").lower() if k.startswith("addr") else (r.get(k) or "")
    return rows


def mascara(mac_str, rotulos):
    if mac_str in rotulos:
        return rotulos[mac_str]
    return mac_str[:8] + ":xx:xx:xx" if mac_str else "?"


def analisar(tag, args):
    tel, log = caminhos(tag)
    if not os.path.exists(tel):
        print(f"[{tag}] não encontrei {tel}")
        return None
    rows = ler_telemetria(tel)
    if args.so_macs:
        ms = {m.lower() for m in args.so_macs}
        rows = [r for r in rows if r["addr1"] in ms or r["addr2"] in ms]
    sig, ovf = ler_log(log)
    fc = fc_da_tag(tag, args.fc)
    dur = np.nanmax([r["t_s"] for r in rows]) if rows and not np.isnan(rows[-1]["t_s"]) else args.duracao
    n = len(rows)
    sub = Counter(r["subtype"] for r in rows)
    typ = Counter(r["frame_type"] for r in rows)
    enc = Counter(r["encoding"] for r in rows)
    snr = np.array([r["snr_db"] for r in rows]) if rows else np.array([np.nan])
    cfo = np.array([r["freq_offset_hz"] for r in rows]) if rows else np.array([np.nan])

    # RTS seguido de CTS dirigido ao emissor do RTS (limitação apontada na sec. 3 do artigo)
    rts = rts_cts = 0
    for a, b in zip(rows, rows[1:] + [None]):
        if a["subtype"] == "RTS":
            rts += 1
            if b is not None and b["subtype"] == "CTS" and a["addr2"] and b["addr1"] == a["addr2"]:
                rts_cts += 1

    # Beacons por BSSID e intervalo entre Beacons (nominal 102,4 ms)
    bcn = defaultdict(list)
    for r in rows:
        if r["subtype"] == "Beacon" and r["addr3"]:
            bcn[r["addr3"]].append(r["t_s"])
    bcn_int = [np.median(np.diff(t)) * 1e3 for t in bcn.values() if len(t) > 2]

    mc, ma = (args.mac_cliente or "").lower(), (args.mac_ap or "").lower()
    res = {
        "tag": tag, "fc_mhz": fc / 1e6, "duracao_s": round(float(dur), 2) if dur else "",
        "signal_ok_gr": sig, "crc_ok": n,
        "razao_crc_signal": round(n / sig, 3) if sig and sig > 0 else "",
        "tramas_min": round(60 * n / dur, 1) if dur else "",
        "overflows": ovf,
        "mgmt": typ.get("Management", 0), "ctrl": typ.get("Control", 0), "dados": typ.get("Data", 0),
        "snr_med_db": round(float(np.median(snr)), 2), "cfo_med_hz": round(float(np.median(cfo)), 1),
        "cfo_med_ppm": round(float(np.median(cfo)) / fc * 1e6, 2),
        "n_emissores": len({r["addr2"] for r in rows if r["addr2"]}),
        "rts": rts, "rts_com_cts": rts_cts, "bssids_beacon": len(bcn),
        "beacon_intervalo_med_ms": round(float(np.median(bcn_int)), 1) if bcn_int else "",
    }
    for s in SUBTIPOS:
        res[f"n_{s}"] = sub.get(s, 0)
    for e in range(8):
        res[f"enc{e}"] = enc.get(e, 0)
    if mc:
        res["para_cliente"] = sum(r["addr1"] == mc for r in rows)
        res["ack_para_cliente"] = sum(r["addr1"] == mc and r["subtype"] in ("ACK", "BlockAck") for r in rows)
        res["do_cliente"] = sum(r["addr2"] == mc for r in rows)
        s_c = [r["snr_db"] for r in rows if r["addr1"] == mc and r["subtype"] in ("ACK", "BlockAck")]
        res["snr_ack_cliente_db"] = round(float(np.median(s_c)), 2) if s_c else ""
        if args.pings:
            res["razao_ack_ping"] = round(res["ack_para_cliente"] / args.pings, 3)
    if ma:
        res["do_ap"] = sum(r["addr2"] == ma for r in rows)
        res["beacons_ap"] = sum(r["subtype"] == "Beacon" and r["addr2"] == ma for r in rows)
    res["_rows"] = rows
    return res


def fig_tipos(resultados, nome):
    fig, axes = plt.subplots(1, 2, figsize=(14, 4.8))
    subs = [s for s in SUBTIPOS if any(r[f"n_{s}"] for r in resultados)]
    x = np.arange(len(subs))
    wd = 0.8 / len(resultados)
    for k, r in enumerate(resultados):
        tot = max(r["crc_ok"], 1)
        axes[0].bar(x + (k - (len(resultados) - 1) / 2) * wd, [100 * r[f"n_{s}"] / tot for s in subs], wd,
                    label=f"{r['tag']} (n={r['crc_ok']})")
    axes[0].set_xticks(x)
    axes[0].set_xticklabels(subs, rotation=30, ha="right")
    axes[0].set_ylabel("% das tramas com CRC OK")
    axes[0].set_title("Tipo/subtipo MAC")
    axes[0].legend(fontsize=8)
    axes[0].grid(True, axis="y", ls="--", alpha=0.5)
    x = np.arange(8)
    for k, r in enumerate(resultados):
        tot = max(r["crc_ok"], 1)
        axes[1].bar(x + (k - (len(resultados) - 1) / 2) * wd, [100 * r[f"enc{e}"] / tot for e in range(8)], wd,
                    label=r["tag"])
    axes[1].set_xticks(x)
    axes[1].set_xticklabels([f"{e}\n{m} Mb/s" for e, m in zip(ENC, MBPS)], fontsize=7)
    axes[1].set_ylabel("% das tramas com CRC OK")
    axes[1].set_title("Modulação e codificação (campo SIGNAL)")
    axes[1].grid(True, axis="y", ls="--", alpha=0.5)
    fig.suptitle("Week 08 - Tramas descodificadas pelo ADALM-PLUTO", fontweight="bold")
    plt.tight_layout()
    out = os.path.join(W8, "figures", f"week08_tipos_mcs_{nome}.png")
    plt.savefig(out, dpi=150)
    plt.close()
    return out


def fig_snr_cfo(resultados, nome):
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.2))
    for r in resultados:
        rows = r["_rows"]
        if not rows:
            continue
        axes[0].hist([x["snr_db"] for x in rows], bins=30, histtype="step", lw=1.5, label=r["tag"])
        axes[1].hist([x["freq_offset_hz"] / (r["fc_mhz"] * 1e6) * 1e6 for x in rows], bins=40, histtype="step",
                     lw=1.5, label=f"{r['tag']} (mediana {r['cfo_med_ppm']} ppm)")
    axes[0].set_xlabel("SNR estimada pelo Frame Equalizer (dB)")
    axes[1].set_xlabel("Desvio de frequência (ppm de f_c)")
    for a in axes:
        a.set_ylabel("N.º de tramas")
        a.grid(True, ls="--", alpha=0.5)
        a.legend(fontsize=8)
    fig.suptitle("Week 08 - SNR e CFO por trama", fontweight="bold")
    plt.tight_layout()
    out = os.path.join(W8, "figures", f"week08_snr_cfo_{nome}.png")
    plt.savefig(out, dpi=150)
    plt.close()
    return out


def fig_cfo_emissor(r, rotulos, min_tramas=5, top=8):
    por = defaultdict(list)
    for x in r["_rows"]:
        if x["addr2"]:
            por[x["addr2"]].append(x["freq_offset_hz"] / 1e3)
    sel = sorted([m for m in por if len(por[m]) >= min_tramas], key=lambda m: -len(por[m]))[:top]
    if not sel:
        return None, []
    linhas = []
    for m in sel:
        v = np.array(por[m])
        linhas.append([r["tag"], mascara(m, rotulos), len(v), round(float(np.median(v)), 3),
                       round(float(np.std(v)), 3), round(float(np.median(v)) * 1e3 / (r["fc_mhz"] * 1e6) * 1e6, 2)])
    fig, ax = plt.subplots(figsize=(max(6, 1.2 * len(sel) + 2), 4.5))
    ax.boxplot([por[m] for m in sel], showfliers=False)
    ax.set_xticks(range(1, len(sel) + 1))
    ax.set_xticklabels([f"{mascara(m, rotulos)}\n(n={len(por[m])})" for m in sel], fontsize=7, rotation=20)
    ax.set_ylabel("Desvio de frequência (kHz)")
    sec = ax.secondary_yaxis("right", functions=(lambda k: k * 1e3 / (r["fc_mhz"] * 1e6) * 1e6,
                                                 lambda p: p * (r["fc_mhz"] * 1e6) / 1e6 / 1e3))
    sec.set_ylabel("ppm")
    ax.set_title(f"Week 08 - CFO por emissor (addr2), {r['tag']}", fontweight="bold")
    ax.grid(True, axis="y", ls="--", alpha=0.5)
    plt.tight_layout()
    out = os.path.join(W8, "figures", f"week08_cfo_por_emissor_{r['tag']}.png")
    plt.savefig(out, dpi=150)
    plt.close()
    return out, linhas


def fig_varrimento(resultados, tipo, nome, args):
    padrao = r"_g(\d+(?:\.\d+)?)" if tipo == "ganho" else r"_d(\d+(?:[.p]\d+)?)m"
    pts = []
    for r in resultados:
        m = re.search(padrao, r["tag"])
        if m:
            pts.append((float(m.group(1).replace("p", ".")), r))
    pts.sort(key=lambda p: p[0])
    if not pts:
        print(f"Nenhuma tag com o padrão {padrao}")
        return None
    xs = [p[0] for p in pts]
    csv_out = os.path.join(W8, "notes", f"varrimento_{tipo}_{nome}.csv")
    fig, ax = plt.subplots(figsize=(8, 4.6))
    ax2 = ax.twinx()
    if tipo == "ganho":
        y1 = [p[1]["tramas_min"] for p in pts]
        y0 = [round(60 * p[1]["signal_ok_gr"] / p[1]["duracao_s"], 1) if p[1]["signal_ok_gr"] > 0 and p[1]["duracao_s"] else np.nan for p in pts]
        ax.plot(xs, y1, "o-", label="CRC OK (tramas/min)" + (" – só hotspot e portátil" if args.so_macs else ""))
        if not args.so_macs:      # o log conta todas as tramas, não só as filtradas
            ax.plot(xs, y0, "s--", label="SIGNAL válido (tramas/min)")
        ax.set_xlabel("Ganho RX do Pluto (dB)")
        ax.set_ylabel("Tramas por minuto")
        cols = ["ganho_db", "tramas_min", "signal_min", "snr_med_db", "overflows"]
        vals = [[x, a, b, p[1]["snr_med_db"], p[1]["overflows"]] for x, a, b, p in zip(xs, y1, y0, pts)]
    else:
        key = "razao_ack_ping" if args.pings else "ack_para_cliente"
        y1 = [p[1].get(key, np.nan) for p in pts]
        ax.plot(xs, y1, "o-", label="ACK/BlockAck para o cliente" + (" / pings" if args.pings else ""))
        ax.set_xlabel("Distância telemóvel (AP) - Pluto (m)")
        ax.set_ylabel("ACK/BlockAck por ping enviado" if args.pings else "N.º de ACK/BlockAck para o cliente")
        cols = ["distancia_m", key, "snr_med_db", "snr_ack_cliente_db"]
        vals = [[x, a, p[1]["snr_med_db"], p[1].get("snr_ack_cliente_db", "")] for x, a, p in zip(xs, y1, pts)]
    if tipo == "distancia" and args.mac_cliente:
        ax2.plot(xs, [p[1].get("snr_ack_cliente_db") or np.nan for p in pts], "^:", color="tab:red",
                 label="SNR mediana dos ACK para o cliente (dB)")
    else:
        ax2.plot(xs, [p[1]["snr_med_db"] for p in pts], "^:", color="tab:red", label="SNR mediana (dB)")
    ax2.set_ylabel("SNR mediana (dB)", color="tab:red")
    h1, l1 = ax.get_legend_handles_labels()
    h2, l2 = ax2.get_legend_handles_labels()
    ax.legend(h1 + h2, l1 + l2, fontsize=8, loc="best")
    ax.grid(True, ls="--", alpha=0.5)
    ax.set_title(f"Week 08 - Varrimento de {'distância' if tipo == 'distancia' else tipo}", fontweight="bold")
    plt.tight_layout()
    out = os.path.join(W8, "figures", f"week08_varrimento_{tipo}_{nome}.png")
    plt.savefig(out, dpi=150)
    plt.close()
    with open(csv_out, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(cols)
        w.writerows(vals)
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--tags", nargs="+", required=True)
    ap.add_argument("--prefixo", default=None, help="nome usado nos ficheiros de saída (por omissão, a 1.ª tag)")
    ap.add_argument("--fc", type=float, default=None, help="frequência central em Hz (por omissão, chNN da tag ou 2,437 GHz)")
    ap.add_argument("--mac-ap", default=None)
    ap.add_argument("--mac-cliente", default=None)
    ap.add_argument("--pings", type=int, default=None, help="n.º de pings enviados (varrimento de distância)")
    ap.add_argument("--duracao", type=float, default=None, help="duração em s se a telemetria não tiver t_s (week07)")
    ap.add_argument("--so-macs", nargs="+", default=None,
                    help="só conta tramas com addr1 ou addr2 nesta lista (ex.: MAC do portátil e do hotspot)")
    ap.add_argument("--varrimento", choices=["ganho", "distancia"], default=None)
    args = ap.parse_args()
    nome = args.prefixo or args.tags[0]
    for d in ("notes", "figures"):
        os.makedirs(os.path.join(W8, d), exist_ok=True)

    resultados = [r for r in (analisar(t, args) for t in args.tags) if r]
    if not resultados:
        return
    rotulos = {}
    if args.mac_ap:
        rotulos[args.mac_ap.lower()] = "AP (hotspot)"
    if args.mac_cliente:
        rotulos[args.mac_cliente.lower()] = "cliente"

    cols = [k for k in resultados[0] if not k.startswith("_")]
    for r in resultados[1:]:
        cols += [k for k in r if not k.startswith("_") and k not in cols]
    out_csv = os.path.join(W8, "notes", f"resumo_pluto_{nome}.csv")
    with open(out_csv, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(cols)
        for r in resultados:
            w.writerow([r.get(c, "") for c in cols])

    print(f"{'tag':>18} {'dur s':>7} {'SIG':>6} {'CRC':>6} {'/min':>7} {'ovf':>5} {'SNR':>6} {'CFO ppm':>8} {'RTS->CTS':>9}")
    for r in resultados:
        print(f"{r['tag']:>18} {str(r['duracao_s']):>7} {r['signal_ok_gr']:>6} {r['crc_ok']:>6} {str(r['tramas_min']):>7} "
              f"{r['overflows']:>5} {r['snr_med_db']:>6} {r['cfo_med_ppm']:>8} {r['rts_com_cts']:>4}/{r['rts']:<4}")
        if args.mac_cliente:
            print(f"{'':>18} cliente: {r['para_cliente']} tramas para, {r['do_cliente']} tramas de, "
                  f"{r['ack_para_cliente']} ACK/BlockAck para")
        if args.mac_ap:
            print(f"{'':>18} AP: {r['do_ap']} tramas com TA = AP, {r['beacons_ap']} Beacons")

    figs = [fig_tipos(resultados, nome), fig_snr_cfo(resultados, nome)]
    em_csv = os.path.join(W8, "notes", f"cfo_por_emissor_{nome}.csv")
    with open(em_csv, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["tag", "emissor", "n", "cfo_med_khz", "cfo_std_khz", "cfo_med_ppm"])
        for r in resultados:
            fg, linhas = fig_cfo_emissor(r, rotulos)
            w.writerows(linhas)
            if fg:
                figs.append(fg)
    if args.varrimento:
        figs.append(fig_varrimento(resultados, args.varrimento, nome, args))
    print("\nCSV:", out_csv, em_csv)
    print("Figuras:", *[os.path.basename(f) for f in figs if f])


if __name__ == "__main__":
    main()
