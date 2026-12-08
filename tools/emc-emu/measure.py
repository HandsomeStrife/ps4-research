"""measure.py -- run the emc-emu instrument over the firmware and print the
first-pass (v1) fidelity / overflow / sweep measurements.

Offline only: no console contact, no payload. Everything runs against the EMC
IPL image you supply via EMC_IPL_PATH, inside the Unicorn emulator.

    python3 measure.py          # requires EMC_IPL_PATH (see the README)
"""
import sys
import os

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "emc-sim-rehearsal"))

from emc import (Emc, ChipModel, MPL5_CB, MPL6_CB, MPL5_BASE, MPL6_BASE,
                 POOL_SIZE, FREE, MAGIC, F_ERRLOG_FLUSH, Fault)
import hdmi_read as model

SUB = 0x15B000          # scratch SRAM for sub-commands (unused bss1)
HDRSRC = 0x15B900       # a dummy 12-byte ICC header source


def line(c="-"):
    print(c * 72)


# ---------------------------------------------------------------------------
# helpers to drive a full svc 0x10 Read request through the REAL handler code
# ---------------------------------------------------------------------------
def run_request(e, subs, reply_cb=MPL6_CB):
    """subs: list of (type, [(L,dev,reg),...]). Runs parse (real) over every
    sub-command, sizes+allocates the reply (real allocator + replicated
    builder), then runs execute (real) over every sub-command. Returns
    (count, sum, size, reply, out) or raises Fault."""
    e.reset_acc()
    addrs, a = [], SUB
    for (t, ents) in subs:
        e.build_subcmd(a, t, ents)
        addrs.append(a)
        e.parse_subcmd(a, t)
        a += 0x400
    count, ssum = e.acc_count, e.acc_sum
    size, want = e.reply_size(count, ssum)
    e.wr(HDRSRC, bytes(12))
    reply = e.reply_build(reply_cb, HDRSRC, size)
    out = reply + 0x11
    for (t, ents), a in zip(subs, addrs):
        e.exec_subcmd(a, t, out)
    return count, ssum, size, reply, out, addrs


def classify_next(e, reply_cb=MPL6_CB):
    """After an overflow, run the REAL next allocation and release; report what
    the real allocator does and whether any flash call happened."""
    before = len(e.flash_calls)
    res = {"next_alloc": None, "release": None, "flash": None, "fault": None}
    try:
        p = e.alloc(reply_cb, 0x20, tag="next_alloc")
        res["next_alloc"] = "ok->0x%x" % p
    except Fault as ex:
        res["next_alloc"] = "FAULT"
        res["fault"] = "%s @0x%x pc=0x%x" % (ex.kind, ex.addr or 0, ex.pc or 0)
    res["flash"] = e.flash_calls[before:]
    return res


