#!/usr/bin/env python3
# fuzz_score.py -- OFFLINE triage of a pulled FUZ run log (OBS_DIR/samushadowfuz-FUZ.log). It NEVER contacts the
# console. It reads one .log file (optionally also the matching .ans is summarised already inside the .log by the
# payload's obs_report) and either:
#   * prints  STOP: <reasons>   and exits non-zero, for ANY of: a failed control (a control load was shadow-served),
#     a failed restoration (restored != installed, or a non-zero mismatch), a ktext difference, a base-word change,
#     a missing job identity, a completion that never arrived (hang / no end line / thread did not exit), or a
#     status outside the reviewed set (outcome != 0, armed load missing, torn/truncated answers); OR
#   * prints  SCORE: sig=<hex> <behaviour fields>  and exits zero, with a deterministic behavioural signature for
#     deduplicating outcomes across jobs. A STOP is never turned into a fitness score.
#
# The signature is built ONLY from the SAMU/loader behaviour (how many reads it accepted of the armed load, up to
# what offset, the end reason/outcome, subloads), never from timings or the job's seed/CRC -- so two different
# jobs that drive the loader the same way dedup to one signature. Job identity (seed + job-CRC) is reported
# alongside and in the payload hash, as the task requires, but is deliberately NOT part of the signature.
#
# Usage: fuzz_score.py LOGFILE [--json]
import argparse, hashlib, re, sys

BASE_LIVE = 0x7400
OUT_OK = 0          # the only accepted life.outcome (installed, observed, every hook removed, copied out)
REVIEWED_END = {1, 2, 3, 4}  # OBS_END_CMD / RESUME / CAP / ITERS -- a normal completion


def grab(pat, text, flags=0):
    m = re.search(pat, text, flags)
    return m


def parse(text):
    r = {"stops": [], "notes": []}

    mb = grab(r"SELECTED BUILD = (\S+)", text)
    r["build"] = mb.group(1) if mb else None
    mp = grab(r"KITPLAN:(\S+)", text)
    r["plan"] = mp.group(1) if mp else None

    r["preflight_ok"] = bool(grab(r"preflight passed", text))

    # job identity (required)
    mj = grab(r"FUZ job: ACCEPTED seed=0x([0-9a-fA-F]+) job-crc=0x([0-9a-fA-F]+) module=0x([0-9a-fA-F]+) edits=(\d+)", text)
    if mj:
        r["seed"] = int(mj.group(1), 16)
        r["job_crc"] = int(mj.group(2), 16)
        r["module"] = int(mj.group(3), 16)
        r["edits"] = int(mj.group(4))
    else:
        r["seed"] = r["job_crc"] = r["module"] = r["edits"] = None
    r["edit_lines"] = re.findall(r"FUZ job: edit\[(\d+)\] @0x([0-9a-fA-F]+) 0x([0-9a-fA-F]+) \^ 0x([0-9a-fA-F]+) -> 0x([0-9a-fA-F]+)", text)
    r["job_refused"] = bool(grab(r"FUZ job: REFUSED", text))

    # arm fired?
    ma = grab(r"after the armed trigger: arm_state=(\d+)", text)
    r["arm_state"] = int(ma.group(1)) if ma else None

    # Every ioctl result is safety-relevant. In particular status=0 on a live edited job can mean ACCEPTANCE:
    # it must stop the campaign for inspection, never be scored as an ordinary refusal and followed by more jobs.
    r["triggers"] = []
    for tm in re.finditer(r"trigger ([012]) \([^)]*\): ioctl 0x[0-9a-fA-F]+ rc=(-?\d+) "
                          r"status=0x([0-9a-fA-F]+) out_len=(\d+)", text):
        status = int(tm.group(3), 16)
        if status & 0x80000000:
            status -= 0x100000000
        r["triggers"].append({"id": int(tm.group(1)), "rc": int(tm.group(2)),
                              "status": status, "out_len": int(tm.group(4))})

    # the end: summary line
    me = grab(r"end: exited=(\d+) outcome=(-?\d+) end_reason=(\d+) awake=(\d+) ms iters=(\d+) "
              r"installed=0x([0-9a-fA-F]+) restored=0x([0-9a-fA-F]+) mismatch=0x([0-9a-fA-F]+) "
              r"in_flight=(\d+) drain=(\d+) final_captures=(\d+) subloads=(\d+) aborts=(\d+) "
              r"armed_h_final=(-?\d+) base_at_end=0x([0-9a-fA-F]+) \(need 0x([0-9a-fA-F]+)\) "
              r"shadow_served=(\d+) sendfail=(\d+) lastn=0x([0-9a-fA-F]+) lastoff=0x([0-9a-fA-F]+)", text)
    if me:
        g = me.groups()
        r["exited"] = int(g[0]); r["outcome"] = int(g[1]); r["end_reason"] = int(g[2])
        r["awake_ms"] = int(g[3]); r["iters"] = int(g[4])
        r["installed"] = int(g[5], 16); r["restored"] = int(g[6], 16); r["mismatch"] = int(g[7], 16)
        r["in_flight"] = int(g[8]); r["drain"] = int(g[9]); r["final_captures"] = int(g[10])
        r["subloads"] = int(g[11]); r["aborts"] = int(g[12]); r["armed_h_final"] = int(g[13])
        r["base_at_end"] = int(g[14], 16); r["base_need"] = int(g[15], 16)
        r["shadow_served"] = int(g[16]); r["sendfail"] = int(g[17])
        r["lastn"] = int(g[18], 16); r["lastoff"] = int(g[19], 16)
    else:
        r["exited"] = None

    # ktext before/after
    mk = grab(r"ktext fnv1a64 before=0x([0-9a-fA-F]+) after=0x([0-9a-fA-F]+) (IDENTICAL|DIFFERENT)", text)
    r["ktext"] = (mk.group(3) if mk else None)

    # load blocks (control + armed + control). Capture reads/served/range/shadow/torn.
    r["loads"] = []
    for lm in re.finditer(r"# load name=(\S+) h=(\d+) reads=(\d+) served=0x([0-9a-fA-F]+) "
                          r"range=\[0x([0-9a-fA-F]+),0x([0-9a-fA-F]+)\) seeks=(\d+) overlap=(\d+) "
                          r"backseek=(\d+) gap=(\d+) answers=(\d+) shadow=(\d+) torn=(\d+)", text):
        r["loads"].append({
            "name": lm.group(1), "h": int(lm.group(2)), "reads": int(lm.group(3)),
            "served": int(lm.group(4), 16), "lo": int(lm.group(5), 16), "hi": int(lm.group(6), 16),
            "answers": int(lm.group(11)), "shadow": int(lm.group(12)), "torn": int(lm.group(13)),
        })
    # obs_report prints one block per load (control, armed, control). Two controls can be byte-identical, so we
    # must NOT deduplicate by content -- keep every block in order.
    r["loads_uniq"] = r["loads"]

    r["hang"] = bool(grab(r"did not signal exit within 60 s", text))
    r["trunc_answers"] = len(re.findall(r"\bTRUNC\b", text))
    # The "done" text is only a console notification, NOT a log line. The real final log line is files: ... .
    r["done"] = bool(grab(r"files: /data/samu-shadow-fuzz/samushadowfuz-FUZ\.ring", text))
    return r


