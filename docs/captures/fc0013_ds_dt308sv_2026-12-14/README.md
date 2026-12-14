# Fitipower FC0013 (ZOX DS-DT308SV): first-party PC capture campaign, 2026-12-14

This is a clean-room black-box PC USB capture campaign against a physical
Fitipower FC0013 RTL2832U dongle. **No third-party driver source, disassembly,
or copied register tables were used.** The installed Homebrew `librtlsdr`
binary (`2.0.3`) was exercised strictly through its public C API while USB EP0
control transfers were captured on macOS `XHC32` and filtered to the dongle's
exact USB location ID (`0x20132110`).

This establishes PC wire behavior and host/build verification only; ESP32-P4
Tab5 RF reception, gain calibration, and soak acceptance remain separate gates.

## Identity and capture setup

| Item | Observed value |
|---|---|
| Physical model | ZOX **DS-DT308SV** (Japanese One-Seg RTL2832U USB dongle) |
| USB VID:PID / bcdDevice | `0BDA:2832` / `0x0100` (High-Speed 480 Mbps, 500 mA) |
| Manufacturer / Product / Serial | `Generic` / `RTL2832U` / `77771111153705700` |
| Reference tuner report | Fitipower FC0013 (type 3), 23 nominal gain steps |
| Reference library | `/opt/homebrew/lib/librtlsdr.dylib` (Homebrew `2.0.3`, SHA-256 in `sha256-manifest.json`) |
| Capture interface / target | macOS `XHC32`, `usb.darwin.location_id == 0x20132110`, USB address `14` |
| Capture / decode tools | Wireshark `dumpcap` + `tshark` (macOS Darwin USB encapsulation 182) |

## Captured sessions (0 unpaired URBs across all sessions)

Raw `.pcapng` files are retained locally and indexed by SHA-256 in
[`sha256-manifest.json`](sha256-manifest.json). Compact decoded control
transfers are committed in [`decoded_controls_summary.txt`](decoded_controls_summary.txt).

| Session | Paired EP0 | Unpaired | Scope |
|---|---:|---:|---|
| `01_controls_init_gains_rates.pcapng` | 1,085 | 0 | Cold open/probe/init, all 23 manual gain steps, AUTO/MANUAL, cross-band gain preservation (80/433.92/900/1090 MHz), RTL AGC, bandwidth probe, offset tuning, direct-sampling restore, sample rates `250k..3200k`, `reset_buffer`, close |
| `02_freq_pll_sweep.pcapng` | 3,850 | 0 | Dense sweep `15..1750 MHz`, fine `+1/+10/+100 kHz` fractional steps, PPM `+/-50` |
| `03_delivery_and_reopen.pcapng` | 779 | 0 | Synchronous CU8 IQ delivery `250k..3200k` and 3 reopen/retune/read/close cycles |
| `04_boundaries_and_vco.pcapng` | 7,228 | 0 | Exact divider boundaries (`96..2`), VCO high/low threshold (`3060 MHz`), VHF tracking-filter steps (`170..235 MHz`), lower/upper PLL limits, offset tuning across 5 rates (`250k..3200k`) |
| `05_edges_and_gain_preserve.pcapng` | ~600 | 0 | Gain `-9.9 dB` (`0x02`) preservation across VHF↔UHF retunes, exact `<=` filter boundaries (`177.5..219.5 MHz`), exact `300.000 MHz` VHF/UHF boundary, exact `948.5/948.6 MHz` and `1897/1898 MHz` PLL edges |

## Key measured findings

1. **Shared RTL2832U demod bring-up prefix**: The 86 vendor control transfers
   prior to I2C tuner probing matched `kRtlInitTransfers[0..86)` with **0 diffs**.
2. **FC0013 I2C identity**: Shifted address **`wValue=0x00c6`** (7-bit `0x63`),
   register **`0x00`** read returns **`0xA3`**.
3. **Initialization**: 21 consecutive 2-byte I2C writes to registers `0x01..0x15`
   inside I2C repeater ON/OFF bracketing, followed by shared USB FIFO
   reset/release (`0x2148 = 10 02`, `00 00`). Close runs only repeater toggle +
   `SYS 0x3000 = 0x20` (no FC0013 sleep writes).
