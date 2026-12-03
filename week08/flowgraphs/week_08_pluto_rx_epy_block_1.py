import csv
import math
import os

import numpy as np
import pmt
from gnuradio import gr


class blk(gr.sync_block):
    """WiFi Frame Index Logger

    Ligado à saída da FFT (vetores de 64). Por cada tag 'wifi_start' do WiFi Sync Long
    escreve o índice do vetor (= LTS1 no vetores_<amostra>.bin) e o desvio de frequência
    em Hz, calculado como no frame_equalizer_impl.cc: valor_da_tag * bw / (2*pi).
    É o mesmo valor que sai como 'frequency offset' nas PDU do WiFi Decode MAC.
    """

    def __init__(self, csv_path="/tmp/inicios.csv", samp_rate=20e6):
        gr.sync_block.__init__(
            self,
            name="WiFi Frame Index Logger",
            in_sig=[(np.complex64, 64)],
            out_sig=None,
        )
        self.csv_path = csv_path
        self.samp_rate = samp_rate
        self.n_frames = 0
        self.key = pmt.intern("wifi_start")
        os.makedirs(os.path.dirname(self.csv_path), exist_ok=True)
        self.file = open(self.csv_path, mode="w", newline="", encoding="utf-8")
        self.writer = csv.writer(self.file)
        self.writer.writerow(["frame_id", "vec_idx", "freq_offset_hz"])
        self.file.flush()

    def work(self, input_items, output_items):
        n_in = len(input_items[0])
        tags = self.get_tags_in_window(0, 0, n_in, self.key)
        for t in tags:
            self.n_frames += 1
            cfo_hz = pmt.to_double(t.value) * self.samp_rate / (2 * math.pi)
            self.writer.writerow([self.n_frames, t.offset, repr(cfo_hz)])
        if tags:
            self.file.flush()
        return n_in

    def stop(self):
        self.file.close()
        return True
