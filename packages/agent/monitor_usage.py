"""Watch Stella's Gemini usage via Docker Compose logs; standard library only."""
import argparse
import json
from pathlib import Path
import subprocess
import sys

PREFIX = "GEMINI_USAGE "
ROOT = Path(__file__).resolve().parents[2]


def parse_record(line):
    if PREFIX not in line:
        return None
    try:
        record = json.loads(line.split(PREFIX, 1)[1])
        return record if isinstance(record, dict) and record.get("status") in ("ok", "error") else None
    except (ValueError, TypeError):
        return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--since", default="0s", help="Docker log lookback, e.g. 1h (default: new events only)")
    parser.add_argument("--output", type=Path, help="Optionally append metadata records to a JSONL file")
    args = parser.parse_args()
    totals = {"operations": 0, "errors": 0, "input": 0, "output": 0, "total": 0, "unknown": 0}
    process = None
    output = None
    try:
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            output = args.output.open("a", encoding="utf-8")
        process = subprocess.Popen(
            ["docker", "compose", "--profile", "ai", "logs", "--follow", "--no-color",
             "--since", args.since, "agent"], cwd=ROOT,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
        )
        print("Watching Gemini usage. Use the app; each completed operation appears here. Ctrl+C stops monitoring.", flush=True)
        print("Totals cover observed operations only. Unknown tokens are not zero usage. No billing/quota estimate.", flush=True)
        for line in process.stdout:
            record = parse_record(line)
            if record is None:
                # Never echo unrelated logs: they can contain private provider details.
                continue
            totals["operations"] += 1
            totals["errors"] += record["status"] == "error"
            totals["unknown"] += record.get("total_tokens") is None
            for key, field in [("input", "input_tokens"), ("output", "output_tokens"), ("total", "total_tokens")]:
                totals[key] += record.get(field) or 0
            if output:
                output.write(json.dumps(record) + "\n")
                output.flush()
            tokens = record.get("total_tokens")
            print(f"{record['timestamp']}  {record['operation']}  {record['model']}  "
                  f"{record['status'].upper()}  {record['duration_ms']}ms  tokens={tokens if tokens is not None else 'unknown'}"
                  f"  error={record.get('error_type') or '-'}  code={record.get('status_code') or '-'}", flush=True)
            print(f"  TOTAL: {totals['operations']} operations | {totals['errors']} errors | "
                  f"{totals['input']} input / {totals['output']} output / {totals['total']} total reported tokens | "
                  f"{totals['unknown']} operations with unknown tokens", flush=True)
        code = process.wait()
        print(f"Docker log stream ended (exit {code}). Check 'docker compose --profile ai ps'; restart this monitor after recreating the agent.")
        return code
    except KeyboardInterrupt:
        print("\nMonitoring stopped. Your app is still running.")
        return 0
    except OSError as exc:
        print(f"Could not start monitor: {exc}", file=sys.stderr)
        return 1
    finally:
        if process and process.poll() is None:
            process.terminate()
            process.wait()
        if output:
            output.close()


if __name__ == "__main__":
    raise SystemExit(main())
