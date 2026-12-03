# Plano da Week 8 – Descodificação (sec. 2.8) e interoperabilidade com um AP real

Grupo T01G01 · preparado a 3 de dezembro de 2026 · apresentação final: segunda-feira, 7 de dezembro

## ⚡ Roteiro de HOJE (hotspot do telemóvel a 2,4 GHz) – lê isto primeiro

Decisão: **sem 5 GHz** (o Pluto fica de fábrica). O "AP real" é o **hotspot do telemóvel a 2,4 GHz**. A E3 (5 GHz) sai do plano; tudo o resto mantém-se e fica mais simples porque controlamos o AP e o cliente.

Já está tudo criado no repositório (não mexe na week07):

| Ficheiro | O que é |
|---|---|
| `week08/flowgraphs/week_08_pluto_rx.grc` | cópia do `week_07_pluto_rx` com: parâmetros `tag` e `g0` na linha de comandos, slider `gain` 0–70 dB ligado ao Pluto, saídas todas em `week08/`, telemetria v2, Frame Index Logger (desativado), File Sink de vetores (desativado, já não aponta para a week05) e File Sink de IQ bruto para `~/capturas` (desativado) |
| `week08/flowgraphs/week_08_pluto_rx_epy_block_0.py` | WiFi MAC Telemetry v2 (tempo, addr1/2/3, SSID, canal, SNR, CFO, FCS) |
| `week08/scripts/analisa_pluto.py` | resumo por corrida, tipos/MCS, SNR/CFO, CFO por emissor, RTS→CTS, varrimentos de ganho e distância |
| `week08/scripts/valida_pluto_py_vs_gr.py` | descodificador Python da week07 vs GNU Radio em sinal do Pluto |
| `week08/scripts/ber_pre_viterbi.py` | BER antes do Viterbi em tramas com CRC OK (sec. 2.8) |
| `week08/scripts/rajada_iq.py` | rajadas no tempo e intervalos (SIFS) a partir do IQ bruto |

Testes feitos com dados da week07: `ber_pre_viterbi.py` dá 771/771 tramas sem erros na simulação e, no canal 36, **164 das 642 tramas com CRC OK tinham erros antes do Viterbi (BER codificado até 4,2 %)**; `valida_pluto_py_vs_gr.py` reproduz os 640 "ambos" do s36; `rajada_iq.py` encontra as 772 tramas da simulação com 76,3 µs cada (= 16 µs de preâmbulo + 4 µs SIGNAL + 14 símbolos de dados) e intervalo de 24,8 µs. O flowgraph foi gerado por script e não pôde ser aberto aqui no GRC: **abre-o primeiro no GRC e carrega em "Generate"** para confirmar que carrega sem erros.

### Passo 0 – Preparar (15 min)
1. Telemóvel: hotspot em **2,4 GHz**. Se o telemóvel deixar, sem palavra-passe (rede aberta) durante as medições: assim o Wireshark mostra os pings como ICMP. Com WPA2 também funciona, só que o payload aparece cifrado.
2. Portátil ligado ao hotspot. No PowerShell: `netsh wlan show interfaces` → anotar **Canal**, **BSSID** (= MAC do hotspot, `--mac-ap`), **Endereço físico** (= MAC do portátil, `--mac-cliente`) e **Tipo de rádio**. Desligar "endereços de hardware aleatórios" nessa rede, se estiver ligado. `ipconfig` → anotar o **Gateway** (IP do telemóvel, para o ping).
3. Pluto no WSL (secção 1.1), `iio_info -s`.
4. `cd /mnt/c/Users/luisa/SDRProject_T01G01/week08/flowgraphs`, abrir `week_08_pluto_rx.grc` no GRC, pôr o `freq` (combo) no canal do hotspot, **Generate**. 📸 `week08_flowgraph_pluto_rx_pt1.png`/`pt2.png`.
5. `mkdir -p ~/capturas`.

### Passo 1 – O AP real vê-se? Modo 802.11n (normal) vs modo legado (E2, 30 min)
Corrida A, portátil normal (802.11n), com `ping -t <gateway>` a correr no Windows:
```bash
timeout -s TERM 60 python3 week_08_pluto_rx.py --tag hotspot_ht_g40 --g0 40 2>&1 | tee ../data/run_pluto_hotspot_ht_g40.log
```
Corrida B, **portátil em modo legado**: Gestor de Dispositivos → placa Wi-Fi → Propriedades → Avançadas → "802.11n/ac/ax Wireless Mode" = "802.11a/b/g" (Intel) ou "Wireless Mode" = "802.11b/g" (Realtek), voltar a ligar ao hotspot. Agora o hotspot e o portátil têm de falar ERP-OFDM (802.11g), como no teste do artigo:
```bash
timeout -s TERM 60 python3 week_08_pluto_rx.py --tag hotspot_leg_g40 --g0 40 2>&1 | tee ../data/run_pluto_hotspot_leg_g40.log
```
O que se espera: em A, sobretudo ACK/BlockAck/CTS e quase nenhum dado (os dados vão em HT, o SIGNAL legado é lido mas o resto não é 802.11a, CRC falha); em B aparecem **tramas de dados** do portátil e do hotspot. Os Beacons do hotspot a 2,4 GHz vão normalmente a 1 Mb/s DSSS e não aparecem (se aparecerem, o telemóvel tem as taxas 802.11b desligadas: também é resultado).

Wireshark (secção 1.7): filtros `wlan.addr == <MAC portátil>`, `wlan.bssid == <BSSID>`, `icmp` (se a rede for aberta), `wlan.fc.type == 2`. 📸 `week08_wireshark_lista_hotspot_ht.png`, `week08_wireshark_lista_hotspot_leg.png`, `week08_wireshark_dados_hotspot_leg.png` (uma trama de dados expandida), `week08_wireshark_hierarquia_hotspot_leg.png`. 📸 GUI: `week08_gui_constelacao_hotspot_leg.png` (deve ver-se 64-QAM a 54 Mb/s).

Bónus (se a rede tiver palavra-passe): desligar e voltar a ligar o portátil durante a corrida B apanha o 4-way handshake (filtro `eapol`); em *Preferences → Protocols → IEEE 802.11 → Decryption keys* pôr `wpa-pwd` `palavra-passe:SSID` e o Wireshark decifra os pings.

