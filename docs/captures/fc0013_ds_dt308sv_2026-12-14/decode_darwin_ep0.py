#!/usr/bin/env python3
"""
Decode macOS Darwin-USB (XHC32) EP0 vendor control transfers for a specific USB location_id,
pair Submit and Complete URBs via usb.darwin.io_id, and align them with events.json stages.
"""
import json
import pathlib
import subprocess
import sys

TSHARK = "/Applications/Wireshark.app/Contents/MacOS/tshark"
LOCATION_ID = "0x20132110"

FIELDS = [
    "frame.number",
    "frame.time_epoch",
    "usb.darwin.location_id",
    "usb.darwin.device_address",
    "usb.darwin.endpoint_address",
    "usb.darwin.endpoint_type",
    "usb.darwin.request_type",
    "usb.darwin.io_id",
    "usb.darwin.io_len",
    "usb.darwin.io_status",
    "usb.bmRequestType",
    "usb.setup.bRequest",
    "usb.setup.wValue",
    "usb.setup.wIndex",
    "usb.setup.wLength",
    "usb.control.Response",
    "usb.data_fragment",
    "usb.capdata",
]


def extract_rows(pcap_path: pathlib.Path, location_id: str = LOCATION_ID):
    cmd = [
        TSHARK,
        "-r", str(pcap_path),
        "-Y", f"usb.darwin.location_id == {location_id} && usb.darwin.endpoint_type == 0",
        "-T", "fields",
        "-E", "separator=\t",
    ]
    for f in FIELDS:
        cmd.extend(["-e", f])
    out = subprocess.check_output(cmd, text=True, stderr=subprocess.PIPE)
    rows = []
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) < len(FIELDS):
            parts.extend([""] * (len(FIELDS) - len(parts)))
        rows.append(dict(zip(FIELDS, parts)))
    return rows


def clean_hex(s: str) -> str:
    return s.replace(":", "").strip().lower()


def pair_ep0(rows):
    pending = {}
    paired = []
    unpaired_complete = 0
    for r in rows:
        req_type = r["usb.darwin.request_type"]
        io_id = r["usb.darwin.io_id"]
        if req_type == "0":  # Submit
            pending[io_id] = r
        elif req_type == "1":  # Complete
            sub = pending.pop(io_id, None)
            if sub is None:
                unpaired_complete += 1
                continue
            bm = sub["usb.bmRequestType"] or r["usb.bmRequestType"]
            breq = sub["usb.setup.bRequest"] or r["usb.setup.bRequest"]
            wval = sub["usb.setup.wValue"] or r["usb.setup.wValue"]
            widx = sub["usb.setup.wIndex"] or r["usb.setup.wIndex"]
            wlen = sub["usb.setup.wLength"] or r["usb.setup.wLength"]
            sub_data = clean_hex(sub["usb.control.Response"] or sub["usb.data_fragment"] or sub["usb.capdata"])
            cmp_data = clean_hex(r["usb.control.Response"] or r["usb.data_fragment"] or r["usb.capdata"])
            bm_int = int(bm, 16) if bm else 0
            is_in = (bm_int & 0x80) != 0
            data = cmp_data if is_in else (cmp_data or sub_data)
            status = r["usb.darwin.io_status"]
            paired.append({
                "frame_sub": int(sub["frame.number"]),
                "frame_cmp": int(r["frame.number"]),
                "t_sub": float(sub["frame.time_epoch"]),
                "t_cmp": float(r["frame.time_epoch"]),
                "io_id": io_id,
                "bmRequestType": bm_int,
                "bRequest": int(breq, 0) if breq else 0,
                "wValue": int(wval, 0) if wval else 0,
                "wIndex": int(widx, 0) if widx else 0,
                "wLength": int(wlen, 0) if wlen else 0,
                "data": data,
                "status": status,
                "ok": status in ("0x00000000", "0x0", "0", ""),
            })
    return paired, len(pending), unpaired_complete


