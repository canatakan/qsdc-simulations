from __future__ import annotations

import math

from ..metrics import PER_STATE


def series_name(series: str) -> str:
    return series.replace("_", " ")


def rate_text(metric: str, value: float, decimals: int = 3) -> str:
    # Below 0.01% keeps one significant digit, so only an exact zero reads 0%.
    if math.isnan(value):
        return "—"
    if metric in PER_STATE:
        return f"{value:.{decimals}f}"
    if value == 0:
        return "0%"

    percent = 100 * value
    digits = max(2, -math.floor(math.log10(abs(percent))))
    return f"{percent:.{digits}f}%"


def duration(seconds: float) -> str:
    if seconds < 1:
        return f"{seconds * 1000:.1f} ms"
    if seconds < 60:
        return f"{seconds:.2f} s"

    minutes, seconds = divmod(round(seconds), 60)
    if minutes < 60:
        return f"{minutes} min {seconds:02d} s"

    hours, minutes = divmod(minutes, 60)
    return f"{hours} h {minutes:02d} min"