### Passo 2 – Varrimento de ganho (E4, 15 min), portátil em modo legado, `ping -t` a correr
```bash
for G in 0 10 20 30 40 50 60 70; do
  timeout -s TERM 45 python3 week_08_pluto_rx.py --tag hotspot_g$G --g0 $G 2>&1 | tee ../data/run_pluto_hotspot_g$G.log
done
```
📸 constelação em g10, g40, g70: `week08_gui_constelacao_g10.png`, `_g40.png`, `_g70.png`.

### Passo 3 – Distância (E6, 20 min), ganho fixo (o melhor do passo 2), modo legado
Para d = 0,5 / 1 / 3 / 6 / 10 m (ou outra sala) entre o **telemóvel** e o Pluto, portátil perto do telemóvel:
```bash
# no Windows, ao mesmo tempo:  ping -n 120 <gateway>
timeout -s TERM 125 python3 week_08_pluto_rx.py --tag hotspot_d1m --g0 40 2>&1 | tee ../data/run_pluto_hotspot_d1m.log
```
(usar `d0p5m` para 0,5 m). 📸 `week08_foto_montagem.jpg` (foto do Pluto + telemóvel + portátil, útil para a apresentação, como a Figura 4 do artigo).

### Passo 4 – Vetores para o Python (E7b + E8, 10 min)
No GRC **ativar** `blocks_file_sink_1` (vetores) e `epy_block_1` (Frame Index Logger), Generate, correr só 20 s:
```bash
timeout -s TERM 20 python3 week_08_pluto_rx.py --tag hotspot_vet --g0 40 2>&1 | tee ../data/run_pluto_hotspot_vet.log
```
Depois **voltar a desativá-los** (o ficheiro de vetores cresce depressa).

### Passo 5 – IQ bruto (E7c, 5 min)
Ativar `blocks_file_sink_2` (IQ bruto, escreve em `~/capturas`), correr **3 s** (= 480 MB), voltar a desativar:
```bash
timeout -s TERM 3 python3 week_08_pluto_rx.py --tag hotspot_iq --g0 40 2>&1 | tee ../data/run_pluto_hotspot_iq.log
```

### Passo 6 – Análise (todos os comandos a partir de `week08/scripts/`)
```bash
M_AP=aa:bb:cc:dd:ee:ff; M_PC=11:22:33:44:55:66      # do netsh
python3 analisa_pluto.py --tags week07 hotspot_ht_g40 hotspot_leg_g40 --mac-ap $M_AP --mac-cliente $M_PC --duracao 120 --prefixo ht_vs_legado
python3 analisa_pluto.py --tags hotspot_g0 hotspot_g10 hotspot_g20 hotspot_g30 hotspot_g40 hotspot_g50 hotspot_g60 hotspot_g70 --varrimento ganho --prefixo ganho
python3 analisa_pluto.py --tags hotspot_d0p5m hotspot_d1m hotspot_d3m hotspot_d6m hotspot_d10m --varrimento distancia --mac-cliente $M_PC --pings 120 --prefixo distancia
python3 valida_pluto_py_vs_gr.py --tags hotspot_vet
python3 ber_pre_viterbi.py --fontes sim s36 pluto_hotspot_vet
python3 rajada_iq.py --iq ~/capturas/iq_pluto_hotspot_iq.fc32 --tag hotspot_iq --dur-ms 500
```
(`--duracao 120` só serve para a referência da week07, que não tem tempos; ajustar se souberes quanto durou.)

Figuras geradas: `week08_tipos_mcs_ht_vs_legado.png`, `week08_snr_cfo_ht_vs_legado.png`, `week08_cfo_por_emissor_<tag>.png`, `week08_varrimento_ganho_ganho.png`, `week08_varrimento_distancia_distancia.png`, `week08_python_vs_gr_pluto.png`, `week08_ber_pre_viterbi.png`, `week08_rajada_iq_hotspot_iq.png`. CSVs em `week08/notes/`.

### Passo 7 – `.gitignore`
Acrescentar `week08/data/vetores_*.bin`. O IQ bruto fica em `~/capturas` (fora do repositório).

---

## 0. Resumo

O guião pede duas coisas: (a) perceber a descodificação (sec. 2.8, perguntas da docente ainda por publicar) e (b) pôr o recetor a receber tramas de um **ponto de acesso real** e ler a secção de **Interoperabilidade** do artigo.

> Nota: no artigo base [1] a interoperabilidade é a **Secção 3** ("Interoperability", pág. 13), não a 8 (o artigo só tem 5 secções). Vale a pena dizê-lo no relatório.

A ideia para esta semana é transformar a captura do Pluto da week07 (que foi "liga e vê o que aparece") num **ensaio de interoperabilidade controlado**, no espírito da Tabela 1 e da Figura 5 do artigo:

1. saber exatamente que AP estamos a ouvir (BSSID, canal, norma) e confirmar no Wireshark;
2. comparar 2,4 GHz (802.11g ERP-OFDM) com 5 GHz (802.11a/n/ac, só OFDM);
3. medir o efeito do ganho, da distância e do oscilador do Pluto (CFO em ppm);
4. reaproveitar o descodificador em Python da week07 em sinal real do Pluto, e medir quantos erros o Viterbi corrige (BER antes do Viterbi).

Prioridades (tendo em conta a apresentação de segunda):

| Prio. | Experiência | Tempo estimado | Depende de |
|---|---|---|---|
| P0 | E0 Ligação e verificação do Pluto (+ taxa efetiva) | 30 min | – |
| P0 | E1 Flowgraph `week_08_pluto_rx` + telemetria v2 | 1 h | E0 |
| P0 | E2 AP real identificado + Wireshark (2,4 GHz) | 1 h | E1 |
| ~~P0~~ | ~~E3 AP real a 5 GHz~~ (fora: o Pluto fica de fábrica) | – | – |
| P1 | E4 Varrimento de ganho | 45 min | E1 |
| P1 | E5 CFO em ppm, 2,4 vs 5 GHz, por emissor | 30 min (só análise) | E2, E3 |
| P1 | E6 Tráfego controlado (ping) e distância | 1 h | E2 ou E3 |
| P1 | E8 Descodificação: BER antes do Viterbi | 2 h | E7 ou vetores da week07 |
| P2 | E7 IQ bruto: reprocessamento offline, Python vs GNU Radio, rajada RTS/CTS/SIFS | 1,5 h | E1 |
| P2 | E9 Tabela de interoperabilidade (síntese, como a Tabela 1) | 30 min | E2–E6 |