def evaluate(r):
    stops = []
    # completion and preflight
    if not r["preflight_ok"]:
        stops.append("preflight-passed line missing")
    if r["exited"] is None:
        stops.append("no end-summary line (run did not complete / log truncated)")
    if not r["done"]:
        stops.append("no final files line (run did not reach normal log completion)")
    if r["hang"]:
        stops.append("HANG: the thread did not exit within 60 s (secure processor likely stuck -> power cycle)")
    if r.get("exited") != 1:
        stops.append("thread did not exit cleanly (exited=%s)" % r.get("exited"))
    # job identity
    if r["seed"] is None:
        stops.append("missing job identity (no 'FUZ job: ACCEPTED' line)")
    # reviewed status and exactly one complete control -> armed -> control sequence
    if r.get("outcome") != OUT_OK:
        stops.append("outcome=%s not in the reviewed set {0}" % r.get("outcome"))
    if r.get("end_reason") not in REVIEWED_END:
        stops.append("end_reason=%s outside the reviewed set %s" % (r.get("end_reason"), sorted(REVIEWED_END)))
    if r.get("arm_state") != 2:
        stops.append("armed load did not fire exactly once to state 2 (arm_state=%s): inconclusive" % r.get("arm_state"))
    ids = [t["id"] for t in r["triggers"]]
    if sorted(ids) != [0, 1, 2] or len(ids) != 3:
        stops.append("trigger sequence missing or duplicated: %r" % ids)
    else:
        by_id = {t["id"]: t for t in r["triggers"]}
        for i in (0, 2):
            t = by_id[i]
            if t["rc"] != 0 or t["status"] != 0 or t["out_len"] != 224:
                stops.append("control trigger %d unexpected rc/status/out_len: %r" % (i, t))
        t = by_id[1]
        if t["rc"] != 0:
            stops.append("armed ioctl rc=%d unexpected" % t["rc"])
        if t["status"] == 0:
            stops.append("POSSIBLE ACCEPTANCE: armed status=0; stop for attribution, do not send another job")
        elif t["status"] != -8 or t["out_len"] != 0:
            stops.append("armed refusal outside the observed -8/out_len=0 shape: %r" % t)
    for field in ("in_flight", "aborts", "sendfail"):
        if r.get(field) != 0:
            stops.append("%s=%s is not the clean value 0" % (field, r.get(field)))
    if r.get("subloads") != 1:
        stops.append("subloads=%s is not the expected 1" % r.get("subloads"))
    # restoration
    if r.get("installed") is not None and r.get("restored") is not None and r["installed"] != r["restored"]:
        stops.append("restoration: restored=0x%x != installed=0x%x" % (r["restored"], r["installed"]))
    if r.get("mismatch"):
        stops.append("restoration: non-zero mismatch_mask=0x%x" % r["mismatch"])
    # base word
    if r.get("base_at_end") is not None and r["base_at_end"] != BASE_LIVE:
        stops.append("base word changed: base_at_end=0x%x != 0x%x" % (r["base_at_end"], BASE_LIVE))
    # ktext
    if r["ktext"] == "DIFFERENT":
        stops.append("kernel TEXT changed (ktext DIFFERENT)")
    elif r["ktext"] is None:
        stops.append("no ktext before/after line (cannot confirm kernel text unchanged)")
    # control integrity + armed presence
    controls = [l for l in r["loads_uniq"] if l["shadow"] == 0]
    armed = [l for l in r["loads_uniq"] if l["shadow"] > 0]
    # a CONTROL that was shadow-served would appear as an extra shadow>0 load; exactly one armed + two controls
    # is the clean shape.
    if r["loads_uniq"]:
        if len(r["loads_uniq"]) != 3:
            stops.append("expected exactly three load blocks, got %d" % len(r["loads_uniq"]))
        if len(armed) != 1:
            stops.append("expected exactly one shadow-served load, got %d" % len(armed))
        if len(controls) != 2:
            stops.append("expected exactly two clean control loads, got %d" % len(controls))
        if any(l["name"] != "80010009" for l in r["loads_uniq"]):
            stops.append("a load block names a module other than 80010009")
        if any(l["torn"] for l in r["loads_uniq"]):
            stops.append("a load has torn answers (torn>0)")
    else:
        stops.append("no load blocks parsed")
    if r["trunc_answers"]:
        stops.append("%d TRUNC answer(s): a served read went past the embedded copy" % r["trunc_answers"])
    return stops, armed, controls


