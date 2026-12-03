import csv
import os
import time
import zlib

import pmt
from gnuradio import gr

MGMT = {0: "AssocReq", 1: "AssocResp", 2: "ReassocReq", 3: "ReassocResp", 4: "ProbeReq",
        5: "ProbeResp", 8: "Beacon", 10: "Disassoc", 11: "Auth", 12: "Deauth", 13: "Action"}
CTRL = {8: "BlockAckReq", 9: "BlockAck", 10: "PS-Poll", 11: "RTS", 12: "CTS", 13: "ACK"}
DATA = {0: "Data", 4: "Null", 8: "QoS_Data", 12: "QoS_Null"}


def mac(b):
    return ":".join(f"{x:02x}" for x in b) if len(b) == 6 else ""


class blk(gr.sync_block):
    """WiFi MAC Telemetry v2 (week08)

    Recebe as PDU do WiFi Decode MAC (só tramas com CRC-32 OK, sem FCS) e escreve uma linha
    por trama: tempo desde o arranque, encoding, tamanhos, tipo/subtipo, endereços MAC
    (addr1 = RA, addr2 = TA, addr3), SSID e canal (DS Parameter Set) de Beacons e
    Probe Responses, SNR, desvio de frequência (Hz) e FCS recalculada (como na week07).
    """

    def __init__(self, csv_path="/tmp/telemetria_v2.csv"):
        gr.sync_block.__init__(self, name="WiFi MAC Telemetry v2", in_sig=None, out_sig=None)
        self.n = 0
        self.t0 = time.time()
        self.message_port_register_in(pmt.intern("in"))
        self.set_msg_handler(pmt.intern("in"), self.handle_msg)
        os.makedirs(os.path.dirname(csv_path), exist_ok=True)
        self.f = open(csv_path, "w", newline="", encoding="utf-8")
        self.w = csv.writer(self.f)
        self.w.writerow(["pkt_id", "t_s", "encoding", "frame_bytes", "mac_len_no_fcs",
                         "frame_type", "subtype", "addr1", "addr2", "addr3",
                         "ssid", "ds_channel", "snr_db", "freq_offset_hz", "fcs_hex"])
        self.f.flush()

    @staticmethod
    def _ies(body):
        ssid, ch, i = "", "", 0
        while i + 2 <= len(body):
            eid, ln = body[i], body[i + 1]
            val = body[i + 2:i + 2 + ln]
            if eid == 0:
                ssid = val.decode("utf-8", "replace").replace(",", " ")
            elif eid == 3 and ln == 1:
                ch = val[0]
            i += 2 + ln
        return ssid, ch

    def handle_msg(self, msg):
        if not pmt.is_pair(msg):
            return
        meta = pmt.to_python(pmt.car(msg)) if pmt.is_dict(pmt.car(msg)) else {}
        d = bytes(pmt.u8vector_elements(pmt.cdr(msg)))
        if len(d) < 10:
            return
        self.n += 1
        ft, st = (d[0] >> 2) & 3, (d[0] >> 4) & 15
        tname, table = {0: ("Management", MGMT), 1: ("Control", CTRL), 2: ("Data", DATA)}.get(ft, ("Reserved", {}))
        sname = table.get(st, f"Sub_{st}")
        a1 = mac(d[4:10])
        a2 = mac(d[10:16])
        a3 = mac(d[16:22]) if ft != 1 else ""
        ssid, ch = "", ""
        if ft == 0 and st in (5, 8) and len(d) > 36:   # IEs depois de 24 B de cabeçalho + 12 B fixos
            ssid, ch = self._ies(d[36:])
        fcs = f"{zlib.crc32(d) & 0xFFFFFFFF:08x}"
        self.w.writerow([self.n, round(time.time() - self.t0, 4), meta.get("encoding", -1),
                         meta.get("frame bytes", len(d) + 4), len(d), tname, sname, a1, a2, a3,
                         ssid, ch, round(float(meta.get("snr", 0.0)), 2),
                         repr(float(meta.get("frequency offset", 0.0))), fcs])
        self.f.flush()

    def stop(self):
        self.f.close()
        return True
