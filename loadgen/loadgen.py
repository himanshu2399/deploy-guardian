#!/usr/bin/env python3
"""
Load Generator for Deploy Guardian

Sends continuous traffic to the demo service to generate metrics
for testing progressive delivery.

Usage:
    python loadgen.py --url https://demo-svc-xxx.a.run.app --duration 300
"""

import argparse
import asyncio
import sys
import time
from datetime import datetime
from typing import Optional

import httpx


async def send_request(
    client: httpx.AsyncClient,
    url: str,
    request_id: str,
    verbose: bool = False
) -> dict:
    """Send a single request and record the result."""
    start_time = time.time()
    try:
        response = await client.get(url, timeout=30.0)
        elapsed_ms = (time.time() - start_time) * 1000

        result = {
            "request_id": request_id,
            "status_code": response.status_code,
            "latency_ms": round(elapsed_ms, 2),
            "success": response.status_code < 500,
            "timestamp": datetime.utcnow().isoformat(),
        }

        if verbose and not result["success"]:
            print(f"  [{request_id}] {response.status_code} in {result['latency_ms']:.0f}ms")

        return result

    except httpx.TimeoutException:
        return {
            "request_id": request_id,
            "status_code": None,
            "latency_ms": None,
            "success": False,
            "timestamp": datetime.utcnow().isoformat(),
            "error": "timeout",
        }
    except Exception as e:
        return {
            "request_id": request_id,
            "status_code": None,
            "latency_ms": None,
            "success": False,
            "timestamp": datetime.utcnow().isoformat(),
            "error": str(e),
        }


async def run_load_test(
    url: str,
    concurrency: int,
    requests_per_second: int,
    duration_seconds: int,
    verbose: bool
) -> dict:
    """Run the load test."""
    start_time = time.time()
    request_count = 0
    success_count = 0
    error_count = 0
    latency_sum = 0.0
    latencies = []
    errors_by_code = {}

    # Create client with connection pooling
    async with httpx.AsyncClient(
        timeout=30.0,
        limits=httpx.Limits(max_keepalive_connections=concurrency, max_connections=concurrency * 2)
    ) as client:

        while time.time() - start_time < duration_seconds:
            batch_start = time.time()

            # Create concurrent requests
            tasks = [
                send_request(client, url, f"{request_count + i}", verbose)
                for i in range(concurrency)
            ]

            # Wait for all requests in this batch
            results = await asyncio.gather(*tasks)

            # Aggregate results
            for result in results:
                request_count += 1
                if result["success"]:
                    success_count += 1
                    if result["latency_ms"]:
                        latency_sum += result["latency_ms"]
                        latencies.append(result["latency_ms"])
                else:
                    error_count += 1
                    code = result.get("status_code") or result.get("error", "unknown")
                    errors_by_code[code] = errors_by_code.get(code, 0) + 1

            # Rate limiting: maintain requests per second
            elapsed = time.time() - batch_start
            wait_time = (len(results) / requests_per_second) - elapsed
            if wait_time > 0:
                await asyncio.sleep(wait_time)

    # Calculate statistics
    total_time = time.time() - start_time
    actual_rps = request_count / total_time if total_time > 0 else 0

    latencies.sort()
    p50 = latencies[len(latencies) // 2] if latencies else 0
    p95 = latencies[int(len(latencies) * 0.95)] if latencies else 0
    p99 = latencies[int(len(latencies) * 0.99)] if latencies else 0

    return {
        "duration_seconds": round(total_time, 2),
        "total_requests": request_count,
        "successful_requests": success_count,
        "failed_requests": error_count,
        "success_rate": round(success_count / request_count * 100, 2) if request_count > 0 else 0,
        "actual_rps": round(actual_rps, 2),
        "latency_stats": {
            "p50_ms": round(p50, 2),
            "p95_ms": round(p95, 2),
            "p99_ms": round(p99, 2),
            "avg_ms": round(latency_sum / success_count, 2) if success_count > 0 else 0,
        },
        "errors_by_code": errors_by_code,
    }


def print_summary(result: dict):
    """Print a formatted summary of the load test results."""
    print("\n" + "=" * 60)
    print("LOAD GENERATOR SUMMARY")
    print("=" * 60)
    print(f"Duration:          {result['duration_seconds']}s")
    print(f"Total Requests:    {result['total_requests']}")
    print(f"Successful:        {result['successful_requests']}")
    print(f"Failed:            {result['failed_requests']}")
    print(f"Success Rate:      {result['success_rate']}%")
    print(f"Actual RPS:        {result['actual_rps']}")
    print()
    print("LATENCY STATISTICS:")
    print(f"  Average:  {result['latency_stats']['avg_ms']}ms")
    print(f"  P50:      {result['latency_stats']['p50_ms']}ms")
    print(f"  P95:      {result['latency_stats']['p95_ms']}ms")
    print(f"  P99:      {result['latency_stats']['p99_ms']}ms")

    if result["errors_by_code"]:
        print()
        print("ERRORS BY CODE:")
        for code, count in result["errors_by_code"].items():
            print(f"  {code}: {count}")

    print("=" * 60)


def main():
    parser = argparse.ArgumentParser(
        description="Load generator for Deploy Guardian testing"
    )
    parser.add_argument(
        "--url",
        required=True,
        help="URL of the demo service"
    )
    parser.add_argument(
        "--concurrency",
        type=int,
        default=5,
        help="Number of concurrent requests per batch (default: 5)"
    )
    parser.add_argument(
        "--rps",
        type=int,
        default=10,
        help="Target requests per second (default: 10)"
    )
    parser.add_argument(
        "--duration",
        type=int,
        default=60,
        help="Duration of the load test in seconds (default: 60)"
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Show verbose output for failed requests"
    )

    args = parser.parse_args()

    print(f"Starting load test...")
    print(f"  URL:         {args.url}")
    print(f"  Concurrency: {args.concurrency}")
    print(f"  Target RPS:  {args.rps}")
    print(f"  Duration:    {args.duration}s")
    print()

    result = asyncio.run(run_load_test(
        url=args.url,
        concurrency=args.concurrency,
        requests_per_second=args.rps,
        duration_seconds=args.duration,
        verbose=args.verbose,
    ))

    print_summary(result)

    # Exit with error if success rate is below 95%
    if result["success_rate"] < 95:
        print("\n⚠️  Success rate below 95%!")
        sys.exit(1)

    print("\n✅ Load test completed successfully!")
    sys.exit(0)


if __name__ == "__main__":
    main()