def signature(r, armed):
    # deterministic, identity-free, timing-free behavioural fingerprint
    a = armed[0] if armed else {"reads": 0, "served": 0, "lo": 0, "hi": 0, "answers": 0}
    fields = [
        ("armed_reads", a["reads"]),
        ("armed_served", a["served"]),
        ("armed_lo", a["lo"]),
        ("armed_hi", a["hi"]),
        ("armed_answers", a["answers"]),
        ("shadow_served", r.get("shadow_served")),
        ("lastn", r.get("lastn")),
        ("lastoff", r.get("lastoff")),
        ("subloads", r.get("subloads")),
        ("sendfail", r.get("sendfail")),
        ("end_reason", r.get("end_reason")),
        ("outcome", r.get("outcome")),
    ]
    canon = ";".join("%s=%s" % (k, v) for k, v in fields)
    sig = hashlib.sha1(canon.encode()).hexdigest()[:12]
    return sig, canon, fields


def main(argv):
    ap = argparse.ArgumentParser(description="offline FUZ run scorer (no console I/O)")
    ap.add_argument("log")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    with open(args.log, "r", errors="replace") as f:
        text = f.read()
    r = parse(text)
    stops, armed, controls = evaluate(r)
    ident = "seed=0x%08x job-crc=0x%08x edits=%s" % (r["seed"], r["job_crc"], r["edits"]) if r["seed"] is not None else "NONE"
    if stops:
        print("STOP: %s" % r.get("build"))
        print("  job identity: %s" % ident)
        for s in stops:
            print("  - %s" % s)
        if args.json:
            import json
            print(json.dumps({"result": "STOP", "identity": ident, "stops": stops}))
        return 2
    sig, canon, fields = signature(r, armed)
    print("SCORE: sig=%s" % sig)
    print("  job identity: %s" % ident)
    print("  behaviour: %s" % canon)
    print("  controls: %d clean; armed reads=%d served=0x%x range=[0x%x,0x%x)"
          % (len(controls), armed[0]["reads"], armed[0]["served"], armed[0]["lo"], armed[0]["hi"]))
    print("  clean: outcome=0 restored==installed base kept ktext IDENTICAL")
    if args.json:
        import json
        print(json.dumps({"result": "SCORE", "sig": sig, "identity": ident, "fields": dict(fields)}))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
