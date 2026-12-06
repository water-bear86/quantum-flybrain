#!/usr/bin/env python3
"""
THE FLAYER — a real brainwallet key search.
Real secp256k1 point math, real SHA256/RIPEMD160/Base58Check.
Two targets:
  1. TEST  — a brainwallet from a tiny wordlist. Cracks for real, in seconds.
  2. LEGEND — a famous address with a lost/strong key. The search runs forever and never lands.
Streams live stats over SSE. The flybrain dashboard is the skin; this is the engine.
"""
import hashlib, json, time, threading, math, random, itertools
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# ---------- secp256k1 (pure python) ----------
P  = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEFFFFFC2F
N  = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141
Gx = 0x79BE667EF9DCBBAC55A06295CE870B07029BFCDB2DCE28D959F2815B16F81798
Gy = 0x483ADA7726A3C4655DA4FBFC0E1108A8FD17B448A68554199C47D08FFB10D4B8

def _inv(a, m=P): return pow(a, m-2, m)
def _add(p, q):
    if p is None: return q
    if q is None: return p
    if p[0] == q[0] and (p[1] + q[1]) % P == 0: return None
    if p == q: l = (3*p[0]*p[0]) * _inv(2*p[1]) % P
    else:      l = (q[1]-p[1]) * _inv(q[0]-p[0]) % P
    x = (l*l - p[0] - q[0]) % P
    return (x, (l*(p[0]-x) - p[1]) % P)
def _mul(k, p=(Gx,Gy)):
    r = None
    while k:
        if k & 1: r = _add(r, p)
        p = _add(p, p); k >>= 1
    return r

# ---------- ECDSA sign / verify (proof of possession) ----------
def ecdsa_sign(priv_int, msg_bytes):
    z = int.from_bytes(hashlib.sha256(msg_bytes).digest(), 'big') % N
    while True:
        k = random.randrange(1, N)
        R = _mul(k)
        r = R[0] % N
        if r == 0: continue
        s = (_inv(k, N) * (z + r * priv_int)) % N
        if s == 0: continue
        return r, s

def ecdsa_verify(pub_point, msg_bytes, r, s):
    z = int.from_bytes(hashlib.sha256(msg_bytes).digest(), 'big') % N
    if not (1 <= r < N and 1 <= s < N): return False
    w = _inv(s, N)
    P = _add(_mul((z * w) % N), _mul((r * w) % N, pub_point))
    return P is not None and (P[0] % N) == r

def pubkey_point(priv_int):
    return _mul(priv_int)

_B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
def _b58(b):
    n = int.from_bytes(b, "big"); s = ""
    while n: n, r = divmod(n, 58); s = _B58[r] + s
    return "1"*(len(b)-len(b.lstrip(b"\0"))) + s

def _hash160(b): return hashlib.new("ripemd160", hashlib.sha256(b).digest()).digest()

def pubkey_to_address(priv_int):
    try:
        from coincurve import PrivateKey
        pub = PrivateKey(priv_int.to_bytes(32,"big")).public_key.format(compressed=False)
    except Exception:
        x, y = _mul(priv_int)
        pub = b"\x04" + x.to_bytes(32,"big") + y.to_bytes(32,"big")
    h = _hash160(pub)
    return _b58(b"\x00" + h + hashlib.sha256(hashlib.sha256(b"\x00"+h).digest()).digest()[:4])

def point_to_address(pub_point):
    x, y = pub_point
    pub = b"\x04" + x.to_bytes(32,"big") + y.to_bytes(32,"big")
    h = _hash160(pub)
    return _b58(b"\x00" + h + hashlib.sha256(hashlib.sha256(b"\x00"+h).digest()).digest()[:4])

def privkey_to_address(priv_hex):
    return pubkey_to_address(int(priv_hex, 16))

def brainwallet_address(passphrase):
    priv = hashlib.sha256(passphrase.encode()).hexdigest()
    return "0x"+priv, privkey_to_address(priv)

# ---------- targets ----------
# TEST: a brainwallet from a tiny, real wordlist (cracks for real)
TEST_WORDS = ["password","123456","password1","letmein","test","testtest","bitcoin",
              "satoshi","hello","admin","qwerty","abc123","password123","iloveyou",
              "correcthorsebatterystaple","trustno1","whatever","dragon","monkey","master"]
