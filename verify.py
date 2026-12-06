#!/usr/bin/env python3
"""
Verify a FLYER proof of possession — no trust required.

  python3 verify.py '<message>' <r_hex> <s_hex> <pubkey_x_hex> <pubkey_y_hex> <address>

Checks (1) the ECDSA signature is valid against the public key, and
(2) the public key hashes to the claimed wallet address.
Both must pass — which is impossible without the private key.
"""
import sys
from flayer import ecdsa_verify, point_to_address

def verify(msg, r_hex, s_hex, px_hex, py_hex, address):
    r, s = int(r_hex, 16), int(s_hex, 16)
    pub = (int(px_hex, 16), int(py_hex, 16))
    sig_ok = ecdsa_verify(pub, msg.encode(), r, s)
    addr_ok = point_to_address(pub) == address
    return sig_ok, addr_ok, point_to_address(pub)

if __name__ == "__main__":
    if len(sys.argv) != 7:
        print(__doc__); sys.exit(1)
    sig_ok, addr_ok, derived = verify(*sys.argv[1:])
    print("signature valid:", sig_ok)
    print("address matches:", addr_ok, "(derived", derived + ")")
    print("PROOF:", "VALID" if (sig_ok and addr_ok) else "INVALID")