4. **Zero-IF & hardware offset tuning**: RTL2832U operates in Zero-IF (`B1=1B`,
   `08=CD`, `06=80`, NCO `19..1B = 0`). Hardware offset tuning shifts tuner LO
   by `-0.85 * Fs` and programs matching demod NCO `-(offset << 22) / 28.8 MHz`
   across all 5 tested sample rates (`250k`, `1024k`, `2048k`, `2400k`, `3200k`)
   without changing tuner filter registers.
5. **PLL, dividers, VCO & band switches (352 unique frequencies)**:
   - Reference crystal: **28.8 MHz** (`xtal / 2 = 14.4 MHz`), confirmed across
     all 352 frequencies and `+/-50` PPM shifts.
   - 11 output dividers (`96, 64, 48, 32, 24, 16, 12, 8, 6, 4, 2`) switching at
     `f_vco < 3560 MHz` (`multi = 96..6`), `multi = 4` below `950 MHz`, and
     `multi = 2` at `>= 950 MHz`; `multi = 64` uniquely sets `reg 0x11` bit 2.
   - High/low VCO bank bit (`reg 0x06` bit 3 = `0x08`) toggles at `f_vco >= 3060 MHz`.
   - VHF (`< 300 MHz`) vs UHF/L-band (`>= 300 MHz`): `reg 0x07` bit 4 (`0x10` vs `0x00`),
     `reg 0x14` bits `[6:5]` (`0x00` vs `0x40`, preserving manual gain in bits `[4:0]`),
     and `reg 0x1d` bits `[4:2]` VHF tracking filter (`<= 177.5, 184.5, 191.5, 198.5, 205.5, 219.5, < 300 MHz`).
   - VCO calibration writes `0x0e = 0x80, 0x00, 0x00` and reads back `0x0e`.
     Observed lock (`0x0e < 0x7f`) spans **23.0–948.5 MHz** and **1102–1897 MHz**.
     `948.6–949.999 MHz` has no valid PLL (`am > 15`); `22.0–22.9 MHz` and
     `950–1101 MHz` program cleanly but saturate VCO cal at `0x7f` (VCO rail).
   - Cross-check of C++ `private/fc0013.hpp` against all 352 captured tunes:
     **351 exact bit-for-bit matches, 1 single-LSB fractional rounding difference
     at non-kHz-aligned `473,142,857 Hz` (`0x1249` vs `0x1248`), 0 failures.**
6. **Gain & AGC**:
   - Manual mode: RMW `reg 0x0d |= 0x08`, write `reg 0x13 = 0x0a`.
   - AUTO mode: RMW `reg 0x0d &= ~0x08`, write `reg 0x13 = 0x0a`.
   - 23 manual gain steps (`-9.9` to `+19.7 dB`) write `reg 0x14` bits `[4:0]`
     while preserving band bits `[7:5]`.
   - RTL digital AGC writes demod page 0 `0x19 = 0x25/0x05` with settle read.
7. **Sample rate & bandwidth**:
   - Sample-rate changes (`250k..3200k`) write only RTL2832U resampler registers
     (zero FC0013 I2C writes).
   - `rtlsdr_set_tuner_bandwidth()` sends zero FC0013 I2C writes (repeater ON/OFF only).
8. **Host IQ delivery**:
   - Synchronous reads succeeded with zero errors across `250k`, `960k`, `1024k`,
     `2048k`, `2400k`, `2560k`, and `3200k` SPS plus 3 reopen/retune/read/close cycles.

## Repeat procedure (macOS)

```bash
# Ensure XHC32 is up and user is in access_bpf, with only the target dongle attached:
export FC0013_CAPTURE_ROOT=./fc0013_captures
python3 pc_capture.py all
python3 pc_boundaries.py
for d in "$FC0013_CAPTURE_ROOT"/*; do
  python3 decode_darwin_ep0.py "$d"
done
```
