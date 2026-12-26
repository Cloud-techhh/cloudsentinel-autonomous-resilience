def calculate_rto(started_at_epoch: float, recovered_at_epoch: float) -> float:
    actual = recovered_at_epoch - started_at_epoch
    if actual < 0:
        raise ValueError("recovery timestamp cannot precede failure timestamp")
    return round(actual, 3)


def evaluate_rto(actual_rto: float, target_rto: float) -> bool:
    if actual_rto < 0:
        raise ValueError("actual RTO cannot be negative")
    if target_rto <= 0:
        raise ValueError("target RTO must be positive")
    return actual_rto <= target_rto
