"""Offline reference model of the EMC HDMI svc 0x10 "Read" handler arithmetic.

Models the two documented passes of the HDMI msg-0 Read handler so the reply
size and the execute-pass offset arithmetic can be checked mechanically.

This is analysis of documented behaviour only. It models *sizes and offsets*,
never byte content: it does not fabricate device/register values, does not
emit any ICC message, groom or trigger, and nothing here is sent to hardware.
Per-byte I2C contents come from the HDMI IC and are deliberately NOT modelled.

Source (emc-ipl-audit.md s3, code at 0x116794 / 0x11d982 / 0x11dc1a /
0x11e37c [asm]; reply allocator notes emc-probe-results.md s2/A2):

    FUN_0011dc1a(body, len, 1, &acc, parse=1, 0);   # parse pass
    size = acc.count ? (u16)(acc.sum + 0x25) : 0x20; # 0x116802 reply-size rule
    FUN_001036ca(msg, &reply, size);                 # pool alloc (clamp >=0x20)
    FUN_0011e37c(body, len, &acc, reply + 0x11);     # execute pass

    # sub-command 1 (Read), per entry (0x11d982):
    if parse:  acc.count++; acc.sum += L + 3;        # 0x11d9cc..0x11d9d8
    else:      write {L, dev, reg} + L data bytes at out[acc.off];
               acc.off += L + 3;                     # 0x11da26 strb -> u8

acc = {u8 count, u8 off, u16 sum}. count and off are 8-bit and WRAP; sum is
16-bit and wraps. out = reply + 0x11.
"""

U8 = 0xFF
U16 = 0xFFFF

REPLY_HDR = 0x11        # execute pass writes from reply+0x11 (0x11e37c) [asm]
MIN_REPLY = 0x20        # reply allocator clamps size up to 0x20 (A2) [asm]
REPLY_CONST_EMPTY = 0x20   # count==0 -> 0x20 (0x116802) [asm]
REPLY_SUM_ADD = 0x25       # count!=0 -> (sum + 0x25) & 0xFFFF [asm]


def parse_pass(entry_lengths):
    """Accumulate the u8 count and u16 sum over Read entries.

    `entry_lengths` is the flattened list of per-entry L values across all
    Read sub-commands (type 1 "single" repeats one entry num times; type 2
    "multi" steps through num entries -- both just contribute `num` L values).

    Returns (count, sum) with the hardware's u8/u16 wrapping applied.
    """
    count = 0
    s = 0
    for L in entry_lengths:
        count = (count + 1) & U8          # strb -> u8, wraps at 256
        s = (s + L + 3) & U16             # strh -> u16, wraps at 65536
    return count, s


def reply_size(count, sum_):
    """The documented reply-size rule (0x116802) plus the allocator clamp.

    size = count ? (u16)(sum + 0x25) : 0x20   # emc-ipl-audit.md s3 [asm]
    then the reply allocator (0x1036ca) clamps the request up to MIN_REPLY
    (emc-probe-results.md A2: "allocates max(size, 0x20)").
    """
    if count == 0:
        size = REPLY_CONST_EMPTY
    else:
        size = (sum_ + REPLY_SUM_ADD) & U16
    return max(size, MIN_REPLY)


def execute_pass(entry_lengths):
    """Replay the execute pass as pure offset arithmetic (no byte content).

    Returns a dict:
      writes       : list of (off, span, L) -- for each entry, the u8 running
                     offset it wrote at, the number of bytes it covered
                     (L + 3: the 3 header bytes {L,dev,reg} plus L data), and L.
      touched      : sorted set of out-relative offsets any entry wrote.
      max_off      : highest out-relative offset written (0-based).
      last_writer  : {offset: (field, entry_index[, k])} -- which entry/field
                     last wrote each offset. field in {'len','dev','reg','data'}.
                     This reproduces the "last writer wins" bookkeeping the
                     notes computed by hand; it assigns NO concrete byte values.
    """
    off = 0
    writes = []
    touched = set()
    last_writer = {}
    for idx, L in enumerate(entry_lengths):
        writes.append((off, L + 3, L))
        # {L, dev, reg} header bytes
        for j, field in enumerate(("len", "dev", "reg")):
            o = (off + j)            # note: real HW offset is out+off+j; the
            touched.add(o)           # running index itself is the u8 `off`;
            last_writer[o] = (field, idx)   # j (0..2) and data do not wrap off
        # L data bytes (content from I2C -- not modelled)
        for k in range(L):
            o = off + 3 + k
            touched.add(o)
            last_writer[o] = ("data", idx, k)
        off = (off + L + 3) & U8     # 0x11da26 strb -> u8 running offset
    return {
        "writes": writes,
        "touched": sorted(touched),
        "max_off": max(touched) if touched else -1,
        "last_writer": last_writer,
    }


def run_read(entry_lengths):
    """Model one HDMI Read request end to end (size + offset arithmetic only).

    Returns (count, sum, reply_sz, exec_info). Produces no bytes.
    """
    count, s = parse_pass(entry_lengths)
    reply_sz = reply_size(count, s)
    exec_info = execute_pass(entry_lengths)
    return count, s, reply_sz, exec_info
