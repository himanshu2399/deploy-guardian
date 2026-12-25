"""
Cloud Monitoring metric fetcher.

Pulls request count, error count, and latency distributions
for a specific Cloud Run revision over a rolling time window.

Design note: we query per-revision metrics using the
resource.label.revision_name filter. Cloud Run emits these
automatically — no custom instrumentation needed on the demo service.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from google.cloud import monitoring_v3
from google.protobuf.timestamp_pb2 import Timestamp

from models import MetricSnapshot

logger = logging.getLogger(__name__)


def _make_interval(window_minutes: int) -> monitoring_v3.TimeInterval:
    """Build a TimeInterval proto covering the last N minutes."""
    now = datetime.now(timezone.utc)
    start = now - timedelta(minutes=window_minutes)

    interval = monitoring_v3.TimeInterval()

    end_ts = Timestamp()
    end_ts.FromDatetime(now)
    interval.end_time = end_ts

    start_ts = Timestamp()
    start_ts.FromDatetime(start)
    interval.start_time = start_ts

    return interval


def _sum_points(time_series) -> float:
    """Sum all data points across a list of time series."""
    total = 0.0
    for ts in time_series:
        for point in ts.points:
            total += point.value.int64_value or point.value.double_value
    return total


def _extract_distribution_percentile(time_series, percentile: float) -> float | None:
    """
    Extract a percentile value from distribution time series.

    Cloud Run latency metrics come as distributions (buckets).
    We walk the buckets to find the value at the given percentile.
    Returns None if there's no data.
    """
    # Merge all distribution points into a single bucket array
    merged_counts: list[int] = []
    merged_bounds: list[float] = []
    total_count = 0

    for ts in time_series:
        for point in ts.points:
            dist = point.value.distribution_value
            if not dist.bucket_counts:
                continue

            # Exponential bucket bounds from the bucket options.
            # Cloud Monitoring Distribution bucket layout:
            #   bucket 0: underflow (< bounds[0])
            #   bucket k (1 <= k < len(bounds)): [bounds[k-1], bounds[k])
            #   last bucket (k == len(bounds)): overflow (>= bounds[-1])
            opts = dist.bucket_options
            if opts.HasField("explicit_buckets"):
                bounds = list(opts.explicit_buckets.bounds)
            elif opts.HasField("exponential_buckets"):
                eb = opts.exponential_buckets
                bounds = [
                    eb.scale * (eb.growth_factor ** i)
                    for i in range(eb.num_finite_buckets + 1)
                ]
            else:
                continue

            counts = list(dist.bucket_counts)
            # Pad merged arrays if this is the first series
            if not merged_counts:
                merged_counts = counts[:]
                merged_bounds = bounds[:]
            else:
                if len(counts) > len(merged_counts):
                    merged_counts.extend([0] * (len(counts) - len(merged_counts)))
                    if len(bounds) > len(merged_bounds):
                        merged_bounds = bounds[:]
                for i, c in enumerate(counts):
                    merged_counts[i] += c
            total_count += dist.count

    if total_count == 0:
        return None

    # Walk buckets to find the percentile rank.
    # Note: run.googleapis.com/request_latencies unit is already milliseconds (ms).
    target = total_count * percentile
    cumulative = 0
    for i, count in enumerate(merged_counts):
        cumulative += count
        if cumulative >= target:
            if i < len(merged_bounds):
                return float(merged_bounds[i])
            if merged_bounds:
                # Overflow bucket: return the highest finite boundary as lower bound
                return float(merged_bounds[-1])
            break

    return None


def fetch_revision_metrics(
    project_id: str,
    service_name: str,
    revision_name: str,
    window_minutes: int,
) -> MetricSnapshot:
    """
    Query Cloud Monitoring for a single revision's traffic metrics.

    Returns a MetricSnapshot with request/error counts and latency
    percentiles. If there's no data in the window the counts are 0 —
    callers should treat that as a WAIT signal, not ROLLBACK.
    """
    client = monitoring_v3.MetricServiceClient()
    project_name = f"projects/{project_id}"
    interval = _make_interval(window_minutes)

    base_filter = (
        f'resource.type="cloud_run_revision" '
        f'AND resource.labels.service_name="{service_name}" '
        f'AND resource.labels.revision_name="{revision_name}"'
    )

    # --- Request count (all responses) ---
    total_filter = f'{base_filter} AND metric.type="run.googleapis.com/request_count"'
    total_series = list(client.list_time_series(
        request={
            "name": project_name,
            "filter": total_filter,
            "interval": interval,
            "view": monitoring_v3.ListTimeSeriesRequest.TimeSeriesView.FULL,
        }
    ))
    request_count = int(_sum_points(total_series))

    # --- Error count (5xx only) ---
    error_filter = (
        f'{base_filter} '
        f'AND metric.type="run.googleapis.com/request_count" '
        f'AND metric.labels.response_code_class="5xx"'
    )
    error_series = list(client.list_time_series(
        request={
            "name": project_name,
            "filter": error_filter,
            "interval": interval,
            "view": monitoring_v3.ListTimeSeriesRequest.TimeSeriesView.FULL,
        }
    ))
    error_count = int(_sum_points(error_series))

    error_rate = error_count / request_count if request_count > 0 else 0.0

    # --- Latency distribution ---
    latency_filter = (
        f'{base_filter} '
        f'AND metric.type="run.googleapis.com/request_latencies"'
    )
    latency_series = list(client.list_time_series(
        request={
            "name": project_name,
            "filter": latency_filter,
            "interval": interval,
            "view": monitoring_v3.ListTimeSeriesRequest.TimeSeriesView.FULL,
        }
    ))

    p50 = _extract_distribution_percentile(latency_series, 0.50)
    p95 = _extract_distribution_percentile(latency_series, 0.95)
    p99 = _extract_distribution_percentile(latency_series, 0.99)

    logger.info(
        "Fetched metrics",
        extra={
            "revision": revision_name,
            "request_count": request_count,
            "error_count": error_count,
            "error_rate": error_rate,
            "p99_ms": p99,
        },
    )

    return MetricSnapshot(
        revision=revision_name,
        request_count=request_count,
        error_count=error_count,
        error_rate=error_rate,
        p50_latency_ms=p50,
        p95_latency_ms=p95,
        p99_latency_ms=p99,
        window_minutes=window_minutes,
    )
