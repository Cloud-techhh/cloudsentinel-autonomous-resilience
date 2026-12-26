import hashlib
import hmac
import json
import os


class AuditHashChain:
    def __init__(self, secret: str | None = None) -> None:
        self.secret = (secret or os.getenv("CLOUDSENTINEL_AUDIT_SECRET") or os.urandom(32).hex()).encode()

    def sign(self, experiment_id: str, event_type: str, actor: str, payload: dict, previous_hash: str | None) -> str:
        canonical = json.dumps(
            {
                "experiment_id": experiment_id,
                "event_type": event_type,
                "actor": actor,
                "payload": payload,
                "previous_hash": previous_hash,
            },
            sort_keys=True,
            separators=(",", ":"),
        )
        return hmac.new(self.secret, canonical.encode(), hashlib.sha256).hexdigest()

    def verify_chain(self, events: list[dict]) -> bool:
        previous = None
        for event in events:
            if event.get("previous_hash") != previous:
                return False
            expected = self.sign(
                event["experiment_id"],
                event["event_type"],
                event["actor"],
                event["payload"],
                previous,
            )
            if not hmac.compare_digest(event["signature"], expected):
                return False
            previous = event["signature"]
        return True
