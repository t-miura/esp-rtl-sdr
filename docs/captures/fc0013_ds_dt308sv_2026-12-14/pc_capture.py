#!/usr/bin/env python3
"""
Clean-room black-box USB capture harness for Fitipower FC0013 (DS-DT308SV) on macOS XHC32.
Exercises /opt/homebrew/lib/librtlsdr.dylib strictly via its public C API while capturing
USB transfers on XHC32 using dumpcap.
"""
import ctypes as C
import hashlib
import json
import os
import pathlib
import signal
import subprocess
import sys
import time

DUMPCAP = "/Applications/Wireshark.app/Contents/MacOS/dumpcap"
LIBRTLSDR = "/opt/homebrew/lib/librtlsdr.dylib"
INTERFACE = "XHC32"
EXPECTED_SERIAL = b"77771111153705700"

OUT_ROOT = pathlib.Path(
    os.environ.get(
        "FC0013_CAPTURE_ROOT",
        "./fc0013_captures",
    )
)


def load_librtlsdr():
    lib = C.CDLL(LIBRTLSDR)
    lib.rtlsdr_get_device_count.argtypes = []
    lib.rtlsdr_get_device_count.restype = C.c_uint32
    lib.rtlsdr_get_device_usb_strings.argtypes = [C.c_uint32, C.c_char_p, C.c_char_p, C.c_char_p]
    lib.rtlsdr_get_device_usb_strings.restype = C.c_int
    lib.rtlsdr_open.argtypes = [C.POINTER(C.c_void_p), C.c_uint32]
    lib.rtlsdr_open.restype = C.c_int
    lib.rtlsdr_close.argtypes = [C.c_void_p]
    lib.rtlsdr_close.restype = C.c_int
    lib.rtlsdr_get_tuner_type.argtypes = [C.c_void_p]
    lib.rtlsdr_get_tuner_type.restype = C.c_int
    lib.rtlsdr_get_tuner_gains.argtypes = [C.c_void_p, C.POINTER(C.c_int)]
    lib.rtlsdr_get_tuner_gains.restype = C.c_int
    lib.rtlsdr_set_center_freq.argtypes = [C.c_void_p, C.c_uint32]
    lib.rtlsdr_set_center_freq.restype = C.c_int
    lib.rtlsdr_get_center_freq.argtypes = [C.c_void_p]
    lib.rtlsdr_get_center_freq.restype = C.c_uint32
    lib.rtlsdr_set_freq_correction.argtypes = [C.c_void_p, C.c_int]
    lib.rtlsdr_set_freq_correction.restype = C.c_int
    lib.rtlsdr_get_freq_correction.argtypes = [C.c_void_p]
    lib.rtlsdr_get_freq_correction.restype = C.c_int
    lib.rtlsdr_set_sample_rate.argtypes = [C.c_void_p, C.c_uint32]
    lib.rtlsdr_set_sample_rate.restype = C.c_int
    lib.rtlsdr_get_sample_rate.argtypes = [C.c_void_p]
    lib.rtlsdr_get_sample_rate.restype = C.c_uint32
    lib.rtlsdr_set_tuner_gain.argtypes = [C.c_void_p, C.c_int]
    lib.rtlsdr_set_tuner_gain.restype = C.c_int
    lib.rtlsdr_get_tuner_gain.argtypes = [C.c_void_p]
    lib.rtlsdr_get_tuner_gain.restype = C.c_int
    lib.rtlsdr_set_tuner_gain_mode.argtypes = [C.c_void_p, C.c_int]
    lib.rtlsdr_set_tuner_gain_mode.restype = C.c_int
    lib.rtlsdr_set_agc_mode.argtypes = [C.c_void_p, C.c_int]
    lib.rtlsdr_set_agc_mode.restype = C.c_int
    lib.rtlsdr_set_tuner_bandwidth.argtypes = [C.c_void_p, C.c_uint32]
    lib.rtlsdr_set_tuner_bandwidth.restype = C.c_int
    lib.rtlsdr_set_offset_tuning.argtypes = [C.c_void_p, C.c_int]
    lib.rtlsdr_set_offset_tuning.restype = C.c_int
    lib.rtlsdr_get_offset_tuning.argtypes = [C.c_void_p]
    lib.rtlsdr_get_offset_tuning.restype = C.c_int
    lib.rtlsdr_set_direct_sampling.argtypes = [C.c_void_p, C.c_int]
    lib.rtlsdr_set_direct_sampling.restype = C.c_int
    lib.rtlsdr_get_direct_sampling.argtypes = [C.c_void_p]
    lib.rtlsdr_get_direct_sampling.restype = C.c_int
    lib.rtlsdr_set_bias_tee.argtypes = [C.c_void_p, C.c_int]
    lib.rtlsdr_set_bias_tee.restype = C.c_int
    lib.rtlsdr_reset_buffer.argtypes = [C.c_void_p]
    lib.rtlsdr_reset_buffer.restype = C.c_int
    lib.rtlsdr_read_sync.argtypes = [C.c_void_p, C.c_void_p, C.c_int, C.POINTER(C.c_int)]
    lib.rtlsdr_read_sync.restype = C.c_int
    return lib