Calendário sugerido: **quinta** E0–E2; **sexta** E3–E6 (medições, de preferência na FEUP, onde há APs 5 GHz); **sábado** scripts, figuras, E7–E8; **domingo** relatório/wiki e diapositivos.

---

## 1. Guia do ADALM-PLUTO (ligação, configuração, execução, Wireshark)

### 1.1 Ligar o Pluto ao WSL (como na week07)

Usar o cabo USB na porta micro-USB do meio do Pluto (a de dados, não a "PWR").

No **PowerShell como administrador** (Windows):

```powershell
usbipd list                                   # procurar "PlutoSDR" / VID:PID 0456:b673, anotar o BUSID (ex. 2-3)
usbipd bind --busid 2-3                        # só é preciso a primeira vez
usbipd attach --wsl --busid 2-3 --auto-attach  # --auto-attach volta a ligar se o Pluto reiniciar
```

No **WSL (Ubuntu)**:

```bash
lsusb | grep -i analog                 # deve aparecer "Analog Devices, Inc. PlutoSDR"
iio_info -s                            # deve listar um contexto usb:x.y.z
iio_attr -u usb: -C fw_version         # versão do firmware (anotar no relatório)
iio_attr -u usb: -d                    # lista ad9361-phy, cf-ad9361-lpc, ...
```

Se `iio_info -s` não vir nada: `usbipd detach --busid 2-3`, desligar e voltar a ligar o cabo, repetir `attach`. Enquanto o Pluto está ligado ao WSL, o Windows deixa de o ver (a pasta PlutoSDR e a rede 192.168.2.1 desaparecem do Windows).

📸 `week08/figures/week08_iio_info.png` – terminal com `lsusb` + `iio_info -s` + `fw_version`.

### 1.2 Configuração base do PlutoSDR Source

| Parâmetro | Valor | Porquê |
|---|---|---|
| URI | `usb:` (ou o URI exato de `iio_info -s`) | ligação por USB através do usbipd |
| LO Frequency | `int(freq)` (chooser já existe: canal 6 = 2,437 GHz, canal 36 = 5,18 GHz…) | centro do canal Wi-Fi |
| Sample Rate | `int(samp_rate)` = 20 Msps | 802.11a/g usa 20 MHz; FFT 64 com Δf = 312,5 kHz |
| RF Bandwidth | 20 000 000 | filtro analógico do AD9363 igual à largura do canal |
| Buffer Size | 32768 (testar 131072 se houver perdas, ver E0) | buffers maiores = menos chamadas USB, mais latência |
| Gain Mode | Manual | o AGC lento do AD9363 não serve para tramas em rajada |
| Manual Gain | **variável `gain`** (0–70 dB a 2,4 GHz; 0–62 dB a 5 GHz), base 40–45 | na week07 estava fixo a 45 e o slider `gain` não estava ligado a nada |
| Quadrature / RF DC / BB DC | True | corrige I/Q e DC (importante: a subportadora DC não é usada) |

### 1.3 2,4 GHz vs 5 GHz e a limitação do Pluto "de fábrica"

- O Pluto de fábrica traz um **AD9363**: 325 MHz a 3,8 GHz e até 20 MHz de largura de banda. Chega para o canal 6 (2,437 GHz), mas **não sintoniza 5 GHz**: o bloco dá erro ou fica limitado a 3,8 GHz.
- A 2,4 GHz o recetor só vê tramas **ERP-OFDM** (802.11g). Tudo o que for DSSS/CCK (802.11b, e quase todos os Beacons a 1 Mb/s) é invisível: foi por isso que a week07 quase não teve Beacons.
- A 5 GHz não existe DSSS: **todas** as tramas de gestão e controlo vão em OFDM legado (6–24 Mb/s), por isso esperam-se Beacons, Probe Responses, ACK, RTS/CTS, BlockAck. É o cenário "AP 802.11a real" do guião.
- Em APs modernos (802.11n/ac/ax), as tramas de **dados** vão em formato HT/VHT/HE. Começam com um L-SIG legado (o recetor deteta-as e lê o SIGNAL), mas o resto não é 802.11a, por isso o CRC falha e não aparecem no Wireshark. Isto é um resultado de interoperabilidade a reportar, não um erro.
- Em canais de 40/80 MHz, as tramas de controlo e os Beacons vão no **canal primário de 20 MHz**: sintonizar o canal primário que o `netsh` indica.

### 1.4 Desbloquear 5 GHz (só com autorização do docente, se o Pluto for da FEUP)

O firmware permite declarar o chip como AD9364 (70 MHz–6 GHz, 56 MHz). É reversível, mas está fora da especificação: **pedir autorização antes** se o Pluto não for vosso. Fazer **no Windows, antes do `usbipd attach`** (o Pluto aparece como rede 192.168.2.1):

```powershell
ssh root@192.168.2.1          # palavra-passe: analog
fw_printenv attr_name attr_val   # anotar os valores atuais (para repor)
fw_setenv attr_name compatible
fw_setenv attr_val ad9364
reboot
```

Repor: `fw_setenv attr_val ad9363a` + `reboot`. Verificar no WSL depois do attach:

```bash
iio_attr -u usb: -c ad9361-phy altvoltage0 frequency 5180000000
iio_attr -u usb: -c ad9361-phy altvoltage0 frequency     # deve devolver 5180000000
```

Notas realistas: acima de 3,8 GHz a sensibilidade é pior, e as antenas que vêm com o Pluto não são para 5 GHz. Uma antena Wi-Fi dual-band com conector SMA (de um router velho) melhora muito. Pôr o Pluto a 1–3 m do AP.

Referência: Analog Devices, "Expand the Frequency and RF Ports" (documentação do PlutoSDR).

### 1.5 Identificar o AP antes de capturar (Windows)

```powershell
netsh wlan show interfaces                  # AP a que o portátil está ligado: SSID, BSSID, Canal, Tipo de rádio, Endereço físico
netsh wlan show networks mode=bssid         # todos os APs à volta: BSSID, canal, banda, tipo de rádio (802.11a/n/ac/ax)
```

