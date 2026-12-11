"""Run from project root with python -m scripts.ingest."""
import argparse
from rag import build, embedder


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--refresh", action="store_true", help="Re-download source files")
    args = parser.parse_args()
    _, passages, warnings = build(embedder(), refresh=args.refresh)
    print(f"Indexed {len(passages)} passages from {len({row['url'] for row in passages})} sources.")
    for warning in warnings:
        print(warning)