class CaptureSession:
    def __init__(self, name, snaplen=512):
        self.dir = OUT_ROOT / name
        self.dir.mkdir(parents=True, exist_ok=True)
        self.pcap = self.dir / f"{name}.pcapng"
        self.events_path = self.dir / "events.json"
        self.log_path = self.dir / "dumpcap.log"
        self.events = []
        self.snaplen = snaplen
        self.proc = None
        self.log_file = None

    def start(self):
        self.log_file = self.log_path.open("w")
        self.proc = subprocess.Popen(
            [DUMPCAP, "-i", INTERFACE, "-s", str(self.snaplen), "-w", str(self.pcap)],
            stdout=self.log_file,
            stderr=self.log_file,
        )
        time.sleep(1.5)
        if self.proc.poll() is not None:
            raise RuntimeError(f"dumpcap exited early: rc={self.proc.returncode}")

    def mark(self, stage, **kw):
        ev = dict(stage=stage, t_end=time.time())
        ev.update(kw)
        self.events.append(ev)
        return ev

    def call(self, lib, dev, stage, fn_name, *args, pause_s=0.05):
        time.sleep(pause_s)
        t0 = time.time()
        rc = getattr(lib, fn_name)(dev, *args)
        t1 = time.time()
        ev = dict(stage=stage, fn=fn_name, args=list(args), rc=rc, t_start=t0, t_end=t1)
        self.events.append(ev)
        time.sleep(pause_s)
        return rc

    def stop(self):
        time.sleep(0.5)
        if self.proc and self.proc.poll() is None:
            self.proc.send_signal(signal.SIGINT)
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.terminate()
                self.proc.wait(timeout=5)
        if self.log_file:
            self.log_file.close()
        self.events_path.write_text(json.dumps(self.events, indent=2))
        sha = hashlib.sha256(self.pcap.read_bytes()).hexdigest() if self.pcap.exists() else None
        print(f"[{self.dir.name}] events={len(self.events)} pcap_bytes={self.pcap.stat().st_size if self.pcap.exists() else 0} sha256={sha}", flush=True)


def verify_device(lib):
    count = lib.rtlsdr_get_device_count()
    assert count == 1, f"expected 1 rtl-sdr device, got {count}"
    m, p, s = [C.create_string_buffer(256) for _ in range(3)]
    assert lib.rtlsdr_get_device_usb_strings(0, m, p, s) == 0
    assert s.value == EXPECTED_SERIAL, f"unexpected serial: {s.value!r}"
    return m.value.decode(), p.value.decode(), s.value.decode()


