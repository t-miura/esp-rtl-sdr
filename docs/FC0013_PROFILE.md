# Fitipower FC0013 — receiver profile

## 1. Overview and implementation status

**Implemented; PC-captured, host-tested, and M5Stack Tab5 (ESP32-P4) hardware-tested (2026-12-14); calibrated bench RF characterization and long soak remain open.**

The source profile is `ESP_RTL_SDR_PROFILE_FC0013` (internal name `"fc0013"`),
implemented cleanly via the `RtlTunerDriver` boundary ([rtl_tuner.hpp](../private/rtl_tuner.hpp))
from first-party macOS `XHC32` USB captures of a ZOX **DS-DT308SV**
(`0bda:2832`, `Generic` / `RTL2832U`, Fitipower FC0013) on **2026-12-14**.
No third-party driver source was read or copied. See [capture report](captures/fc0013_ds_dt308sv_2026-12-14/README.md)
and [current truth](../PROJECT_TRUTH.md).

## 2. USB identification and fail-closed probing

| Field | Exact policy / observation |
|---|---|
| USB VID:PID | `0bda:2832` (generic RTL2832U OEM ID) and ambiguous `0bda:2838` |
| Observed unit | ZOX DS-DT308SV (`Generic` / `RTL2832U`, serial `77771111153705700`, HS 480 Mbps) |
| Descriptor-only match | **Never** — bare `0bda:2832` (`Generic` / `RTL2832U`) is shared across multiple tuner chips and stays `UNKNOWN` without a completed silicon probe |
| Silicon ID probe | After the shared 86-record RTL2832U demod bring-up prefix, read FC0013 register **`0x00`** at shifted I2C address **`wValue=0x00c6`** (7-bit `0x63`); must complete without STALL and return **`0xA3`** |
| Explicit nonmatches | Incomplete/stalled probe, wrong chip ID, other VID/PID pairs; explicit `0bda:2838` descriptors (Blog V4/V4L/V3, Nooelec V5/XTR) always win before probing |

## 3. Tuner initialization, PLL, and RF routing

FC0013 uses its own `RtlTunerDriver` implementation in [esp_rtl_sdr.cpp](../src/esp_rtl_sdr.cpp)
and pure math/tables in [fc0013.hpp](../private/fc0013.hpp). It never runs
R828D/R820-family init or tune tables and filters out the two R828D gain writes
embedded in the shared sample-rate slice.

- **Demodulator**: RTL2832U Zero-IF (`B1=1B`, `08=CD`, `19..1B` NCO) with settle reads,
  plus shared USB FIFO reset/release (`0x2148`).
- **Reference clock**: **28.8 MHz** (`xtal / 2 = 14.4 MHz`), confirmed across 352
  captured frequencies and `+/-50` PPM shifts.
- **PLL & dividers**: 11 output dividers (`96, 64, 48, 32, 24, 16, 12, 8, 6, 4, 2`),
  VCO high/low select at `3060 MHz` (`reg 0x06` bit 3), `multi=64` secondary
  divider bit (`reg 0x11` bit 2), VHF/UHF switch at `300 MHz` (`reg 0x07` bit 4
  and `reg 0x14` bits `[6:5]`), 7-step VHF Band III tracking filter (`reg 0x1d`
  bits `[4:2]`), and VCO calibration (`reg 0x0e = 0x80, 0x00, 0x00` + readback).
- **Hardware offset tuning** (`CAP_OFFSET_TUNING`): Opt-in `-0.85 * Fs` LO shift
  with matching RTL2832U NCO, suspended cleanly near `22 MHz` or if the shifted
  LO would fall inside the `948.6–950 MHz` unprogrammable PLL gap.

## 4. Frequency limits and observed VCO lock behavior

