#!/usr/bin/env python3
"""Targeted FC0013 boundary sweep on XHC32 to pinpoint exact divider, VCO, VHF filter, and band thresholds."""
import ctypes as C
import pathlib
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from pc_capture import CaptureSession, load_librtlsdr, verify_device


def main():
    lib = load_librtlsdr()
    sess = CaptureSession("04_boundaries_and_vco", snaplen=512)
    sess.start()
    dev = C.c_void_p()
    try:
        verify_device(lib)
        t0 = time.time()
        rc = lib.rtlsdr_open(C.byref(dev), 0)
        t1 = time.time()
        sess.mark("open", rc=rc, t_start=t0, t_end=t1)
        assert rc == 0
        sess.call(lib, dev, "rate_2048k", "rtlsdr_set_sample_rate", 2048000, pause_s=0.02)

        freqs = []
        # 1. Divider boundaries
        freqs += list(range(35000000, 41000000, 500000))      # 96 -> 64
        freqs += list(range(54000000, 61000000, 500000))      # 64 -> 48
        freqs += list(range(71000000, 77000000, 500000))      # 48 -> 32
        freqs += list(range(108000000, 118000000, 500000))    # 32 -> 24
        freqs += list(range(144000000, 152000000, 500000))    # 24 -> 16
        freqs += list(range(218000000, 232000000, 1000000))   # 16 -> 12
        freqs += list(range(292000000, 305000000, 1000000))   # 12 -> 8 and VHF->UHF
        freqs += list(range(438000000, 452000000, 1000000))   # 8 -> 6
        freqs += list(range(584000000, 602000000, 1000000))   # 6 -> 4
        freqs += list(range(940000000, 955000000, 1000000))   # 4 -> 2
        # 2. VHF tracking filter r1d (170..235 MHz in 1 MHz steps)
        freqs += list(range(170000000, 235000000, 1000000))
        # 3. VCO high/low bit3 threshold (around VCO ~3000..3150 MHz)
        freqs += list(range(94000000, 99000000, 500000))      # *32 => 3008..3168 MHz
        freqs += list(range(375000000, 395000000, 2000000))   # *8  => 3000..3160 MHz
        freqs += list(range(750000000, 795000000, 5000000))   # *4  => 3000..3180 MHz
        freqs += list(range(1500000000, 1600000000, 10000000))# *2  => 3000..3200 MHz
        # 4. Upper ceiling probe (1750..2200 MHz) & lower floor (10..24 MHz)
        freqs += [10000000, 12000000, 14000000, 1760000000, 1800000000, 1850000000, 1880000000, 1900000000, 1950000000, 2000000000]

        # Deduplicate & sort
        freqs = sorted(set(freqs))
        for f in freqs:
            sess.call(lib, dev, f"tune_{f}", "rtlsdr_set_center_freq", f, pause_s=0.012)

        # 5. Offset tuning at several sample rates
        sess.call(lib, dev, "offset_setup_100M", "rtlsdr_set_center_freq", 100000000, pause_s=0.02)
        for rate in [250000, 1024000, 2048000, 2400000, 3200000]:
            sess.call(lib, dev, f"off_rate_{rate}", "rtlsdr_set_sample_rate", rate, pause_s=0.02)
            sess.call(lib, dev, f"off_on_{rate}", "rtlsdr_set_offset_tuning", 1, pause_s=0.02)
            sess.call(lib, dev, f"off_off_{rate}", "rtlsdr_set_offset_tuning", 0, pause_s=0.02)

    finally:
        if dev.value:
            sess.call(lib, dev, "close", "rtlsdr_close", pause_s=0.02)
        sess.stop()


if __name__ == "__main__":
    main()
