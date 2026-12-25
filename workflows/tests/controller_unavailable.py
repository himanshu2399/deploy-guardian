"""Print a test-only workflow that simulates one failed controller evaluation.

Use a separate workflow name and a healthy, zero-traffic test candidate.
This changes live demo traffic. The real controller still opens and finalizes
the record. Only the evaluation step is replaced.
"""
from pathlib import Path


def fixture(source: str) -> str:
    start = source.index("            - evaluate:")
    end = source.index("            - decide:", start)
    if 'url: ${deployment + "/evaluate"}' not in source[start:end]:
        raise ValueError("Unexpected controller call. Review the fixture.")
    return (
        source[:start].replace("args: {seconds: 185}", "args: {seconds: 10}")
        + """            - evaluate:
                raise:
                  tags: ["HttpError"]
                  code: 503
                  message: "Injected controller evaluation failure (HTTP 503)"
"""
        + source[end:]
    )


if __name__ == "__main__":
    print(fixture((Path(__file__).resolve().parents[1] / "rollout.yaml").read_text()))