Escolher um AP com sinal forte (≥ 80 %). Anotar **BSSID, canal, banda, tipo de rádio**. No telemóvel ou portátil que vai gerar tráfego, desligar o "endereço MAC aleatório" para essa rede (ou anotar o MAC que aparece em `netsh wlan show interfaces`).

📸 `week08/figures/week08_netsh_bssid.png` – saída do `netsh` com o AP escolhido sublinhado.

Opções de AP, da mais fácil para a mais difícil:
1. **eduroam/FEUP a 5 GHz** (precisa de 1.4). Beacons e controlo em OFDM legado.
2. **Hotspot do telemóvel em 5 GHz** (Android: banda 5 GHz; iPhone: desligar "Maximizar compatibilidade"). Controlo total do AP e do tráfego.
3. **Router de casa a 2,4 GHz em modo "802.11g only"** (o que o artigo fez com ERP-OFDM): já se veem dados, porque deixam de ser HT. Também não precisa de 5 GHz.
4. Canal 6 a 2,4 GHz "como está" (week07): serve de referência.

### 1.6 Correr o flowgraph

```bash
cd /mnt/c/Users/luisa/SDRProject_T01G01/week08/flowgraphs
grcc week_08_pluto_rx.grc                 # ou abrir no GRC e "Generate"; editar sempre o .grc
python3 week_08_pluto_rx.py 2>&1 | tee ../data/run_pluto_<tag>.log
# corrida de duração fixa (para comparar condições):
timeout -s TERM 60 python3 week_08_pluto_rx.py 2>&1 | tee ../data/run_pluto_<tag>.log
```

`<tag>` = `ch6_g40`, `ch36_g40`, `ch36_d3m`, etc. Mudar a variável `tag` no GRC (ou passar como parâmetro, ver E1) antes de cada corrida, senão os ficheiros são sobrescritos (File Sink em Overwrite).

Contagens rápidas:

```bash
grep -c "encoding:" ../data/run_pluto_<tag>.log        # tramas com SIGNAL válido (Frame Equalizer)
tail -n +2 ../notes/telemetria_pluto_<tag>.csv | wc -l  # tramas com CRC OK (Decode MAC)
```

Durante a execução, tirar screenshots da GUI Qt:
- 📸 `week08_gui_constelacao_<tag>.png` (Constellation Sink: pontos BPSK/QPSK/16-QAM);
- 📸 `week08_gui_cn_<tag>.png` (Time Sink de c[n]: patamares em cada trama).

### 1.7 Ver as tramas no Wireshark

**Depois da captura (Windows, mais simples):** abrir `C:\Users\luisa\SDRProject_T01G01\week08\data\wifi_pluto_<tag>.pcap`. Durante a captura, `Ctrl+R` recarrega o ficheiro.

**Ao vivo (WSL, com WSLg):**

```bash
sudo apt install wireshark          # uma vez
tail -c +1 -f ../data/wifi_pluto_<tag>.pcap | wireshark -k -i -
```

Funciona porque o File Sink está em `unbuffered = True` e o Wireshark Connector escreve o cabeçalho pcap (DLT 127, Radiotap) no início.

Configuração: *Edit → Preferences → Protocols → IEEE 802.11 → "Assume packets have FCS"* **desligado** (o Decode MAC remove a FCS).

Filtros úteis:

| Filtro | Para quê |
|---|---|
| `wlan.fc.type_subtype == 0x0008` | Beacons |
| `wlan.fc.type_subtype == 0x0005` | Probe Response |
| `wlan.fc.type == 1` | todas as tramas de controlo |
| `wlan.fc.type_subtype == 0x001b` / `0x001c` / `0x001d` / `0x0019` | RTS / CTS / ACK / BlockAck |
| `wlan.fc.type == 2` | dados |
| `wlan.bssid == aa:bb:cc:dd:ee:ff` | só o AP escolhido |
| `wlan.addr == <MAC do portátil>` | tramas de/para o portátil |
| `wlan.ra == <MAC do portátil>` | ACK/BlockAck dirigidos ao portátil (E6) |
| `wlan.ssid == "eduroam"` | Beacons/Probe Resp. de uma rede |
| `radiotap.datarate == 6` | tramas a 6 Mb/s (BPSK 1/2), se o Wireshark Connector preencher a taxa no Radiotap; senão usar a coluna `encoding` da telemetria |

Menus a capturar:
- 📸 `week08_wireshark_lista_<tag>.png` – lista de pacotes com filtro do BSSID;
- 📸 `week08_wireshark_beacon_<tag>.png` – Beacon expandido: SSID, *DS Parameter set* (canal), *Supported Rates* (6, 9, 12… = OFDM), HT/VHT Capabilities;
- 📸 `week08_wireshark_hierarquia_<tag>.png` – *Statistics → Protocol Hierarchy*;
- 📸 `week08_wireshark_wlan_traffic_<tag>.png` – *Wireless → WLAN Traffic* (BSSIDs e SSIDs ouvidos).

---

## 2. Experiências

Convenção de pastas (igual às outras semanas):

```
week08/flowgraphs/  week_08_pluto_rx.grc/.py + epy blocks
week08/scripts/     análise em Python
week08/data/        run_*.log, wifi_*.pcap, vetores_*.bin (grandes → .gitignore)
week08/notes/       telemetria_*.csv, resumos .csv/.txt
week08/figures/     .png para o relatório/wiki
```

Base: `base = "/mnt/c/Users/luisa/SDRProject_T01G01"`.

### E0 – Verificar o Pluto e medir a taxa de amostragem efetiva (P0)

**Objetivo.** Confirmar a ligação e verificar se o caminho USB 2.0 + usbipd aguenta 20 Msps. Cada amostra são 4 bytes no USB (I/Q de 16 bits), logo 80 MB/s, acima do que o USB 2.0 costuma dar (~35–40 MB/s). Se houver perdas de amostras, explica tramas perdidas.

**Flowgraph.** Criar `week08/flowgraphs/week_08_pluto_iq.grc`: PlutoSDR Source (configuração 1.2) → File Sink `complex`, sem mais nada.
- File Sink: `"/home/luisa_costa/capturas/iq_<tag>.fc32"` (disco do WSL: escrever em `/mnt/c` a 160 MB/s é demasiado lento e falseia o teste).
- Sem GUI (Options → Generate Options: *No GUI*), para medir só o USB.