| Band / range | Behavior |
|---|---|
| Below `22 MHz` | Rejected fail-closed (`ESP_RTL_SDR_ERR_BAD_FREQ`) |
| `22.0–22.9 MHz` | Programmable (`multi=96`), but VCO cal saturated at `0x7f` on DS-DT308SV (logged warning) |
| **`23.0–948.5 MHz`** | **Continuous PLL & VCO lock (`0x0e < 0x7f`) observed on PC** |
| `948.6–949.999 MHz` | **Unprogrammable hardware PLL gap (`am > 15`)** — rejected fail-closed (`ESP_RTL_SDR_ERR_BAD_FREQ`) |
| `950.0–1101.0 MHz` | Programmable (`multi=2`), but VCO falls below observed 2204 MHz lock floor (`0x0e == 0x7f`; logged warning — note 1090 MHz ADS-B sits inside this VCO-rail region) |
| **`1102.0–1766.0 MHz`** | **Continuous PLL & VCO lock (`0x0e < 0x7f`) observed on PC** (board RF front-end filtering/sensitivity on One-Seg sticks not yet RF-calibrated) |
| Above `1766 MHz` | Rejected fail-closed (`ESP_RTL_SDR_ERR_BAD_FREQ`) |

## 5. Capabilities, gain, and AGC

| Control | Driver behavior |
|---|---|
| Manual tuner gain (`CAP_GAIN`) | 23 captured nominal steps (`-9.9` to `+19.7 dB`), masked RMW on `reg 0x14` bits `[4:0]` preserving VHF/UHF band bits `[7:5]`, with readback verification |
| Tuner AUTO (`CAP_GAIN_AUTO`) | Masked RMW on `reg 0x0d` bit 3 (`0x00` AUTO / `0x08` manual) + `reg 0x13 = 0x0a` |
| RTL2832U digital AGC (`CAP_RTL_AGC`) | Demod page 0 `0x19 = 0x25/0x05` with settle read |
| Hardware offset (`CAP_OFFSET_TUNING`) | Opt-in `-0.85 * Fs` LO + NCO |
| Tuner bandwidth (`CAP_TUNER_BANDWIDTH`) | **Not exposed** — verified USB-silent to FC0013 |
| Direct sampling / HF upconverter / Bias tee | **Not exposed** — not present on standard FC0013 One-Seg dongles |

## 6. Verification status and open hardware gates

| Gate | Status | Evidence |
|---|---|---|
| Clean-room USB capture & decode | **Complete** | 5 sessions, >12,900 paired EP0 transfers, 0 unpaired ([capture report](captures/fc0013_ds_dt308sv_2026-12-14/README.md)) |
| C++ PLL verification vs capture | **Pass** | 351/352 exact bit matches, 1 single-LSB fractional difference at `473,142,857 Hz`, 0 failures |
| Host unit tests & wire-trace harness | **Pass** | 38/38 CTest suites + `test_nooelec_runtime_trace.py` + `check_truth_hygiene.sh` |
| ESP32-P4 component compile | **Pass** | `examples/p4_serial_smoke` built with ESP-IDF 5.5.4 (`esp32p4`) |
| ESP32-P4 Tab5 live bring-up, streaming & OTA reception | **Pass (2026-12-14)** | Physical M5Stack Tab5 (`ESP32-P4`) + ZOX DS-DT308SV (`serial=77771111153705700`, HS): fail-closed probe (`profile=6`), 21-reg init, `2.4 MS/s` & `960 kS/s` exact rate readback, VHF (`96.1 MHz`, `cal=0x4c`) & UHF (`902–922.8 MHz`, `cal=0x52..0x56`) VCO lock with hardware offset tuning, async 23-step manual gain ladder (`-9.9..+19.7 dB`) + tuner `AUTO`, 3 consecutive live hot-retunes, `70.9 MB` (`2164` blocks) continuous delivery with `overruns=0` / `drops=0`, and live OTA signal confirmed in OrcSDR |
| Calibrated bench RF & long-duration soak | **Open** | Calibrated RF gain/sensitivity/IMD across bands and multi-hour endurance soak remain open |
