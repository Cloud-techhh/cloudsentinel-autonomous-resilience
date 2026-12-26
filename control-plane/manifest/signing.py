import hashlib
import hmac
import json
import os


def canonical_json(value: dict) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def sign_manifest(manifest: dict, secret: str | None = None) -> dict:
    signing_secret = (secret or os.getenv("CLOUDSENTINEL_MANIFEST_SECRET") or "local-only-manifest-secret").encode()
    canonical = canonical_json(manifest)
    signed = dict(manifest)
    signed["manifestSha256"] = hashlib.sha256(canonical).hexdigest()
    signed["signature"] = hmac.new(signing_secret, canonical, hashlib.sha256).hexdigest()
    return signed


def verify_manifest(signed_manifest: dict, secret: str | None = None) -> bool:
    candidate = dict(signed_manifest)
    signature = candidate.pop("signature", None)
    declared_hash = candidate.pop("manifestSha256", None)
    if not isinstance(signature, str) or not isinstance(declared_hash, str):
        return False

    canonical = canonical_json(candidate)
    signing_secret = (secret or os.getenv("CLOUDSENTINEL_MANIFEST_SECRET") or "local-only-manifest-secret").encode()
    expected_signature = hmac.new(signing_secret, canonical, hashlib.sha256).hexdigest()
    expected_hash = hashlib.sha256(canonical).hexdigest()
    return hmac.compare_digest(signature, expected_signature) and hmac.compare_digest(declared_hash, expected_hash)