def run_controls_session(lib):
    sess = CaptureSession("01_controls_init_gains_rates", snaplen=512)
    sess.start()
    dev = C.c_void_p()
    try:
        mfg, prod, ser = verify_device(lib)
        time.sleep(0.1)
        t0 = time.time()
        rc = lib.rtlsdr_open(C.byref(dev), 0)
        t1 = time.time()
        sess.mark("open", rc=rc, t_start=t0, t_end=t1, mfg=mfg, prod=prod, serial=ser,
                  tuner_type=lib.rtlsdr_get_tuner_type(dev))
        assert rc == 0, f"rtlsdr_open failed: {rc}"

        sess.call(lib, dev, "rate_initial_2048k", "rtlsdr_set_sample_rate", 2048000)
        sess.call(lib, dev, "tune_initial_100M", "rtlsdr_set_center_freq", 100000000)

        n = lib.rtlsdr_get_tuner_gains(dev, None)
        assert 0 < n < 128
        gains = (C.c_int * n)()
        lib.rtlsdr_get_tuner_gains(dev, gains)
        gain_list = list(gains)
        sess.mark("gain_table", count=n, gains=gain_list)

        # Manual gain sweep at 100 MHz
        sess.call(lib, dev, "gain_mode_manual", "rtlsdr_set_tuner_gain_mode", 1)
        for g in gain_list:
            sess.call(lib, dev, f"gain_100M_{g}", "rtlsdr_set_tuner_gain", g, pause_s=0.03)
        # Switch back to AUTO, then MANUAL, then AUTO
        sess.call(lib, dev, "gain_mode_auto_1", "rtlsdr_set_tuner_gain_mode", 0)
        sess.call(lib, dev, "gain_mode_manual_2", "rtlsdr_set_tuner_gain_mode", 1)
        sess.call(lib, dev, "gain_100M_after_remanual_197", "rtlsdr_set_tuner_gain", 197)

        # Cross-band check: does tuning change gain or does gain differ at 80M / 433.92M / 900M / 1090M?
        for f in [80000000, 433920000, 900000000, 1090000000]:
            sess.call(lib, dev, f"crossband_tune_{f}", "rtlsdr_set_center_freq", f, pause_s=0.04)
            sess.call(lib, dev, f"crossband_gain_{f}_m99", "rtlsdr_set_tuner_gain", -99, pause_s=0.03)
            sess.call(lib, dev, f"crossband_gain_{f}_p71", "rtlsdr_set_tuner_gain", 71, pause_s=0.03)
            sess.call(lib, dev, f"crossband_gain_{f}_p197", "rtlsdr_set_tuner_gain", 197, pause_s=0.03)
            sess.call(lib, dev, f"crossband_auto_{f}", "rtlsdr_set_tuner_gain_mode", 0, pause_s=0.03)
            sess.call(lib, dev, f"crossband_manual_{f}", "rtlsdr_set_tuner_gain_mode", 1, pause_s=0.03)

        sess.call(lib, dev, "tune_back_100M", "rtlsdr_set_center_freq", 100000000)

        # RTL digital AGC
        sess.call(lib, dev, "rtl_agc_on", "rtlsdr_set_agc_mode", 1)
        sess.call(lib, dev, "rtl_agc_off", "rtlsdr_set_agc_mode", 0)

        # Bandwidth probe
        for bw in [0, 200000, 500000, 1000000, 2400000, 6000000, 8000000]:
            sess.call(lib, dev, f"bw_{bw}", "rtlsdr_set_tuner_bandwidth", bw, pause_s=0.03)

        # Offset tuning probe
        sess.call(lib, dev, "offset_on", "rtlsdr_set_offset_tuning", 1)
        sess.mark("offset_readback_1", val=lib.rtlsdr_get_offset_tuning(dev))
        sess.call(lib, dev, "offset_off", "rtlsdr_set_offset_tuning", 0)
        sess.mark("offset_readback_0", val=lib.rtlsdr_get_offset_tuning(dev))

        # Direct sampling probe
        for ds in [1, 0, 2, 0]:
            sess.call(lib, dev, f"direct_{ds}", "rtlsdr_set_direct_sampling", ds, pause_s=0.04)
            sess.mark(f"direct_readback_{ds}", val=lib.rtlsdr_get_direct_sampling(dev))

        # Bias tee probe
        sess.call(lib, dev, "bias_on", "rtlsdr_set_bias_tee", 1)
        sess.call(lib, dev, "bias_off", "rtlsdr_set_bias_tee", 0)

        # Sample rate sweep across both valid RTL2832U windows
        for rate in [250000, 256000, 960000, 1024000, 1800000, 2048000, 2400000, 2560000, 2880000, 3200000]:
            sess.call(lib, dev, f"rate_{rate}", "rtlsdr_set_sample_rate", rate, pause_s=0.04)
            sess.mark(f"rate_actual_{rate}", actual=lib.rtlsdr_get_sample_rate(dev))

        # Reset buffer (observe USB FIFO reset/release)
        sess.call(lib, dev, "reset_buffer", "rtlsdr_reset_buffer")

    finally:
        if dev.value:
            sess.call(lib, dev, "close", "rtlsdr_close")
        sess.stop()