**Comando.**

```bash
mkdir -p ~/capturas
cd /mnt/c/Users/luisa/SDRProject_T01G01/week08/flowgraphs
/usr/bin/time -f "%e s" timeout -s TERM 5 python3 week_08_pluto_iq.py
ls -l ~/capturas/iq_<tag>.fc32
```

**Análise.** `taxa_efetiva = tamanho_bytes / 8 / duração_s`. Repetir com Buffer Size 32768, 131072 e 524288, e também com 10 Msps (para comparar). Escrever em `week08/notes/taxa_efetiva.csv` (`buffer, samp_rate, duracao_s, bytes, taxa_efetiva_msps`). Se a taxa efetiva ficar abaixo de 20 Msps, há buracos no sinal; o recetor ainda descodifica tramas curtas que caem dentro de um buffer.

**Validação.** Com taxa efetiva ≈ 20 Msps não há perdas. Usar o melhor buffer em tudo o resto. Apagar os `.fc32` no fim (5 s = 800 MB).

### E1 – Flowgraph `week_08_pluto_rx` e telemetria v2 (P0)

**Objetivo.** Ter um único flowgraph para todas as medições, com saídas na week08 e uma telemetria que permita saber **quem** enviou cada trama.

**Partir de** `week07/flowgraphs/week_07_pluto_rx.grc` → copiar para `week08/flowgraphs/week_08_pluto_rx.grc` (no GRC: *File → Save As*; mudar também o *ID* em Options para `week_08_pluto_rx`). A week07 fica intacta.

**Alterações:**

| Bloco | Na week07 | Na week08 |
|---|---|---|
| nova variável `base` | – | `"/mnt/c/Users/luisa/SDRProject_T01G01"` |
| nova variável `tag` (ou *Parameter* do tipo string, para passar `--tag ch36_g40` na linha de comandos) | – | `"ch6_g40"` |
| `gain` (QT GUI Range) | 0–1, não ligado | **0 a 70, passo 1, valor 40** |
| PlutoSDR Source → Manual Gain | `45` | `gain` |
| PlutoSDR Source → Buffer Size | 32768 | o melhor de E0 |
| `blocks_file_sink_0` (pcap) | `week07/data/wifi_pluto.pcap` | `base + "/week08/data/wifi_pluto_" + tag + ".pcap"` |
| `blocks_file_sink_1` (vetores) | **`week05/data/vetores_s6.bin`** (atenção: apontava para a week05!) | `base + "/week08/data/vetores_pluto_" + tag + ".bin"`, **desativado** por omissão (só ativar em E7/E8) |
| epy WiFi MAC Telemetry | `week07/notes/telemetria_pluto.csv` | substituir pelo bloco v2 abaixo, `csv_path = base + "/week08/notes/telemetria_pluto_" + tag + ".csv"` |
| novo: epy WiFi Frame Index Logger (copiar de `week07/flowgraphs/week_07_rx_epy_block_1.py`) | – | ligado à saída da FFT, `csv_path = base + "/week08/notes/inicios_pluto_" + tag + ".csv"`, desativado por omissão (só E7/E8) |
| `sinal` (variável não usada) | path da Sample1 | pode apagar-se |

**Bloco epy "WiFi MAC Telemetry v2"** (colar no epy block; acrescenta tempo, endereços, SSID e canal dos Beacons):

```python
import csv, os, time
import pmt
from gnuradio import gr

MGMT = {0: "AssocReq", 1: "AssocResp", 4: "ProbeReq", 5: "ProbeResp", 8: "Beacon",
        10: "Disassoc", 11: "Auth", 12: "Deauth", 13: "Action"}
CTRL = {8: "BlockAckReq", 9: "BlockAck", 10: "PS-Poll", 11: "RTS", 12: "CTS", 13: "ACK"}
DATA = {0: "Data", 4: "Null", 8: "QoS_Data", 12: "QoS_Null"}

def mac(b):
    return ":".join(f"{x:02x}" for x in b) if len(b) == 6 else ""

class blk(gr.sync_block):
    """WiFi MAC Telemetry v2 (week08): tempo, endereços, SSID e canal dos Beacons"""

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
                         "ssid", "ds_channel", "snr_db", "freq_offset_hz"])
        self.f.flush()

    def _ies(self, body):
        ssid, ch, i = "", "", 0
        while i + 2 <= len(body):
            eid, ln = body[i], body[i + 1]
            val = body[i + 2:i + 2 + ln]
            if eid == 0:
                ssid = val.decode("utf-8", "replace")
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
        tname, sname = {0: ("Management", MGMT), 1: ("Control", CTRL), 2: ("Data", DATA)}.get(ft, ("Reserved", {}))
        sname = sname.get(st, f"Sub_{st}")
        a1, a2, a3 = mac(d[4:10]), mac(d[10:16]), mac(d[16:22]) if ft != 1 else ""
        ssid, ch = ("", "")
        if ft == 0 and st in (5, 8) and len(d) > 36:     # Beacon / Probe Resp: IEs depois de 24 + 12 bytes
            ssid, ch = self._ies(d[36:])
        self.w.writerow([self.n, round(time.time() - self.t0, 4), meta.get("encoding", -1),
                         meta.get("frame bytes", len(d) + 4), len(d), tname, sname, a1, a2, a3,
                         ssid, ch, round(float(meta.get("snr", 0.0)), 2),
                         round(float(meta.get("frequency offset", 0.0)), 1)])
        self.f.flush()

    def stop(self):
        self.f.close()
        return True
```

(CTS e ACK só têm `addr1` = RA; RTS e BlockAck têm `addr2` = TA, por isso `addr2` sai vazio no CTS/ACK.)

**Validação.** Correr 30 s no canal 6 com `tag = ch6_ref_g45`. O número de linhas do CSV deve ser igual ao nº de pacotes do pcap no Wireshark, e as proporções de tipos de trama devem ser parecidas com a week07 (CTS > RTS > BlockAck > ACK).

📸 `week08_flowgraph_pluto_rx_pt1.png`, `week08_flowgraph_pluto_rx_pt2.png` (como na week07).

**Ficheiros:** `week08/data/run_pluto_ch6_ref_g45.log`, `week08/data/wifi_pluto_ch6_ref_g45.pcap`, `week08/notes/telemetria_pluto_ch6_ref_g45.csv`.