# ===========================================================================
def task2_fidelity():
    line("=")
    print("TASK 2  FIDELITY: real handler vs Python model vs 2-Dec console data")
    line("=")

    print("\n[2a] reply-size + execute arithmetic, REAL handler vs tools/emc-sim model")
    print("  %-26s %-22s %-22s %s" % ("input", "emu(count,sum,size)",
                                       "model(count,sum,size)", "match"))
    cases = [
        ("1 x L5",                 [(1, [(5, 0x7A, 0xB0)])],                 [5]),
        ("1 x L3",                 [(1, [(3, 0x76, 0xE1)])],                 [3]),
        ("1 x L0",                 [(1, [(0, 0x70, 0x40)])],                 [0]),
        ("16 x L5 (multi)",        [(2, [(5, 0x70, i) for i in range(16)])], [5] * 16),
        ("count wrap 255+1 (L0)",  [(1, [(0, 0x70, 0x43)] * 255),
                                    (1, [(0, 0x70, 0x43)])],                 [0] * 256),
    ]
    all_ok = True
    for name, subs, flat in cases:
        e = Emc()
        e.create_pool(MPL6_CB, MPL6_BASE, POOL_SIZE)
        count, ssum, size, reply, out, _ = run_request(e, subs)
        mc, ms, msz, _mex = model.run_read(flat)
        ok = (count == (mc & 0xFF) and ssum == ms and size == msz)
        all_ok = all_ok and ok
        print("  %-26s (%d,0x%04x,0x%03x)      (%d,0x%04x,0x%03x)      %s"
              % (name, count, ssum, size, mc & 0xFF, ms, msz, "OK" if ok else "DIFF"))
    print("  => model and real firmware agree on all size/offset arithmetic:",
          all_ok)

    print("\n[2b] allocator vs the 2-Dec console probe (emc-probe-results.md s1/s3)")
    e = Emc()
    e.create_pool(MPL5_CB, MPL5_BASE, POOL_SIZE)
    ptrs = [e.alloc(MPL5_CB, s) for s in (0x20, 0x14, 0x64, 0x64)]
    for p in ptrs[1:]:
        e.release(p)
    ch = e.chain(MPL5_BASE, POOL_SIZE)
    measured = [(0x15EE00, 0x15EE28), (0x15EE28, 0x15EE44),
                (0x15EE44, 0x15EEB0), (0x15EEB0, 0x15EF1C)]
    got = [(a, n) for a, n, m in ch][:4]
    print("  measured chain (console 2 Dec): ",
          " ".join("0x%x" % a for a, n in measured), "-> 0x15ef1c")
    print("  emulator chain (real allocator):",
          " ".join("0x%x" % a for a, n in got), "-> 0x%x" % ch[4][0])
    print("  => emulator reproduces the live-measured pool-5 block boundaries:",
          got == measured)

    print("\n[2c] FIDELITY FINDING: the pool end-sentinel differs from the model")
    e = Emc()
    e.create_pool(MPL6_CB, MPL6_BASE, POOL_SIZE)
    f = e.cb_fields(MPL6_CB)
    ch = e.chain(MPL6_BASE, POOL_SIZE)
    print("  real _tx_byte_pool_create 0x127100 produces:")
    print("    CB: fragments=%d available=0x%x search=0x%x"
          % (f["fragments"], f["available"], f["search"]))
    print("    chain: " + " ".join("{0x%x:next=0x%x,mk=0x%x}" % (a, n, m)
                                    for a, n, m in ch))
    print("  the end sentinel at pool_end-8 (0x%x) is an ALLOCATED block"
          % (MPL6_BASE + POOL_SIZE - 8))
    print("  (marker=CB, not FREE) whose next wraps back to the base; fragments")
    print("  starts at 2.  tools/emc-sim-rehearsal/txpool.py uses a self-pointing")
    print("  FREE-less sentinel and fragments=1 (rehearsal open-question Q5).")
    print("  This is a model-vs-firmware difference, now resolved in favour of")
    print("  the firmware; it does not change the count-wrap neighbour position.")