def run_freq_sweep_session(lib):
    sess = CaptureSession("02_freq_pll_sweep", snaplen=512)
    sess.start()
    dev = C.c_void_p()
    try:
        verify_device(lib)
        t0 = time.time()
        rc = lib.rtlsdr_open(C.byref(dev), 0)
        t1 = time.time()
        sess.mark("open", rc=rc, t_start=t0, t_end=t1)
        assert rc == 0

        sess.call(lib, dev, "rate_2048k", "rtlsdr_set_sample_rate", 2048000)

        freqs = [
            # Lower edge & VHF-Low
            15000000, 20000000, 21000000, 22000000, 22500000, 23000000, 24000000,
            25000000, 27000000, 30000000, 35000000, 40000000, 45000000, 50000000,
            55000000, 60000000, 64000000, 70000000,
            # Japan & World FM + fine fractional steps
            76000000, 80000000, 80001000, 80010000, 80100000, 81300000, 82500000,
            88100000, 90500000, 95000000, 96100000, 100000000, 108000000,
            # VHF Airband / 2m / Band III (dense around possible band/VCO boundaries)
            110000000, 118000000, 120000000, 125000000, 130000000, 137000000,
            140000000, 144000000, 145000000, 145001000, 145010000, 145100000,
            150000000, 160000000, 162550000, 170000000, 174000000, 180000000,
            190000000, 200000000, 210000000, 220000000, 230000000, 240000000,
            250000000, 260000000, 270000000, 280000000, 290000000, 300000000,
            310000000, 320000000, 330000000, 340000000, 350000000,
            # UHF / 70cm / JP One-Seg / ISM
            360000000, 370000000, 380000000, 390000000, 400000000, 410000000,
            420000000, 430000000, 433000000, 433920000, 433921000, 433930000,
            440000000, 450000000, 460000000, 470000000, 473142857, 480000000,
            500000000, 520000000, 540000000, 560000000, 580000000, 600000000,
            620000000, 650000000, 680000000, 700000000, 710000000, 750000000,
            800000000, 820000000, 840000000, 850000000, 860000000, 862000000,
            868000000, 870000000, 880000000, 890000000, 900000000, 906875000,
            915000000, 920000000, 930000000, 940000000, 950000000,
            # Upper UHF / L-band / ADS-B / GPS / upper ceiling
            960000000, 980000000, 1000000000, 1020000000, 1050000000, 1080000000,
            1090000000, 1090001000, 1100000000, 1110000000, 1120000000, 1150000000,
            1200000000, 1300000000, 1500000000, 1600000000, 1700000000, 1750000000,
        ]
        for f in freqs:
            sess.call(lib, dev, f"tune_{f}", "rtlsdr_set_center_freq", f, pause_s=0.025)
            sess.mark(f"tune_readback_{f}", actual=lib.rtlsdr_get_center_freq(dev))

        # PPM frequency correction check
        sess.call(lib, dev, "ppm_tune_100M_0", "rtlsdr_set_center_freq", 100000000, pause_s=0.03)
        sess.call(lib, dev, "ppm_set_50", "rtlsdr_set_freq_correction", 50, pause_s=0.03)
        sess.call(lib, dev, "ppm_tune_100M_p50", "rtlsdr_set_center_freq", 100000000, pause_s=0.03)
        sess.call(lib, dev, "ppm_set_m50", "rtlsdr_set_freq_correction", -50, pause_s=0.03)
        sess.call(lib, dev, "ppm_tune_433M_m50", "rtlsdr_set_center_freq", 433920000, pause_s=0.03)
        sess.call(lib, dev, "ppm_set_0", "rtlsdr_set_freq_correction", 0, pause_s=0.03)

    finally:
        if dev.value:
            sess.call(lib, dev, "close", "rtlsdr_close")
        sess.stop()