### E2 – AP real identificado, 2,4 GHz (P0, responde diretamente ao guião)

**Objetivo.** Responder a "Can you see the received frames?" com prova: as tramas que o Wireshark mostra vêm do AP que o `netsh` identificou.

**Passos.**
1. `netsh wlan show networks mode=bssid` → escolher um AP de 2,4 GHz (anotar BSSID e canal).
2. No GRC, `freq` = canal desse AP; `tag = ch<N>_ap`; ganho 40.
3. Gerar tráfego: portátil ou telemóvel ligado ao AP, abrir um vídeo ou `ping -t <gateway>`.
4. Correr 60 s.
5. Wireshark: filtro `wlan.bssid == <BSSID>` ou `wlan.addr == <BSSID>`.

**O que esperar.** Se o AP tiver as taxas 802.11b desligadas (comum em redes empresariais como a eduroam), os Beacons vão a 6 Mb/s OFDM e aparecem. Se não, só se veem controlo (CTS-to-self, RTS, ACK, BlockAck) e quase nenhum dado, porque os dados vão em HT (802.11n). A opção 3 de 1.5 (router em "g only") faz aparecer também os dados.

**Validação.** O BSSID/SSID no Beacon do Wireshark é igual ao do `netsh`; o *DS Parameter set* indica o mesmo canal que o `freq` do flowgraph; os ACK/BlockAck têm como RA o MAC do portátil.

**Ficheiros:** `wifi_pluto_ch<N>_ap.pcap`, `telemetria_pluto_ch<N>_ap.csv`, `run_pluto_ch<N>_ap.log`.
📸 `week08_wireshark_beacon_ch<N>_ap.png`, `week08_wireshark_lista_ch<N>_ap.png`.

### E3 – AP real a 5 GHz, 802.11a (P0 se houver autorização para 1.4)

**Objetivo.** Reproduzir o 2.º teste da secção 3 do artigo ("compatibilidade com redes 802.11a"), com um AP comercial atual.

**Passos.** Como E2, mas `freq` = canal primário de um AP 5 GHz (36, 40, 44, 48 são os mais prováveis; eduroam na FEUP ou hotspot do telemóvel). Ganho 40 (máx. 62 a 5 GHz). `tag = ch36_ap`. Correr 60 s.

**O que esperar.** Muitos Beacons (≈ 10 por segundo por BSSID, intervalo de 102,4 ms) a 6 Mb/s, Probe Responses, ACK, BlockAck, RTS/CTS; dados HT/VHT não descodificados.

**Análise.** Comparar a distribuição de tipos de trama a 2,4 vs 5 GHz (Beacons praticamente só a 5 GHz). Intervalo médio entre Beacons do mesmo BSSID a partir de `t_s` (deve dar ≈ 102,4 ms se não se perderem tramas → **taxa de receção de Beacons = nº recebidos / (duração / 0,1024 s)**: é uma PDR medida sem controlar o emissor).

**Se não houver 5 GHz:** dizê-lo no relatório como limitação do AD9363 e usar o router em modo "g only" (equivalente ao ERP-OFDM que o artigo usou a 2,4 GHz).

📸 `week08_wireshark_beacon_ch36_ap.png`, `week08_wireshark_wlan_traffic_ch36_ap.png`.
📊 `week08_tipos_trama_2g4_vs_5g.png` (barras lado a lado, script `analisa_pluto.py`).

### E4 – Varrimento de ganho (P1)

**Objetivo.** Encontrar o ganho ótimo do Pluto e mostrar os dois extremos: pouco ganho (sinal abaixo do ruído) e ganho a mais (saturação do ADC, EVM pior).

**Passos.** Mesmo AP e canal, posição fixa. Para `gain` em {10, 20, 30, 40, 50, 60, 70} (a 5 GHz, até 62): `tag = ch<N>_g<G>`, correr 60 s com `timeout -s TERM 60`.

```bash
for G in 10 20 30 40 50 60 70; do
  timeout -s TERM 60 python3 week_08_pluto_rx.py --tag ch6_g$G --g0 $G 2>&1 | tee ../data/run_pluto_ch6_g$G.log
done
```

(Para isto funcionar, criar no GRC dois blocos *Parameter*: `tag` (string) e `g0` (float, 40), e pôr `g0` como valor inicial do slider `gain`. Alternativa: mudar à mão e correr 7 vezes.)

**Métricas por ganho** (`analisa_pluto.py --varrimento ganho`): tramas/min com CRC OK, tramas/min com SIGNAL válido (`grep -c "encoding:"`), razão CRC OK / SIGNAL válido, SNR mediano, CFO mediano. Opcional: EVM mediano com `week06/scripts/evm_por_trama.py` se ativarem os vetores.

**Saídas:** `week08/notes/varrimento_ganho_ch<N>.csv`; 📊 `week08_varrimento_ganho.png` (tramas/min e SNR mediano vs ganho, dois eixos). 📸 constelação a ganho baixo, ótimo e máximo: `week08_gui_constelacao_g10.png`, `_g40.png`, `_g70.png`.

**Validação.** Esperam-se mais tramas e SNR a subir com o ganho até um ponto, e depois um patamar ou descida (saturação).

### E5 – CFO em ppm: oscilador do Pluto e identificação de emissores (P1, só análise)

**Objetivo.** O CFO medido pelo recetor é a diferença entre os osciladores do emissor e do Pluto. Em ppm deve ser **independente da frequência**: `ppm = CFO / f_c × 10⁶`. Na week07 o CFO mediano foi ≈ 30,9 kHz a 2,437 GHz, ou seja ≈ 12,7 ppm (o TCXO do Pluto é especificado a ±25 ppm).

**Análises** (`analisa_pluto.py --cfo`):
1. Histograma de CFO em ppm a 2,4 GHz e a 5 GHz: se o desvio for sobretudo do Pluto, a mediana em ppm é parecida e o CFO em Hz escala ≈ 5180/2437 = 2,13×.
2. **CFO por emissor**: agrupar por `addr2` (RTS, BlockAck, Beacon, dados) e fazer um boxplot. Cada dispositivo tem o seu desvio próprio e estável (uma "impressão digital" do oscilador), e a diferença entre emissores mostra o contributo de cada um.
3. Opcional: deixar o Pluto aquecer 10 min e repetir, para ver a deriva térmica.

