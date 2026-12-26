"""Drill evidence checks only. No restore client, gate imports or authorization output."""
import time
from dataclasses import dataclass
from .ledger import Conflict
from .transactions import checksum


@dataclass(frozen=True)
class Fence:
    # Supplied by an independent authenticated evidence store, never by incident input.
    stream: str
    point_us: int
    cutoff_us: int
    high: int
    evidence_digest: str


def coverage(ledger, fence, now_us):
    """Consider only a bounded stale point within an isolated synthetic stream."""
    if (ledger.stream != fence.stream or not fence.stream.startswith('csdr-drill-')
            or any(type(x) is not int or x <= 0 for x in
                   (fence.high, fence.point_us, fence.cutoff_us, now_us))
            or not fence.point_us < fence.cutoff_us <= now_us
            or not 60_000_000 < now_us-fence.point_us <= 900_000_000):
        raise Conflict('outside proposed exception')
    rows, commits = ledger.read_sealed(fence.high, fence.cutoff_us, time.monotonic()+60, 7200)
    expected = checksum([fence.stream, fence.point_us, fence.cutoff_us, rows, commits])
    if (expected != fence.evidence_digest or not commits[0] <= fence.point_us < commits[-1]
            or fence.cutoff_us-commits[-1] > 60_000_000
            or any(b <= a or b-a > 60_000_000 for a,b in zip(commits, commits[1:]))):
        raise Conflict('insufficient independent coverage')
    return dict(stream=fence.stream, high=fence.high, rowDigest=checksum(rows),receiptDigest=checksum(commits),
                minimumPrefix=sum(t <= fence.point_us for t in commits),
                nativeAgeSeconds=(now_us-fence.point_us)/1e6)


def assess(verified, first, repeat, reconnected_digest):
    """Fail closed. Call only after independently checking candidate ownership and TLS."""
    high=verified['high']
    n=first['nativeRows']
    if (not verified['minimumPrefix'] <= n <= high or first['nativeMissing'] != high-n
            or first['replayed'] != high-n or repeat['nativeRows'] != high or repeat['replayed'] != 0
            or repeat['nativeMissing'] != 0 or reconnected_digest != verified['rowDigest']):
        raise Conflict('candidate mismatch')
    for result in (first, repeat):
        if (result['acknowledged'] != high or result['sha256'] != verified['rowDigest']
                or result['effectiveMissing'] != 0 or not 0 <= result['effectiveRpoSeconds'] <= 60):
            raise Conflict('replay evidence rejected')
    return 'integrity-verified'
