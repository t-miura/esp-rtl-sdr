#pragma once

#include <climits>
#include <cstddef>
#include <cstdint>

namespace fc0013 {

/*
 * Clean-room Fitipower FC0013 profile math and captured register tables.
 *
 * Derived solely from black-box macOS XHC32 USB captures of a ZOX DS-DT308SV
 * (VID:PID 0bda:2832, Generic / RTL2832U, serial 77771111153705700) on
 * 2026-12-14. No third-party driver source was read or copied.
 */

constexpr uint16_t kI2cAddress = 0x00c6u; /* 7-bit 0x63 shifted left for RTL2832U bridge */
constexpr uint8_t kChipIdReg = 0x00u;
constexpr uint8_t kChipIdValue = 0xa3u;

constexpr uint32_t kMinFrequencyHz = 22000000u;
constexpr uint32_t kMaxFrequencyHz = 1766000000u;
constexpr uint32_t kPllMinFrequencyHz = 13500000u;
constexpr uint32_t kPllMaxFrequencyHz = 1897500000u;
constexpr uint32_t kReferenceXtalHz = 28800000u;

/* Observed DS-DT308SV VCO calibration (reg 0x0e < 0x7f) lock bounds. */
constexpr uint64_t kVcoLockMinHz = 2204000000ull;
constexpr uint64_t kVcoLockMaxHz = 3794000000ull;
constexpr uint64_t kVcoHighThresholdHz = 3060000000ull;
constexpr uint64_t kDividerSwitchVcoHz = 3560000000ull;
constexpr uint32_t kDiv2MinRfHz = 950000000u;
constexpr uint32_t kUhfMinRfHz = 300000000u;

struct RegWrite {
    uint8_t reg;
    uint8_t value;
};

/* First-party XHC32 capture (01_controls_init_gains_rates, frames 675..725). */
inline constexpr RegWrite kInitWrites[] = {
    {0x01, 0x09}, {0x02, 0x16}, {0x03, 0x00}, {0x04, 0x00}, {0x05, 0x17},
    {0x06, 0x02}, {0x07, 0x2a}, {0x08, 0xff}, {0x09, 0x6e}, {0x0a, 0xb8},
    {0x0b, 0x82}, {0x0c, 0xfe}, {0x0d, 0x01}, {0x0e, 0x00}, {0x0f, 0x00},
    {0x10, 0x00}, {0x11, 0x00}, {0x12, 0x00}, {0x13, 0x00}, {0x14, 0x50},
    {0x15, 0x01},
};
constexpr size_t kInitWriteCount = sizeof(kInitWrites) / sizeof(kInitWrites[0]);

struct GainStep {
    int tenth_db;
    uint8_t reg14_code; /* Written to reg 0x14 bits [4:0], preserving band bits [7:5]. */
};

/* First-party XHC32 capture (01_controls_init_gains_rates, 23 nominal gain steps). */
inline constexpr GainStep kGainSteps[] = {
    {-99, 0x02}, {-73, 0x03}, {-65, 0x05}, {-63, 0x04}, {-60, 0x07},
    {-58, 0x01}, {-54, 0x06}, {58, 0x0f},  {61, 0x0e},  {63, 0x0d},
    {65, 0x0c},  {67, 0x0b},  {68, 0x0a},  {70, 0x09},  {71, 0x08},
    {179, 0x17}, {181, 0x16}, {182, 0x15}, {184, 0x14}, {186, 0x13},
    {188, 0x12}, {191, 0x11}, {197, 0x10},
};
constexpr size_t kGainStepCount = sizeof(kGainSteps) / sizeof(kGainSteps[0]);

inline size_t nearest_gain_index(int requested)
{
    size_t best = 0;
    int64_t best_error = INT64_MAX;
    for (size_t i = 0; i < kGainStepCount; ++i) {
        const int64_t delta = static_cast<int64_t>(requested) - kGainSteps[i].tenth_db;
        const int64_t distance = delta < 0 ? -delta : delta;
        if (distance < best_error) {
            best_error = distance;
            best = i;
        }
    }
    return best;
}

constexpr bool allows_sample_rate_record(size_t index, size_t sample_rate_first)
{
    /* Skip the two R828D gain records at the start of the captured sample-rate slice. */
    return index != sample_rate_first && index != sample_rate_first + 1;
}

struct PllPlan {
    bool valid = false;
    uint8_t multi = 0;
    uint8_t reg01_am = 0;
    uint8_t reg02_pm = 0;
    uint8_t reg03_xin_hi = 0;
    uint8_t reg04_xin_lo = 0;
    uint8_t reg05 = 0;
    uint8_t reg06 = 0;
    uint8_t reg07_bit4 = 0;     /* mask 0x10: 0x10 VHF (<300 MHz), 0x00 UHF/L-band */
    uint8_t reg11_bit2 = 0;     /* mask 0x04: 0x04 for multi==64, 0x00 otherwise */
    uint8_t reg14_band_bits = 0;/* mask 0x60: 0x00 VHF (<300 MHz), 0x40 UHF/L-band */
    uint8_t reg1d_filter = 0;   /* mask 0x1c: VHF tracking filter step */
    uint64_t vco_hz = 0;
    bool vco_in_lock_range = false;
};

constexpr uint8_t vhf_filter_bits(uint32_t frequency_hz)
{
    if (frequency_hz >= kUhfMinRfHz) return 0x1cu;
    if (frequency_hz <= 177500000u) return 0x1cu;
    if (frequency_hz <= 184500000u) return 0x18u;
    if (frequency_hz <= 191500000u) return 0x14u;
    if (frequency_hz <= 198500000u) return 0x10u;
    if (frequency_hz <= 205500000u) return 0x0cu;
    if (frequency_hz <= 219500000u) return 0x08u;
    return 0x04u;
}

/*
 * Build the FC0013 fractional-N PLL, divider, VCO-bank, and RF band/filter plan.
 * Verified across 352+ captured tunes from 13.5 MHz to 1897 MHz (including the
 * unprogrammable 948.6..949.999 MHz gap where am > 15).
 */
inline bool make_pll_plan(uint32_t frequency_hz, uint32_t xtal_hz, PllPlan *out)
{
    if (out == nullptr) {
        return false;
    }
    *out = {};
    if (frequency_hz < kPllMinFrequencyHz || frequency_hz > kPllMaxFrequencyHz ||
        xtal_hz < 16000000u || xtal_hz > 32000000u) {
        return false;
    }

    struct DividerRow {
        uint8_t multi;
        uint8_t reg05;
        uint8_t reg06_base;
        bool reg11_div2;
    };
    static constexpr DividerRow kDividers[] = {
        {96, 0x87, 0xa0, false},
        {64, 0x07, 0xa2, true},
        {48, 0x47, 0xa0, false},
        {32, 0x87, 0xa2, false},
        {24, 0x27, 0xa0, false},
        {16, 0x47, 0xa2, false},
        {12, 0x17, 0xa0, false},
        {8,  0x27, 0xa2, false},
        {6,  0x0f, 0xa0, false},
    };

    uint8_t multi = 0;
    uint8_t reg05 = 0;
    uint8_t reg06 = 0;
    bool reg11_div2 = false;
    bool selected = false;

    for (const auto &row : kDividers) {
        if (static_cast<uint64_t>(frequency_hz) * row.multi < kDividerSwitchVcoHz) {
            multi = row.multi;
            reg05 = row.reg05;
            reg06 = row.reg06_base;
            reg11_div2 = row.reg11_div2;
            selected = true;
            break;
        }
    }
    if (!selected) {
        if (frequency_hz < kDiv2MinRfHz) {
            multi = 4;
            reg05 = 0x17;
            reg06 = 0xa2;
        } else {
            multi = 2;
            reg05 = 0x0f;
            reg06 = 0xa2;
        }
    }

    const uint64_t vco_hz = static_cast<uint64_t>(frequency_hz) * multi;
    if (vco_hz >= kVcoHighThresholdHz) {
        reg06 |= 0x08u;
    }

    const uint64_t xtal_half = xtal_hz / 2u;
    uint64_t xdiv = vco_hz / xtal_half;
    const uint64_t rem = vco_hz - xdiv * xtal_half;
    int32_t xin = static_cast<int32_t>((rem << 15) / xtal_half);
    if (xin >= 16384) {
        xin -= 32768;
        ++xdiv;
    }

    int32_t pm = static_cast<int32_t>(xdiv / 8u);
    int32_t am = static_cast<int32_t>(xdiv - static_cast<uint64_t>(pm) * 8u);
    if (am < 2) {
        am += 8;
        --pm;
    }
    if (pm > 31) {
        am += 8 * (pm - 31);
        pm = 31;
    }
    if (pm < 11 || pm > 31 || am < 2 || am > 15) {
        return false;
    }

    const uint16_t xin_u16 = static_cast<uint16_t>(xin);
    const bool vhf = frequency_hz < kUhfMinRfHz;

    out->valid = true;
    out->multi = multi;
    out->reg01_am = static_cast<uint8_t>(am);
    out->reg02_pm = static_cast<uint8_t>(pm);
    out->reg03_xin_hi = static_cast<uint8_t>(xin_u16 >> 8);
    out->reg04_xin_lo = static_cast<uint8_t>(xin_u16 & 0xffu);
    out->reg05 = reg05;
    out->reg06 = reg06;
    out->reg07_bit4 = vhf ? 0x10u : 0x00u;
    out->reg11_bit2 = reg11_div2 ? 0x04u : 0x00u;
    out->reg14_band_bits = vhf ? 0x00u : 0x40u;
    out->reg1d_filter = vhf_filter_bits(frequency_hz);
    out->vco_hz = vco_hz;
    out->vco_in_lock_range = vco_hz >= kVcoLockMinHz && vco_hz <= kVcoLockMaxHz;
    return true;
}

inline bool supports_rf_hz(uint32_t frequency_hz)
{
    if (frequency_hz < kMinFrequencyHz || frequency_hz > kMaxFrequencyHz) {
        return false;
    }
    PllPlan plan{};
    return make_pll_plan(frequency_hz, kReferenceXtalHz, &plan);
}

struct OffsetPlan {
    uint32_t tuner_hz = 0;
    uint32_t offset_hz = 0;
    uint32_t nco_word = 0;
};

/*
 * First-party XHC32 capture (04_boundaries_and_vco): LO = RF - 0.85*Fs,
 * signed demod NCO = -0.85*Fs across 250k..3200k. Suspends cleanly when
 * the shifted LO would fall below kMinFrequencyHz or into the ~948.6-950 MHz
 * unprogrammable PLL gap.
 */
inline bool make_offset_plan(uint32_t rf_hz, uint32_t rate_sps, bool enabled,
                             OffsetPlan *out)
{
    if (out == nullptr) return false;
    *out = {};
    if (!supports_rf_hz(rf_hz) ||
        rate_sps < 225001u || rate_sps > 3200000u ||
        (rate_sps > 300000u && rate_sps <= 900000u)) {
        return false;
    }
    out->tuner_hz = rf_hz;
    if (!enabled) return true;
    const uint32_t offset = static_cast<uint32_t>(
        (static_cast<uint64_t>(rate_sps) * 85u) / 100u);
    if (rf_hz - kMinFrequencyHz < offset) return true;
    const uint32_t shifted_hz = rf_hz - offset;
    PllPlan check{};
    if (!make_pll_plan(shifted_hz, kReferenceXtalHz, &check)) return true;
    out->offset_hz = offset;
    out->tuner_hz = shifted_hz;
    out->nco_word = (0u - static_cast<uint32_t>(
        (static_cast<uint64_t>(offset) << 22) / kReferenceXtalHz)) & 0x3fffffu;
    return true;
}

} // namespace fc0013