**Saídas:** `week08/notes/cfo_por_emissor_<tag>.csv`; 📊 `week08_cfo_ppm_2g4_vs_5g.png`, `week08_cfo_por_emissor_<tag>.png`.

### E6 – Tráfego controlado e distância: uma "PDR" ao estilo da Figura 5 do artigo (P1)

**Objetivo.** Medir a qualidade de receção com tráfego conhecido. Não controlamos a potência de emissão (o artigo controlava), por isso varia-se a **distância** ao emissor.

**Ideia.** Os dados do portátil vão em HT e não são descodificados, mas cada trama de dados recebe um **ACK/BlockAck em OFDM legado** dirigido ao portátil. Basta contar esses.

**Passos.**
1. Portátil ligado ao AP (MAC conhecido, sem aleatorização), Pluto a d metros do **AP** (os ACK para o portátil são enviados pelo AP).
2. Gerar um número conhecido de pacotes: `ping -n 120 <gateway>` no Windows (1 por segundo, 2 min), ou `ping -i 0.2 -c 600 <gateway>` no WSL (5 por segundo, também 2 min, sai pelo Wi-Fi do Windows).
3. Para d em {1, 3, 6, 10 m, outra sala}: `tag = ch<N>_d<d>m`, correr durante o ping.
4. Wireshark ou script: contar `wlan.ra == <MAC portátil>` (ACK + BlockAck).

**Métrica.** `razão = ACK/BlockAck recebidos para o portátil / pings enviados` (pode passar de 1 com retransmissões ou BlockAck, por isso apresentar também SNR mediano dessas tramas). Gráfico como a Figura 5 do artigo, com distância no eixo x.

**Saídas:** `week08/notes/distancia_ch<N>.csv`; 📊 `week08_distancia_ack.png`; 📸 `week08_wireshark_ack_portatil.png` (filtro `wlan.ra`).

### E7 – IQ bruto: reprocessamento offline, Python vs GNU Radio em sinal do Pluto, e uma rajada no tempo (P2)

**Objetivo.** (a) Ver se o recetor em tempo real perde tramas em relação ao processamento offline do mesmo sinal; (b) correr o descodificador Python da week07 em sinal real do Pluto; (c) mostrar no tempo uma troca RTS → CTS → Dados → BlockAck e medir o SIFS.

**Captura.** `week_08_pluto_iq.grc` (de E0) durante 3 s num AP ativo → `~/capturas/iq_ch<N>_ap.fc32` (480 MB, não versionar).

**(a) Offline vs tempo real.** Correr `week07/flowgraphs/week_07_rx.grc` **copiado** para `week08/flowgraphs/week_08_rx_offline.grc`, com File Source = a captura e saídas em `week08/data/…_offline.*` e `week08/notes/telemetria_offline_<tag>.csv`, `inicios_offline_<tag>.csv`. Comparar o nº de tramas com uma corrida em tempo real no mesmo momento (não dá para ser o mesmo sinal ao mesmo tempo, a menos que se ponham os dois File Sink no mesmo flowgraph; essa é a versão mais limpa: `week_08_pluto_rx` com um File Sink extra do IQ bruto, desativado por omissão).

**(b) Python vs GNU Radio.** Ativar os vetores (`vetores_offline_<tag>.bin`) e o Frame Index Logger. Copiar `week07/scripts/payload_decoder.py` para `week08/scripts/payload_decoder_w08.py` e mudar só a pasta base (`w7` → `week08`) e os nomes das amostras: `python3 payload_decoder_w08.py --amostras offline_ch<N>_ap`. Resultado: `week08/notes/resumo_payload_pluto.csv`, 📊 `week08_python_vs_gr_pluto.png` (mesmo estilo de `week07_validacao_crc_alinhada.png`).

**(c) Rajada no tempo.** Script `week08/scripts/rajada_iq.py`: lê 2 ms da captura, calcula |x|² média em 0,4 µs, encontra as rajadas acima de um limiar, e mede os intervalos entre elas. Cruzando com a ordem da telemetria, identificar RTS (20 B), CTS (14 B), dados, BlockAck. Esperado: SIFS = 16 µs a 5 GHz e 10 µs (+6 µs de *signal extension*) a 2,4 GHz em ERP. 📊 `week08_rajada_iq_sifs.png`.

Isto também responde à limitação da secção 3 do artigo ("perdemos a maioria dos CTS porque o recetor ainda está sincronizado no RTS"): com a telemetria v2 pode contar-se a percentagem de RTS seguidos de um CTS com `addr1` = `addr2` do RTS (`analisa_pluto.py --rts-cts`).

### E8 – Descodificação (sec. 2.8): quantos erros corrige o Viterbi? (P1, preparação para as perguntas da docente)

**Objetivo.** Mostrar numericamente o papel do código convolucional: tramas com CRC OK podiam ter vários bits errados à saída do desmodulador.

**Método** (`week08/scripts/ber_pre_viterbi.py`, importa funções de `week07/scripts/payload_decoder.py`):
1. Para cada trama com CRC-32 OK, os bits descodificados são de certeza os transmitidos.
2. Voltar a codificá-los (codificador K = 7, g0 = 133₈, g1 = 171₈), aplicar o *puncturing* do MCS, e comparar com os bits *hard* desmodulados e desentrelaçados.
3. BER codificado = nº de bits diferentes / nº de bits codificados.

**Gráfico.** BER antes do Viterbi vs SNR por trama, uma cor por MCS (📊 `week08_ber_pre_viterbi.png`), com os dados de `s36`, `s6` (week07) e do Pluto (E7). Resumo em `week08/notes/ber_pre_viterbi.csv`.

**Extras pequenos, se houver tempo** (bons para a apresentação e para perguntas sobre o decoding):
- *Soft* vs *hard*: correr o mesmo Viterbi com LLR (distância à fronteira) em vez de bits, e contar quantas tramas mais passam o CRC nas gravações com SNR baixo (canal 6).
- Distribuição dos estados iniciais do scrambler em sinal do Pluto (como `week07_scrambler_estados.png`): devem ser ~uniformes entre 1 e 127 ou sequenciais, conforme a placa Wi-Fi.

