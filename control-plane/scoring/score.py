def resilience_score(
    rto_passed: bool,
    rpo_passed: bool | None,
    failed_requests: int,
    request_count: int,
) -> float:
    if failed_requests < 0:
        raise ValueError("failed requests cannot be negative")
    if request_count < 0:
        raise ValueError("request count cannot be negative")
    if failed_requests > request_count:
        raise ValueError("failed requests cannot exceed request count")

    rto_score = 40.0 if rto_passed else 0.0
    rpo_score = 30.0 if rpo_passed else 0.0

    if request_count == 0:
        availability_score = 30.0
    else:
        failure_ratio = failed_requests / request_count
        availability_score = round(max(0.0, 30.0 * (1.0 - failure_ratio)), 2)

    if rpo_passed is None:
        return round((rto_score + availability_score) * 100 / 70, 2)
    return round(rto_score + rpo_score + availability_score, 2)