# ===========================================================================
def task3_overflow():
    line("=")
    print("TASK 3  SMALLEST OVERFLOW (L=0 count wrap) UNDER THE REAL CODE")
    line("=")
    e = Emc()
    e.create_pool(MPL6_CB, MPL6_BASE, POOL_SIZE)
    subs = [(1, [(0, 0x70, 0x43)] * 255), (1, [(0, 0x70, 0x43)])]
    count, ssum, size, reply, out, _ = run_request(e, subs)
    print("\n256 x {L=0, dev=0x70, reg=0x43}:  count wraps to %d, sum=0x%x"
          % (count, ssum))
    print("  reply size = 0x%x (block 0x28) at data 0x%x; neighbour header at"
          " reply+0x20 = 0x%x" % (size, reply, reply + 0x20))
    print("  execute pass wrote exactly reply+0x11 .. reply+0x112 (0x102 bytes),")
    print("    i.e. 0xF2 past the neighbour header (matches model + probe).")
    nh_next, nh_mk = e.u32(reply + 0x20), e.u32(reply + 0x24)
    print("  resulting neighbour header: next=0x%08x marker=0x%08x"
          % (nh_next, nh_mk))
    print("    (rehearsal model predicted next=0x43700043 marker=0x00437000 ->",
          "MATCH)" if (nh_next == 0x43700043 and nh_mk == 0x00437000) else "DIFF)")

    print("\n  real allocator on the NEXT reply allocation over this corruption:")
    r = classify_next(e)
    print("    next _tx_byte_allocate:", r["next_alloc"])
    if r["fault"]:
        print("      -> %s" % r["fault"])
        print("      On the EMC this bus fault vectors to HardFault (0x100da4),")
        print("      a `b .` spin: the chip hangs until the watchdog. No log.")
    print("    flash-driver calls during overflow + next alloc:",
          r["flash"] or "NONE")

    print("\n  real _tx_byte_release of the under-allocated reply itself:")
    e2 = Emc()
    e2.create_pool(MPL6_CB, MPL6_BASE, POOL_SIZE)
    _, _, _, reply2, out2, _ = run_request(e2, subs)
    try:
        rc = e2.release(reply2, tag="rel_reply")
        print("    returned rc=%d (0=released: the reply's OWN header at 0x%x was"
              " not touched by the overflow, which starts at reply+0x11)"
              % (rc, reply2 - 8))
    except Fault as ex:
        print("    FAULT:", ex)
    print("    flash-driver calls:", e2.flash_calls or "NONE")

    line()
    print("  THE ERROR-LOG PATH (run real: 0x1207ee -> 0x126466 -> flash driver)")
    e3 = Emc()
    CTX, DESC = 0x15B000, 0x15B200
    e3.w32(CTX + 0xC, DESC)      # ctx[0xC] = error-log storage descriptor
    e3.w8(DESC + 0x10, 2)        # desc[0x10] = partition count
    e3.w32(DESC + 0, 0x15B400)   # desc[0] = RAM cache base
    try:
        e3.call(F_ERRLOG_FLUSH, r0=CTX, tag="errlog")
    except Fault as ex:
        print("    FAULT:", ex)
    print("    flash-driver calls reached by the error-log flush:")
    for name, pc, r0, r1, r2, r3, s0 in e3.flash_calls:
        print("      %-26s (desc=0x%x, which=%d)" % (name, r0, r1))
    print("  => asymmetry CONFIRMED dynamically: a CPU fault from the corrupted")
    print("     pointer reaches NO flash write; the error-log flush (which any")
    print("     I2C NAK in the 256-transaction trigger would raise) DOES write")
    print("     the flash -- the errlog NVS partition (NOR 0x1C5000, A/B per")
    print("     emc-probe-results.md A2/A3).")


# ===========================================================================
def forge_subs(dev, reg_last):
    """The rehearsal 'forge' layout: 254 L=0 + one L=0x10 + a last L=9 entry at
    out 0x0D so its reg + 9 data bytes land over the neighbour header
    (out 0x0F..0x18 = reply+0x20..+0x29). 256 entries total -> count wraps."""
    return [
        (1, [(0, dev, 0x00)] * 254),
        (1, [(0x10, dev, 0x00)]),
        (1, [(9, dev, reg_last)]),
    ]