Quando a docente publicar as perguntas detalhadas da sec. 2.8, encaixam aqui; o código já existe em `payload_decoder.py` (desmodulação, deinterleave, depuncturing, Viterbi, descrambler, CRC).

### E9 – Tabela de interoperabilidade (síntese, P0 para o relatório e a apresentação)

Uma tabela como a Tabela 1 do artigo, preenchida com os nossos testes:

| Emissor / AP | Banda / canal | Norma anunciada (Beacon) | Tramas descodificadas | Tipos vistos | MCS vistos | Notas |
|---|---|---|---|---|---|---|
| eduroam FEUP (BSSID …) | 5 GHz / 36 | 802.11ac | … | Beacon, ACK, BlockAck, … | BPSK 1/2, QPSK… | dados VHT não descodificados |
| Router casa (g only) | 2,4 GHz / 6 | 802.11g | … | … | … | dados descodificados |
| Canal 6 (referência week07) | 2,4 GHz / 6 | – | 1101 | CTS, RTS, BlockAck, ACK | 6, 24 Mb/s | Beacons DSSS invisíveis |
| Gravações da cadeira (s36, s6, s100) | – | – | 648 / 174 / 411 | – | – | offline |

Guardar em `week08/notes/interoperabilidade.csv`.

---

## 3. Scripts a criar em `week08/scripts/`

| Script | Entrada | Saída |
|---|---|---|
| `analisa_pluto.py` (`--tags …`, `--varrimento ganho`, `--cfo`, `--rts-cts`) | `notes/telemetria_pluto_<tag>.csv`, `data/run_pluto_<tag>.log` | `notes/resumo_pluto.csv`, `notes/varrimento_ganho_*.csv`, `notes/cfo_por_emissor_*.csv`, figuras `week08_tipos_trama_2g4_vs_5g.png`, `week08_varrimento_ganho.png`, `week08_cfo_*.png` |
| `taxa_efetiva.py` (opcional, pode ser à mão) | tamanhos dos `.fc32` + durações | `notes/taxa_efetiva.csv` |
| `rajada_iq.py` | `~/capturas/iq_<tag>.fc32` | `figures/week08_rajada_iq_sifs.png`, `notes/rajadas_<tag>.csv` |
| `payload_decoder_w08.py` | `data/vetores_offline_<tag>.bin`, `notes/inicios_offline_<tag>.csv`, `notes/telemetria_offline_<tag>.csv` | `notes/resumo_payload_pluto.csv`, `figures/week08_python_vs_gr_pluto.png` |
| `ber_pre_viterbi.py` | vetores + inícios (week07 e week08) | `notes/ber_pre_viterbi.csv`, `figures/week08_ber_pre_viterbi.png` |

Correr sempre a partir de `week08/scripts/` (caminhos relativos ao ficheiro, como nas outras semanas).

## 4. Lista completa de figuras

| Ficheiro | Origem | Experiência |
|---|---|---|
| `week08_iio_info.png` | screenshot terminal | E0 |
| `week08_netsh_bssid.png` | screenshot PowerShell | E2/E3 |
| `week08_flowgraph_pluto_rx_pt1.png`, `_pt2.png` | screenshot GRC | E1 |
| `week08_gui_constelacao_<tag>.png`, `week08_gui_cn_<tag>.png` | screenshot GUI Qt | E2–E4 |
| `week08_wireshark_lista_<tag>.png` | Wireshark | E2/E3 |
| `week08_wireshark_beacon_<tag>.png` | Wireshark | E2/E3 |
| `week08_wireshark_hierarquia_<tag>.png`, `week08_wireshark_wlan_traffic_<tag>.png` | Wireshark | E3 |
| `week08_wireshark_ack_portatil.png` | Wireshark | E6 |
| `week08_tipos_trama_2g4_vs_5g.png` | `analisa_pluto.py` | E3 |
| `week08_varrimento_ganho.png` | `analisa_pluto.py` | E4 |
| `week08_cfo_ppm_2g4_vs_5g.png`, `week08_cfo_por_emissor_<tag>.png` | `analisa_pluto.py` | E5 |
| `week08_distancia_ack.png` | `analisa_pluto.py` | E6 |
| `week08_rajada_iq_sifs.png` | `rajada_iq.py` | E7 |
| `week08_python_vs_gr_pluto.png` | `payload_decoder_w08.py` | E7 |
| `week08_ber_pre_viterbi.png` | `ber_pre_viterbi.py` | E8 |

## 5. Cuidados

- **Não mexer na week07**: o `week_08_pluto_rx.grc` é uma cópia; todas as saídas apontam para `week08/`.
- O `week_07_pluto_rx.grc` tem o File Sink de vetores a apontar para `week05/data/vetores_s6.bin`. Não correr esse flowgraph com esse bloco ativo (o ficheiro da week05 ainda está intacto, data de 19/11).
- Mudar `tag` em cada corrida: os File Sink estão em Overwrite.
- Acrescentar ao `.gitignore`: `week08/data/vetores_*.bin` e `*.fc32` (os `.fc32` ficam no disco do WSL, de qualquer forma).
- Registar para cada corrida: data/hora, local, AP (BSSID, canal), ganho, distância, duração. Uma folha `week08/notes/registo_corridas.csv` com essas colunas poupa muito tempo no relatório.
- Privacidade: os pcaps têm MACs de dispositivos de terceiros. Para a wiki/apresentação, mostrar só o AP e os vossos dispositivos, ou ocultar os 3 últimos bytes dos outros MACs.
- 1.4 (5 GHz) só com autorização, e repor o firmware no fim se o Pluto for da FEUP.

## 6. Relatório (estrutura habitual)

1. Ambiente e Objetivos (tabela: GNU Radio 3.10.9.2, gr-ieee802-11 `ad0598e`, Pluto + firmware, AP usados).
2. Descodificação (sec. 2.8): resposta às perguntas da docente + E8.
3. Interoperabilidade: resumo da secção 3 do artigo, Pluto vs USRP N210 (Tabela 2 do artigo), limitações do AD9363.
4. Experiências E0–E7 (figuras acima).
5. Tabela de interoperabilidade (E9) e comparação com a Tabela 1 e a Figura 5 do artigo.
6. Conclusões, Referências, Anexo (Ficheiro | Pasta), Declaração do uso de IA.
