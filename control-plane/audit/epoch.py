"""Public, offline verification. Trust pins and checkpoints must come from independent custody."""
import base64
import hashlib
import json
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from control_plane.recovery.assessment import SCOPE, check, digest

EPOCH = "cloudsentinel-healing-v2"
LEGACY = "52e77a4356f4b7cc9368439f44e31a01ea7d20d7a1e7a6239cf074f0e81b9fdb"
FILE = "45d62116ea32b634c2267d7abae69ae2d7cd3d1b002ef02c55fcdaab2dd68ff4"
ALGORITHM = "ECDSA_SHA_256"


def legacy(raw):
    check(hashlib.sha256(raw).hexdigest() == FILE)
    reports = json.loads(raw)["reports"]
    check(len(reports) == 5 and digest(reports) == LEGACY)
    prev = None
    for r in reports:
        check(r["previous"] == prev and r["report"]["scope"] == SCOPE)
        prev = r["signature"]
    return dict(epoch=EPOCH, priorDigest=LEGACY, fileDigest=FILE, count=5,
                authentication="unverifiable-deleted-HMAC", lastLegacySignature=prev)


def encode(data):
    return base64.b64encode(data).decode("ascii")


def decode(text):
    data = base64.b64decode(text, validate=True)
    check(encode(data) == text)
    return data


def public(der):
    key = serialization.load_der_public_key(der)
    check(isinstance(key, ec.EllipticCurvePublicKey) and isinstance(key.curve, ec.SECP256R1))
    check(der == key.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo))
    return key


def kid(der):
    public(der)
    return hashlib.sha256(der).hexdigest()


def message(purpose, body):
    return json.dumps([EPOCH, SCOPE, purpose, body], sort_keys=True, separators=(",", ":"),
                      allow_nan=False).encode()


def verify(der, purpose, body, signature):
    public(der).verify(decode(signature), message(purpose, body), ec.ECDSA(hashes.SHA256()))


def verify_record(record, der):
    check(set(record) == {"body", "signature"})
    b = record["body"]
    check(set(b) == {"epoch","scope","algorithm","keyId","version","sequence","previous",
                     "kind","payload","cursor"})
    check(b["scope"] == SCOPE and b["epoch"] == EPOCH and b["algorithm"] == ALGORITHM)
    check(b["keyId"] == kid(der) and b["kind"] in ("assessment","rotation"))
    check(all(type(b[k]) is int and b[k] > 0 for k in ("version","sequence")))
    verify(der, "record", b, record["signature"])
    return b


def rotation_data(old_der,new_der,version,prev):
    return dict(oldKey=kid(old_der),newKey=kid(new_der),version=version,previous=prev)


def verify_chain(records, trust, checkpoint, authority):
    """Ordered, independently pinned key registry. Explicit terminal hash prevents truncation."""
    check(records and trust and checkpoint == digest(records[-1]))
    prev, version, cursor = LEGACY, 1, None
    seen = set()
    for i, pin in enumerate(trust, 1):
        der = decode(pin["public"])
        check(kid(der) != kid(authority) and kid(der) not in seen and pin["version"] == i)
        seen.add(kid(der))
        check(pin["state"] in ("retired", "revoked", "active"))
        if pin["state"] == "active":
            check(i == len(trust))
        else:
            check(type(pin["last"]) is int and pin["last"] > 0 and pin["checkpoint"])
    for seq, record in enumerate(records, 1):
        if record["body"]["kind"] == "rotation":
            old = trust[version-1]
            check(cursor and old["state"] != "active" and old["last"] == seq-1
                  and old["checkpoint"] == prev and version < len(trust))
            version += 1
        pin = trust[version-1]
        b = verify_record(record, decode(pin["public"]))
        check(b["previous"] == prev and b["sequence"] == seq and b["version"] == version)
        if pin["state"] != "active":
            check(seq <= pin["last"])
        if b["kind"] == "rotation":
            check(b["cursor"] == cursor)
            approval = rotation_data(decode(trust[version-2]["public"]),decode(pin["public"]),version,prev)
            verify(authority,"rotate",approval,b["payload"]["authorization"])
            check(b["payload"] == dict(approval,authorization=b["payload"]["authorization"]))
        else:
            r = b["payload"]
            check(r["scope"] == SCOPE and r["advisoryOnly"] is True and type(r["observed"]) is int)
            check(cursor is None or r["observed"] > cursor["observed"])
            cursor = {k:r[k] for k in ("observed","episode","opened")}
            check(cursor == b["cursor"])
        prev = digest(record)
    check(version == len(trust))
    if trust[-1]["state"] != "active":
        check(trust[-1]["last"] == len(records) and trust[-1]["checkpoint"] == prev)
    return prev
