"""Independent custodian checks. No writes or restore privileges."""
from control_plane.recovery.dr_acceptance import Fence, coverage
from control_plane.recovery.dr_client import COUNT, require
from control_plane.recovery.transactions import checksum


def verify_capture(ledger, capture, point_us, decision_us, started):
    """Use an independently retained, authenticated synchronous writer response."""
    require(capture['stream']==ledger.stream and len(capture['receipts'])==COUNT)
    rows,observed=[],[]
    for seq,entry in enumerate(capture['receipts'],1):
        i,stamp,amount,ack=entry
        require(all(type(x) is int for x in entry) and seq==i and amount==100+i
                and started*10**6<=stamp<=ack<=capture['cutoff_us'])
        rows.append((i,stamp,amount))
        observed.append(ack)
    cutoff=capture['cutoff_us']
    require(cutoff<=(started+900)*10**6 and decision_us<=(started+3600)*10**6)
    digest=checksum([ledger.stream,point_us,cutoff,rows,observed])
    fence=Fence(ledger.stream,point_us,cutoff,COUNT,digest)
    coverage(ledger,fence,decision_us)
    return dict(stream=fence.stream,point_us=point_us,cutoff_us=cutoff,high=COUNT,
                evidence_digest=digest,decision_us=decision_us)
