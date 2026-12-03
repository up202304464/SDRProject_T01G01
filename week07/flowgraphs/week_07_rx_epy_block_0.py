import csv
import os
import zlib
import pmt
from gnuradio import gr

class blk(gr.sync_block):
    """WiFi MAC & Payload Telemetry Block"""

    def __init__(self, csv_path="/mnt/c/Users/luisa/SDRProject_T01G01/week07/data/telemetria.csv"):
        gr.sync_block.__init__(
            self,
            name="WiFi MAC Telemetry",
            in_sig=None,
            out_sig=None
        )
        self.csv_path = csv_path
        self.pkt_count = 0
        self.message_port_register_in(pmt.intern("in"))
        self.set_msg_handler(pmt.intern("in"), self.handle_msg)

        os.makedirs(os.path.dirname(self.csv_path), exist_ok=True)
        self.file = open(self.csv_path, mode="w", newline="", encoding="utf-8")
        self.writer = csv.writer(self.file)
        self.writer.writerow([
            "pkt_id", "encoding", "frame_bytes", "mac_len_no_fcs",
            "frame_type", "subtype", "snr_db", "freq_offset_hz", "fcs_hex"
        ])
        self.file.flush()

    def _decode_frame_control(self, fc0):
        ftype = (fc0 >> 2) & 0x03
        subtype = (fc0 >> 4) & 0x0F
        if ftype == 0:
            names = {0: "AssocReq", 4: "ProbeReq", 5: "ProbeResp", 8: "Beacon", 11: "Auth", 12: "Deauth", 13: "Action"}
            return "Management", names.get(subtype, f"Sub_{subtype}")
        elif ftype == 1:
            names = {8: "BlockAckReq", 9: "BlockAck", 10: "PS-Poll", 11: "RTS", 12: "CTS", 13: "ACK"}
            return "Control", names.get(subtype, f"Sub_{subtype}")
        elif ftype == 2:
            names = {0: "Data", 4: "Null", 8: "QoS_Data", 12: "QoS_Null"}
            return "Data", names.get(subtype, f"Sub_{subtype}")
        return "Reserved", f"Sub_{subtype}"

    def handle_msg(self, msg):
        if not pmt.is_pair(msg):
            return
        meta = pmt.car(msg)
        data = bytes(pmt.u8vector_elements(pmt.cdr(msg)))
        self.pkt_count += 1

        meta_dict = pmt.to_python(meta) if pmt.is_dict(meta) else {}
        encoding = meta_dict.get("encoding", -1)
        frame_bytes = meta_dict.get("frame bytes", len(data) + 4)
        snr = round(float(meta_dict.get("snr", 0.0)), 2)
        cfo = float(meta_dict.get("frequency offset", 0.0))  # sem arredondar: chave de alinhamento

        ftype_str, subtype_str = self._decode_frame_control(data[0]) if len(data) > 0 else ("Unknown", "Unknown")

        self.writer.writerow([
            self.pkt_count, encoding, frame_bytes, len(data),
            ftype_str, subtype_str, snr, repr(cfo),
            f"{zlib.crc32(data) & 0xFFFFFFFF:08x}"  # FCS da trama (CRC-32 do MAC sem FCS)
        ])
        self.file.flush()

    def stop(self):
        self.file.close()
        return True