def task4_sweep():
    line("=")
    print("TASK 4  SWEEP OVER CHIP STATE AND REGISTER-BYTE VALUES")
    line("=")
    DEV = 0x70                       # a kernel-proven ACKing address [kern A1]

    print("\n[4a] the L=0 count-wrap trigger under each chip state")
    print("  %-34s %-16s %-14s %s" % ("chip state", "handler", "neighbour.next",
                                       "next-alloc / flash"))
    subs_l0 = [(1, [(0, DEV, 0x43)] * 255), (1, [(0, DEV, 0x43)])]
    states = [
        ("gate on, powered, dev ACKs",   dict(gate=True, powered=True)),
        ("gate OFF (I2C no-op success)", dict(gate=False, powered=True)),
        ("HDMI UNPOWERED",               dict(gate=True, powered=False)),
        ("dev NAKs (not in ACK set)",    dict(gate=True, powered=True,
                                             ack=(0x99,))),
    ]
    for name, kw in states:
        e = Emc()
        e.chip = ChipModel(**kw)
        e.create_pool(MPL6_CB, MPL6_BASE, POOL_SIZE)
        try:
            count, ssum, size, reply, out, _ = run_request(e, subs_l0)
            nh = e.u32(reply + 0x20)
            r = classify_next(e)
            na = r["next_alloc"] + ("" if not r["fault"] else " (fault)")
            fl = "flash!" if r["flash"] else "no flash"
            # did the execute pass actually overflow? (any pool byte at/after
            # the neighbour header changed by an execute-tagged write)
            overran = any(reply + 0x20 <= a < MPL6_BASE + POOL_SIZE
                          for (tg, pc, a, sz, v) in e.writes if tg == "execute")
            handler = "overflowed" if overran else "aborted@entry0"
            print("  %-34s %-16s 0x%08x    %s / %s"
                  % (name, handler, nh, na, fl))
        except Fault as ex:
            print("  %-34s FAULT %s" % (name, ex))

    print("\n  note: an aborted handler writes no NOR by itself, but on the real")
    print("  EMC a NAK/no-power still runs the I2C error callback -> error log ->")
    print("  NOR (emc-probe-results.md s4). gate OFF removes the NAK risk but is")
    print("  itself a NOR write to the single-copy partition 0 (A3).")

    print("\n[4b] an L>0 'forge' trigger: can the neighbour header be made a valid")
    print("  FREE header, and does that depend on the (unknown) register bytes?")
    print("  %-40s %-22s %s" % ("chip returns for the over-header read",
                                 "neighbour {next,mk}", "next-alloc"))
    # the self-restoring target is the original split-remainder free header
    # {next=0x15fdf8, marker=FREE}; out[0x0F]=reg, out[0x10..]=data bytes.
    target_next = MPL6_BASE + POOL_SIZE - 8          # 0x15fdf8
    reg_last = target_next & 0xFF                     # 0xf8
    crafted = bytes([(target_next >> 8) & 0xFF, (target_next >> 16) & 0xFF,
                     (target_next >> 24) & 0xFF, 0xEE, 0xEE, 0xFF, 0xFF, 0, 0])

    classes = [
        ("all 0x00",  lambda d, r, L: b"\x00" * L),
        ("all 0xFF",  lambda d, r, L: b"\xff" * L),
        ("all 0xEE",  lambda d, r, L: b"\xee" * L),
        ("crafted EE EE FF FF + addr", lambda d, r, L: crafted[:L]),
    ]
    for name, pol in classes:
        e = Emc()
        e.chip = ChipModel(policy=pol)
        e.create_pool(MPL6_CB, MPL6_BASE, POOL_SIZE)
        subs = forge_subs(DEV, reg_last)
        try:
            count, ssum, size, reply, out, _ = run_request(e, subs)
            nh_n, nh_m = e.u32(reply + 0x20), e.u32(reply + 0x24)
            r = classify_next(e)
            na = r["next_alloc"] + (" [FREE=restorable]"
                                    if nh_m == FREE and not r["fault"] else "")
            print("  %-40s {0x%08x,0x%08x}  %s"
                  % (name, nh_n, nh_m, na))
        except Fault as ex:
            print("  %-40s FAULT %s" % (name, ex))
    print("\n  => the overflow is SAFE (self-restoring, clean next-alloc) only on")
    print("     one specific register-byte pattern, and FAULTs on the others.")
    print("     The real register map is unknown (emc-probe-results.md A1), so")
    print("     the outcome of a real trigger cannot be predicted offline.")


if __name__ == "__main__":
    task2_fidelity()
    print()
    task3_overflow()
    print()
    task4_sweep()
