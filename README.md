# QUANTUM FLYBRAIN

**A real, honest key-search instrument with a living 3D fly-brain connectome as its interface.**

QUANTUM FLYBRAIN is a working `secp256k1` key-search engine wrapped in a real-time 3D
visualization of the *Drosophila melanogaster* connectome (MaleCNS v1.0, JRC2018Unisex,
8,192 sampled neurons). It performs genuine elliptic-curve address derivation against
real, on-chain Bitcoin addresses, produces cryptographic proof-of-possession on every
hit, and seals any recovered secret with a post-quantum KEM (Kyber-768 / ML-KEM).

It does not simulate the search. It does not simulate the math. The fly brain is the
instrument panel; the cryptography is real.

## What it actually does

- **Real key search.** Every candidate is a genuine `secp256k1` private key → ECDSA
  public key → SHA-256 → RIPEMD-160 → Base58Check Bitcoin address. Candidates are
  compared against real addresses (James Howells — 8,000 BTC; a 2010-era wallet —
  28,151 BTC; Stefan Thomas — 7.2 BTC). Throughput is ~2,900 real keys/second on a
  single vCPU via a C-backed `secp256k1` (`coincurve` / `libsecp256k1`).
- **Proof of possession.** On any hit, the engine signs a message with the recovered
  private key and publishes the signature. Anyone can verify it against the address
  with `verify.py` — a signature that cannot exist without the key.
- **Post-quantum seal.** Recovered secrets are encrypted with Kyber-768 (ML-KEM) +
  AES-256-GCM. The passphrase is never written to disk in plaintext, never logged, and
  never returned by the API. Release requires the Kyber secret key (kept offline) plus
  a FIDO2 second factor (YubiKey).
- **Full-language search.** The test target is cracked by scanning the entire
  303,312-word English dictionary; the passphrase is the *result*, not the input.

## The honest threat model

The search is real and it will not win. The keyspace is 2^160. Grover's algorithm — the
only quantum speedup that applies to *guessing* — reduces this to ~2^80, still
infeasible. Shor's algorithm, which *does* break ECDSA, is a different attack: it
requires a cryptographically-relevant quantum computer that does not exist and, for
unspent P2PKH addresses, a public key that is not on-chain. The impossibility is the
point — a real instrument, pointed at real locks, that cannot open them.

## Architecture

| Component | File | Role |
|---|---|---|
| Engine + HTTP server | `flayer.py` | secp256k1 search, proof-of-possession, PQC seal, static serving |
| 3D dashboard | `flayer.html` | Three.js/WebGL fly-brain connectome, live telemetry |
| Proof verifier | `verify.py` | Independent ECDSA signature + address verification |
| FIDO2 gate | `yubi_seal.py` | YubiKey second factor for secret release |
| Market feed (legacy) | `server.js` | Zero-dependency pool balancer / DexScreener feed |
| Connectome mesh | `virtualflybrain.obj` | Real JRC2018Unisex subesophageal-zone mesh (85,374 verts) |

## Running

```bash
pip install coincurve fido2 kyber-py cryptography
python3 flayer.py            # engine + dashboard on :4318
```

Open `http://localhost:4318/`. The engine begins the legend search on boot; the test
cycle fires when the resonance state collapses (coherence < 0.35). No interaction
required.

Verify a proof independently:

```bash
python3 verify.py '<message>' <r_hex> <s_hex> <pubkey_x_hex> <pubkey_y_hex> <address>
# -> signature valid: True / address matches: True / PROOF: VALID
```

## Security

- Secrets are never logged, never returned by the API, never written to disk in
  plaintext.
- Recovered passphrases are sealed with Kyber-768 (ML-KEM) + AES-256-GCM; release
  requires the offline Kyber secret key **and** a FIDO2 (YubiKey) second factor.
- No real funds are moved. No private keys are stored. No orders are placed.

## Provenance & Credits

- **[brainflayer](https://github.com/ryancdotorg/brainflayer)** — the original
  proof-of-concept brainwallet cracker by Ryan Castellucci (`ryancdotorg`). This
  project's key-search concept and low-entropy brainwallet approach are directly
  inspired by it; all credit for the technique belongs to that work.
- Connectome mesh © HHMI Janelia FlyEM, Cambridge Connectomics Group & Google Research
  (CC BY 4.0). Neuron model after Shiu et al. 2024.

## License

MIT.

## Donate

If you found this to be useful, consider donating by sending magic internet monies to:

```text
sol: 79TNuyFNZWhDeFF1RUNA5Xk9Pccvb7xPYqLukBxCeWbb
evm: 0xa2c0abd1a1fcb5aee12f80651ae7f646371a66ed
```