def run_delivery_session(lib):
    sess = CaptureSession("03_delivery_and_reopen", snaplen=128)
    sess.start()
    dev = C.c_void_p()
    try:
        verify_device(lib)
        t0 = time.time()
        rc = lib.rtlsdr_open(C.byref(dev), 0)
        t1 = time.time()
        sess.mark("open", rc=rc, t_start=t0, t_end=t1)
        assert rc == 0
        sess.call(lib, dev, "tune_80M", "rtlsdr_set_center_freq", 80000000)
        sess.call(lib, dev, "gain_auto", "rtlsdr_set_tuner_gain_mode", 0)

        buf = (C.c_ubyte * 262144)()
        n_read = C.c_int()
        for rate in [250000, 960000, 1024000, 2048000, 2400000, 2560000, 3200000]:
            rc = sess.call(lib, dev, f"rate_{rate}", "rtlsdr_set_sample_rate", rate, pause_s=0.04)
            if rc != 0:
                continue
            lib.rtlsdr_reset_buffer(dev)
            # Warmup read
            lib.rtlsdr_read_sync(dev, buf, len(buf), C.byref(n_read))
            t_start = time.monotonic()
            total = 0
            reads = 0
            err = 0
            first_block = None
            while time.monotonic() - t_start < 1.0:
                err = lib.rtlsdr_read_sync(dev, buf, len(buf), C.byref(n_read))
                if err != 0:
                    break
                if first_block is None:
                    first_block = bytes(buf[: n_read.value])
                total += n_read.value
                reads += 1
            elapsed = time.monotonic() - t_start
            if first_block:
                i_vals = first_block[0::2]
                q_vals = first_block[1::2]
                i_mean = sum(i_vals) / len(i_vals)
                q_mean = sum(q_vals) / len(q_vals)
                clips = sum(1 for b in first_block if b == 0 or b == 255) / len(first_block)
                sha = hashlib.sha256(first_block).hexdigest()
            else:
                i_mean = q_mean = clips = 0.0
                sha = ""
            sess.mark(
                f"iq_{rate}",
                rate=rate,
                bytes=total,
                elapsed_s=round(elapsed, 4),
                measured_sps=round(total / 2 / elapsed, 1) if elapsed > 0 else 0,
                reads=reads,
                rc=err,
                i_mean=round(i_mean, 2),
                q_mean=round(q_mean, 2),
                clip_frac=round(clips, 5),
                first_block_sha256=sha,
            )

        sess.call(lib, dev, "close_main", "rtlsdr_close")
        dev.value = None

        for cyc in range(3):
            t0 = time.time()
            rc = lib.rtlsdr_open(C.byref(dev), 0)
            t1 = time.time()
            sess.mark(f"reopen_{cyc}", rc=rc, t_start=t0, t_end=t1)
            assert rc == 0
            sess.call(lib, dev, f"reopen_{cyc}_rate", "rtlsdr_set_sample_rate", 2048000, pause_s=0.03)
            sess.call(lib, dev, f"reopen_{cyc}_tune", "rtlsdr_set_center_freq", 80000000, pause_s=0.03)
            lib.rtlsdr_reset_buffer(dev)
            rc = lib.rtlsdr_read_sync(dev, buf, len(buf), C.byref(n_read))
            sess.mark(f"reopen_{cyc}_read", rc=rc, bytes=n_read.value)
            sess.call(lib, dev, f"reopen_{cyc}_close", "rtlsdr_close", pause_s=0.03)
            dev.value = None
    finally:
        if dev.value:
            sess.call(lib, dev, "close_final", "rtlsdr_close")
        sess.stop()


def main():
    OUT_ROOT.mkdir(parents=True, exist_ok=True)
    lib = load_librtlsdr()
    which = sys.argv[1] if len(sys.argv) > 1 else "all"
    if which in ("all", "controls"):
        run_controls_session(lib)
    if which in ("all", "freq"):
        run_freq_sweep_session(lib)
    if which in ("all", "delivery"):
        run_delivery_session(lib)


if __name__ == "__main__":
    main()