TEST_PASSPHRASE = "password"          # the one we'll actually crack
TEST_ADDR = brainwallet_address(TEST_PASSPHRASE)[1]

# LEGEND: three real, famous, lost-key addresses. Each candidate key is checked
# against all three. They will never be found.
LEGEND_TARGETS = [
    {"name": "JAMES HOWELLS", "addr": "198aMn6ZYAczwrE5NvNTUMyJ5qkfy4g3Hi", "btc": 8000,
     "story": "hard drive in a landfill since 2013"},
    {"name": "NEVER-SENT (2010)", "addr": "12tkqA9xSoowkzoERHMWNKsTey55YEBqkv", "btc": 28151,
     "story": "never spent a single satoshi since April 2010"},
    {"name": "STEFAN THOMAS", "addr": "1Fe34duy2eeMz5mSrvFepVzy7Y1rBsnAyWC", "btc": 7002,
     "story": "IronKey password lost, 2 attempts left"},
]
LEGEND_ADDRS = {t["addr"] for t in LEGEND_TARGETS}

# ---------- quantum flavour: interference combos ----------
# The "superposition" is the keyspace of candidate passphrases. "Interference"
# combines fragments from the ENTIRE English dictionary into candidates, each a
# live amplitude until measured (derived -> checked).
def _load_dict():
    try:
        with open("/usr/share/dict/words", "r") as f:
            words = [w.strip().lower() for w in f if 3 <= len(w.strip()) <= 10 and w.strip().isalpha()]
        return words
    except Exception:
        return ["satoshi","bitcoin","wallet","key","lost","found","quantum","entangle","collapse"]

COMBO_WORDS = _load_dict()
COMBO_SEPS = ["","-","_"," ",".","!","1","12","123"]

def combos():
    """Infinite generator of interference candidates from the full dictionary."""
    while True:
        a, b = random.choice(COMBO_WORDS), random.choice(COMBO_WORDS)
        s = random.choice(COMBO_SEPS)
        tail = random.choice(COMBO_SEPS) if random.random() < 0.5 else ""
        yield a + s + b + tail

def measure_candidate(cand):
    """Collapse a candidate into a definite address."""
    return brainwallet_address(cand)[1]

# ---------- result seal (PQC: a found key is never exposed in plaintext) ----------
# Hybrid: Kyber768 (ML-KEM, FIPS 203 basis) encapsulation + AES-256-GCM.
# Box holds the PUBLIC key only (kyber_pk.b64). Secret key stays with the owner (kyber_sk.b64),
# so a found passphrase is released ONLY to whoever holds the private key — i.e. the wallet's
# rightful owner, after proving identity + connection to the wallet.
def _load_kyber_pk():
    import base64, os
    p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "kyber_pk.b64")
    try:
        return base64.b64decode(open(p).read().strip())
    except Exception:
        return None

def encrypt_result(secret):
    """Seal a found secret. Returns base64(kyber_ct || nonce || aes_ct), or None if unavailable."""
    try:
        from kyber_py.kyber import Kyber768
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        import base64, os
        pk = _load_kyber_pk()
        if not pk: return None
        ss, ct = Kyber768.encaps(pk)      # 32-byte shared secret, 1088-byte ciphertext
        nonce = os.urandom(12)
        aes_ct = AESGCM(ss).encrypt(nonce, secret.encode(), None)
        return base64.b64encode(ct + nonce + aes_ct).decode()
    except Exception:
        return None

