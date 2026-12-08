#!/usr/bin/env python3
"""Parse XTS-decrypted s1 dumps (dumps/sflash-s1/): secure-loader plaintext header
(cryptx2/cryptx2b) and CoreOS SLB2 + per-entry SELF plaintext headers (cryptx3/cryptx3b).
Read-only. Usage: python3 -I tools/parse_s1.py dumps/sflash-s1"""
import struct, sys, hashlib, os

NONCES = {'60cf8821': 0x23, 'a526938f': 0x26, '8652b2b9': 0x27, '7ae1c843': 0x2d,
          '561459fd': 0x31, '3b525f89': 0x32}  # psdevwiki Secure_Loader revision table

def slb2(d):
    mag, ver, flags, cnt, blocks = struct.unpack_from('<4sIIII', d, 0)
    assert mag == b'SLB2', mag
    ents = []
    for i in range(cnt):
        bo, sz, r1, r2, name = struct.unpack_from('<IIII16s', d, 0x20 + i * 0x30)
        ents.append((name.rstrip(b'\0').decode('latin1'), bo, sz, r1, r2))
    return ver, flags, blocks, ents

def secure_loader(s):
    magic, hs, ep, bs = struct.unpack_from('<4sIII', s, 0)
    return dict(magic=magic.hex(), hdr_size=hs, entry=ep, body_size=bs,
                body_sha256=s[0x20:0x40].hex(), rev_nonce=s[0x120:0x140].hex(),
                rev=NONCES.get(s[0x120:0x124].hex()), footer_end=hs + bs + 0x100)

def self_hdr(e):
    mag, ver, mode, endian, attr, ktype, hsz, msz, fsz, nent, flags = \
        struct.unpack_from('<IBBBBIHHQHH', e, 0)
    segs = [struct.unpack_from('<QQQQ', e, 0x20 + i * 0x20) for i in range(nent)]
    eo = 0x20 + nent * 0x20
    elf = e[eo:eo + 0x40]
    cls = elf[4]
    if cls == 1:
        etype, emach, _, entry, phoff = struct.unpack_from('<HHIII', elf, 0x10)
        phentsz, phnum = struct.unpack_from('<HH', elf, 0x2a); ehsz = 0x34
    else:
        etype, emach, _, entry, phoff = struct.unpack_from('<HHIQQ', elf, 0x10)
        phentsz, phnum = struct.unpack_from('<HH', elf, 0x36); ehsz = 0x40
    phdrs = []
    for i in range(phnum):
        o = eo + ehsz + i * phentsz
        if cls == 1:
            t, off, va, pa, fs, ms, fl, al = struct.unpack_from('<8I', e, o)
        else:
            t, fl, off, va, pa, fs, ms, al = struct.unpack_from('<IIQQQQQQ', e, o)
        phdrs.append((t, off, va, fs, ms, fl))
    xo = (eo + ehsz + phnum * phentsz + 0xf) & ~0xf
    paid, ptype, appv, fwv = struct.unpack_from('<QQQQ', e, xo)
    return dict(key_type=ktype, program_type=(ktype >> 8) & 0xff, hdr_size=hsz, meta_size=msz,
                file_size=fsz, nseg=nent, flags=flags, segs=segs, elf_class=32 if cls == 1 else 64,
                e_type=etype, e_machine=emach, entry=entry, phdrs=phdrs, paid=paid, ptype=ptype,
                app_ver=appv, fw_ver=fwv, digest=e[xo + 0x20:xo + 0x40].hex(), ext_off=xo)

def main(dirn):
    for n in ('cryptx2', 'cryptx2b'):
        d = open(os.path.join(dirn, f'sflash0s1.{n}.bin'), 'rb').read()
        ver, flags, blocks, ents = slb2(d)
        print(f'== {n}: SLB2 v{ver} flags={flags} blocks=0x{blocks:x}')
        for name, bo, sz, *_ in ents:
            s = d[bo * 512:bo * 512 + sz]
            sl = secure_loader(s)
            print(f'  {name} @0x{bo*512:x} size=0x{sz:x} sha256={hashlib.sha256(s).hexdigest()}')
            for k, v in sl.items():
                print(f'    {k}: {hex(v) if isinstance(v, int) else v}')
    for n in ('cryptx3', 'cryptx3b'):
        d = open(os.path.join(dirn, f'sflash0s1.{n}.bin'), 'rb').read()
        ver, flags, blocks, ents = slb2(d)
        print(f'== {n}: SLB2 v{ver} flags={flags} entries={len(ents)} blocks=0x{blocks:x} (0x{blocks*512:x} B)')
        for name, bo, sz, *_ in ents:
            e = d[bo * 512:bo * 512 + sz]
            h = self_hdr(e)
            print(f'  {name:9s} blk=0x{bo:05x} size=0x{sz:06x} sha256={hashlib.sha256(e).hexdigest()[:16]} '
                  f'ptype_byte=0x{h["program_type"]:x} hdr=0x{h["hdr_size"]:x} meta=0x{h["meta_size"]:x} '
                  f'ELF{h["elf_class"]} e_type=0x{h["e_type"]:x} e_machine=0x{h["e_machine"]:x} entry=0x{h["entry"]:x}')
            print(f'            paid=0x{h["paid"]:016x} ptype=0x{h["ptype"]:x} app_ver=0x{h["app_ver"]:016x} '
                  f'fw_ver=0x{h["fw_ver"]:016x} nseg={h["nseg"]} digest={h["digest"]}')
            for (t, off, va, fs, ms, fl) in h['phdrs']:
                print(f'            phdr type=0x{t:x} off=0x{off:x} va=0x{va:x} filesz=0x{fs:x} memsz=0x{ms:x} flags=0x{fl:x}')

if __name__ == '__main__':
    if len(sys.argv) != 2:
        sys.exit("usage: parse_s1.py /path/to/your/private-decrypted-s1-directory")
    dirn = sys.argv[1]
    if not os.path.isdir(dirn):
        sys.exit("parse_s1: supply your own decrypted s1 directory; no firmware is bundled")
    main(dirn)