def classify_rtl(rec):
    bm = rec["bmRequestType"]
    if bm not in (0x40, 0xC0):
        return f"STD({bm:#04x},req={rec['bRequest']})"
    idx = rec["wIndex"]
    val = rec["wValue"]
    d = "IN " if (bm & 0x80) else "OUT"
    block = idx >> 8
    if block == 0x01:
        return f"USB  {d} reg={val:#06x} idx={idx:#06x} len={rec['wLength']} data={rec['data']}"
    if block == 0x02:
        return f"SYS  {d} reg={val:#06x} idx={idx:#06x} len={rec['wLength']} data={rec['data']}"
    if block == 0x06:
        return f"I2C  {d} addr={val:#06x} idx={idx:#06x} len={rec['wLength']} data={rec['data']}"
    if block == 0x00:
        page = idx & 0x0F
        reg = val >> 8
        return f"DMD  {d} p={page} reg={reg:#04x} (val={val:#06x} idx={idx:#06x}) len={rec['wLength']} data={rec['data']}"
    return f"VND  {d} val={val:#06x} idx={idx:#06x} len={rec['wLength']} data={rec['data']}"


def assign_stages(paired, events):
    windows = [(i, e) for i, e in enumerate(events) if "t_start" in e and "t_end" in e]
    by_idx = {}
    unassigned = []
    for rec in paired:
        t = rec["t_sub"]
        matched = None
        for idx, e in windows:
            if e["t_start"] - 0.005 <= t <= e["t_end"] + 0.005:
                matched = idx
                break
        if matched is None:
            unassigned.append(rec)
        else:
            rec["event_idx"] = matched
            rec["stage"] = events[matched]["stage"]
            by_idx.setdefault(matched, []).append(rec)
    return by_idx, unassigned


def main():
    sess_dir = pathlib.Path(sys.argv[1])
    pcap = next(sess_dir.glob("*.pcapng"))
    events = json.loads((sess_dir / "events.json").read_text())
    rows = extract_rows(pcap)
    paired, unp_sub, unp_cmp = pair_ep0(rows)
    by_idx, unassigned = assign_stages(paired, events)
    by_stage = []
    for idx, e in enumerate(events):
        by_stage.append({"idx": idx, "event": e, "records": by_idx.get(idx, [])})
    summary = {
        "session": sess_dir.name,
        "raw_ep0_rows": len(rows),
        "paired_ep0": len(paired),
        "unpaired_submit": unp_sub,
        "unpaired_complete": unp_cmp,
        "unassigned": len(unassigned),
        "stages": by_stage,
    }
    out_json = sess_dir / "decoded_ep0.json"
    out_json.write_text(json.dumps(summary, indent=2))

    lines = [
        f"# Decoded EP0 for {sess_dir.name}",
        f"# paired={len(paired)} unpaired_sub={unp_sub} unpaired_cmp={unp_cmp} unassigned={len(unassigned)}",
    ]
    for item in by_stage:
        e = item["event"]
        st = e["stage"]
        recs = item["records"]
        rc_str = f" rc={e.get('rc')}" if "rc" in e else ""
        args_str = f" args={e.get('args')}" if "args" in e else ""
        extra = ""
        if "actual" in e:
            extra += f" actual={e['actual']}"
        if "val" in e:
            extra += f" val={e['val']}"
        if "gains" in e:
            extra += f" gains={e['gains']}"
        lines.append(f"\n=== [{item['idx']:03d}] STAGE {st}{args_str}{rc_str}{extra} (n={len(recs)}) ===")
        for r in recs:
            st_flag = "" if r["ok"] else f" [ERR status={r['status']}]"
            lines.append(f"  f{r['frame_sub']:5d}->{r['frame_cmp']:5d}  {classify_rtl(r)}{st_flag}")
    out_txt = sess_dir / "decoded_ep0.txt"
    out_txt.write_text("\n".join(lines) + "\n")
    print(f"Decoded {sess_dir.name}: paired={len(paired)}, unpaired_sub={unp_sub}, unpaired_cmp={unp_cmp}, unassigned={len(unassigned)}")


if __name__ == "__main__":
    main()