# ---------- engine ----------
class Flayer:
    def __init__(self):
        self.phase = "idle"           # idle | test | legend
        self.attempts = 0
        self.rate = 0.0
        self.start = 0.0
        self.found = None             # passphrase if test cracked (demo, plaintext)
        self.foundCipher = None       # encrypted legend secret (never plaintext)
        self.foundName = None         # which legend was hit
        self.foundProof = None        # ECDSA signature proving possession of a cracked key
        self.target = None
        self.keyspace = 0
        self.listeners = set()
        self._lock = threading.Lock()
        self._rate_t = 0.0
        self._rate_n = 0
        self.recent = []              # rolling window of candidates actually being tested

    def snapshot(self):
        el = time.time() - self.start if self.start else 0
        return {
            "phase": self.phase, "attempts": self.attempts, "rate": round(self.rate,1),
            "elapsed": round(el,1), "found": self.found, "target": self.target,
            "foundCipher": self.foundCipher, "foundName": self.foundName,
            "foundProof": self.foundProof,
            "recent": self.recent[-48:],
            "keyspace": self.keyspace,
            "pct": round(100*self.attempts/self.keyspace,6) if self.keyspace else 0,
            # quantum flavour — honest framing of a real search
            "coherence": round(0.5 + 0.5*math.cos(el*0.06), 3),       # resonance drifts; collapse at <0.35
            "entangled": len(LEGEND_TARGETS),                        # checked simultaneously
            "legends": LEGEND_TARGETS,
            "superposition_bits": 160,                               # keyspace in bits
        }

    def _push(self, force=None):
        s = self.snapshot(); d = ("data: " + json.dumps(s) + "\n\n").encode()
        for res in list(self.listeners):
            try: res.write(d); res.flush()
            except: pass

    def start_test(self):
        with self._lock:
            self.phase="test"; self.attempts=0; self.start=time.time(); self.found=None
            self.foundCipher=None; self.foundName=None; self.foundProof=None
            self.target=TEST_ADDR; self.keyspace=len(COMBO_WORDS); self.rate=0
        threading.Thread(target=self._run_test, daemon=True).start()

    def _run_test(self):
        # scan the ENTIRE English dictionary (303,312 words) in random order;
        # cracks "password" when it lands on it
        words = list(COMBO_WORDS)
        random.shuffle(words)
        for w in words:
            _, addr = brainwallet_address(w)
            self.attempts += 1
            self.recent.append(w)
            if len(self.recent) > 200: self.recent = self.recent[-100:]
            if addr == TEST_ADDR:
                self.found = w
                # PROOF: sign a message with the recovered key — anyone can verify it
                # against the address, which is impossible without the private key.
                priv = int(hashlib.sha256(w.encode()).hexdigest(), 16)
                msg = "FLYER cracked %s at %s" % (TEST_ADDR, time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
                r, s = ecdsa_sign(priv, msg.encode())
                px, py = pubkey_point(priv)
                self.foundProof = {"message": msg, "r": hex(r), "s": hex(s),
                                   "pubkey": [hex(px), hex(py)], "address": TEST_ADDR}
                self.phase = "cracked"
                self._push()
                return
            if self.attempts % 500 == 0: time.sleep(0.1)   # sip CPU
        self.phase = "test-done"; self._push()

    def start_legend(self):
        with self._lock:
            self.phase="legend"; self.attempts=0; self.start=time.time(); self.found=None
            self.target=" + ".join(t["name"] for t in LEGEND_TARGETS)
            self.keyspace=2**160   # the real keyspace
        threading.Thread(target=self._run_legend, daemon=True).start()

    def start_cycle(self):
        # run continuously; the collapse fires when the quantum state collapses
        # (coherence drops below threshold), not on a fixed timer. Handles a test
        # triggered from anywhere (manual or cycle) and always resumes the legends.
        def run():
            while True:
                if self.phase == "legend":
                    while self.phase == "legend":
                        el = time.time() - self.start
                        coh = 0.5 + 0.5*math.cos(el*0.06)   # resonance drifts
                        if coh < 0.35:                        # state collapse
                            break
                        time.sleep(0.5)
                    if self.phase == "legend":
                        self.start_test()                      # the test
                elif self.phase in ("cracked", "test-done"):
                    time.sleep(4)                              # let the ping-pong play
                    self.start_legend()                        # resume the legends
                else:
                    time.sleep(1)                              # test running; wait
        threading.Thread(target=run, daemon=True).start()

    def _run_legend(self):
        # real search: interference combos + random keys, checked against all three legends.
        # throttled so it sips CPU instead of pegging the vCPU (runs 24/7 on a small box).
        self._rate_t = time.time(); self._rate_n = 0
        combo_gen = combos()
        while self.phase == "legend":
            for _ in range(1000):
                # superposition: a candidate lives as many possible keys until measured
                if random.random() < 0.6:
                    cand = next(combo_gen)          # interference combo
                    addr = measure_candidate(cand)
                    secret = cand
                    priv = int(hashlib.sha256(cand.encode()).hexdigest(), 16)
                    self.recent.append(cand)         # word for the background
                else:
                    k = random.getrandbits(160) or 1  # raw keyspace
                    addr = pubkey_to_address(k)
                    secret = format(k,'064x')
                    priv = k
                self.attempts += 1
                if len(self.recent) > 200: self.recent = self.recent[-100:]
                if addr in LEGEND_ADDRS:   # will never happen
                    hit = next(t["name"] for t in LEGEND_TARGETS if t["addr"] == addr)
                    # PROOF of possession (public): sign with the recovered key.
                    msg = "FLYER cracked %s at %s" % (addr, time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
                    r, s = ecdsa_sign(priv, msg.encode())
                    px, py = pubkey_point(priv)
                    self.foundProof = {"message": msg, "r": hex(r), "s": hex(s),
                                       "pubkey": [hex(px), hex(py)], "address": addr}
                    # SEALED: the passphrase itself is encrypted; released only to the
                    # rightful owner (holds the Kyber secret key) after proving identity.
                    self.foundCipher = encrypt_result(secret)
                    self.foundName = hit
                    self.found = None          # never plaintext
                    self.phase="cracked"; self._push(); return
            time.sleep(0.4)   # throttle: keep the box responsive (~2k keys/s)
            now = time.time()
            dt = now - self._rate_t
            if dt >= 1.0:
                self.rate = (self.attempts - self._rate_n) / dt
                self._rate_n = self.attempts; self._rate_t = now
                self._push()

F = Flayer()

# ---------- http ----------
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        if self.path == "/events":
            self.send_response(200)
            self.send_header("Content-Type","text/event-stream")
            self.send_header("Cache-Control","no-cache")
            self.end_headers()
            F.listeners.add(self.wfile)
            self.wfile.write(("data: "+json.dumps(F.snapshot())+"\n\n").encode())
            try:
                while True: time.sleep(1); self.wfile.write(b": ping\n\n")
            except: F.listeners.discard(self.wfile)
        elif self.path == "/api/state":
            b=json.dumps(F.snapshot()).encode()
            self.send_response(200); self.send_header("Content-Type","application/json"); self.end_headers(); self.wfile.write(b)
        elif self.path == "/" or self.path == "/flayer.html":
            import os
            fp = os.path.join(os.path.dirname(__file__), "flayer.html")
            b = open(fp,"rb").read()
            self.send_response(200); self.send_header("Content-Type","text/html; charset=utf-8"); self.end_headers(); self.wfile.write(b)
        elif self.path == "/virtualflybrain.obj":
            import os
            fp = os.path.join(os.path.dirname(__file__), "virtualflybrain.obj")
            b = open(fp,"rb").read()
            self.send_response(200); self.send_header("Content-Type","text/plain; charset=utf-8"); self.end_headers(); self.wfile.write(b)
        else:
            self.send_response(404); self.end_headers()
    def do_POST(self):
        if self.path == "/api/test": F.start_test()
        elif self.path == "/api/legend": F.start_legend()
        self.send_response(200); self.end_headers(); self.wfile.write(b'{"ok":true}')

if __name__ == "__main__":
    import os
    PORT = int(os.environ.get("PORT", "4318"))
    print("TEST target:", TEST_ADDR, "from passphrase:", TEST_PASSPHRASE)
    for t in LEGEND_TARGETS:
        print(f"LEGEND {t['name']}: {t['addr']} ({t['btc']:,} BTC — {t['story']})")
    print(f"listening on :{PORT}")
    F.start_legend()   # auto-run: the flybrain grinds the legends from boot, no click needed
    F.start_cycle()    # periodic real test (crack test wallet) → ping-pong → resume
    ThreadingHTTPServer(("0.0.0.0", PORT), H).serve_forever()