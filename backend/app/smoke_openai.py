"""Exercise Structured Outputs with synthetic evidence and the configured project."""

from openai import OpenAIError

from . import config  # Loads server-only configuration from the workspace.
from .investigations import generate


def main():
    context = {"period": "202604", "name": "Example Customer", "plan": "60000", "actual": "40000",
               "variance": "-20000", "coverage": "complete", "products": {}, "currency": "USD"}
    packet = [{"id": "synthetic-1", "kind": "email", "date": "2026-04-22",
               "text": "Example Customer asked us to defer several April campaigns to May."}]
    try:
        result = generate(packet, context, "2026-04-30", "as_of")
    except OpenAIError as exc:
        print("OpenAI smoke test failed", type(exc).__name__, getattr(exc, "status_code", None))
        raise SystemExit(1) from None
    except RuntimeError as exc:
        print("OpenAI smoke test failed", str(exc))
        raise SystemExit(1) from None
    print("Model", result["model"], "outcome", result["outcome"], "usage recorded", bool(result.get("usage")))


if __name__ == "__main__":
    main()
