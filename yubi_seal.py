#!/usr/bin/env python3
"""
YubiKey FIDO2 second-factor gate for the FLYER seal.

  setup    : register a resident credential on the YubiKey (touch + PIN). Run once.
  release  : require a live FIDO2 assertion (touch + PIN), then decrypt the sealed blob.

The Kyber secret key (kyber_sk.b64) is the FIRST factor (offline, on the backup disk).
The YubiKey is the SECOND factor: no release without a physical touch + PIN.
"""
import base64, json, os, sys, getpass
from fido2.hid import CtapHidDevice
from fido2.client import Fido2Client, DefaultClientDataCollector, UserInteraction
from fido2.webauthn import (
    PublicKeyCredentialCreationOptions, PublicKeyCredentialRpEntity,
    PublicKeyCredentialUserEntity, ResidentKeyRequirement, AuthenticatorSelectionCriteria,
    PublicKeyCredentialRequestOptions, PublicKeyCredentialDescriptor, PublicKeyCredentialType,
    PublicKeyCredentialParameters,
)
from fido2.utils import sha256

RP_ID = "localhost"
CRED_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "yubi_cred.json")

class UI(UserInteraction):
    def prompt_up(self): print("👉 TOUCH the YubiKey now...", flush=True)
    def request_pin(self): return getpass.getpass("YubiKey PIN: ")
    def request_uv(self): return True

def _client():
    devs = list(CtapHidDevice.list_devices())
    if not devs: sys.exit("No YubiKey found — plug it in.")
    return Fido2Client(devs[0], DefaultClientDataCollector(origin="https://localhost"), UI())

def setup():
    client = _client()
    options = PublicKeyCredentialCreationOptions(
        rp=PublicKeyCredentialRpEntity(id=RP_ID, name="flybrain-seal"),
        user=PublicKeyCredentialUserEntity(id=sha256(b"owner"), name="owner", display_name="Owner"),
        challenge=os.urandom(32),
        pub_key_cred_params=[PublicKeyCredentialParameters(type=PublicKeyCredentialType.PUBLIC_KEY, alg=-7)],
        authenticator_selection=AuthenticatorSelectionCriteria(resident_key=ResidentKeyRequirement.REQUIRED),
    )
    reg = client.make_credential(options)
    auth = reg.response.attestation_object.auth_data
    cred = {
        "credential_id": base64.b64encode(auth.credential_id).decode(),
        "public_key": base64.b64encode(auth.credential_public_key).decode(),
    }
    json.dump(cred, open(CRED_FILE, "w"))
    print("Credential registered →", CRED_FILE)

def release(blob_b64, sk_path):
    cred = json.load(open(CRED_FILE))
    client = _client()
    options = PublicKeyCredentialRequestOptions(
        challenge=os.urandom(32),
        allow_credentials=[PublicKeyCredentialDescriptor(
            type=PublicKeyCredentialType.PUBLIC_KEY,
            id=base64.b64decode(cred["credential_id"]))],
    )
    assertion = client.get_assertion(options)     # requires touch + PIN
    # decrypt with the Kyber secret (first factor)
    from kyber_py.kyber import Kyber768
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    sk = base64.b64decode(open(sk_path).read().strip())
    blob = base64.b64decode(blob_b64)
    kyber_ct, nonce, aes_ct = blob[:1088], blob[1088:1100], blob[1100:]
    shared = Kyber768.decaps(sk, kyber_ct)
    print(AESGCM(shared).decrypt(nonce, aes_ct, None).decode())

if __name__ == "__main__":
    if len(sys.argv) < 2: sys.exit(__doc__)
    if sys.argv[1] == "setup": setup()
    elif sys.argv[1] == "release" and len(sys.argv) == 4: release(sys.argv[2], sys.argv[3])
    else: sys.exit(__doc__)