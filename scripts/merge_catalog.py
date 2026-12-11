"""Deterministically merge split zh_CN translation catalog parts into data/zh_CN.json."""

import argparse
import json
from pathlib import Path


def merge_parts(part_paths, output_path):
    merged = {}
    for path in part_paths:
        part = json.loads(path.read_text(encoding="utf-8"))
        overlap = merged.keys() & part.keys()
        if overlap:
            raise ValueError(f"Duplicate keys across catalog parts ({path.name}): {sorted(overlap)[:5]}")
        merged.update(part)
    ordered = {key: merged[key] for key in sorted(merged)}
    output_path.write_text(json.dumps(ordered, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return len(ordered)


def main():
    root = Path(__file__).parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--parts",
        type=Path,
        nargs="+",
        default=sorted((root / "data/catalog").glob("zh_CN.part-*.json")),
    )
    parser.add_argument("--output", type=Path, default=root / "data/zh_CN.json")
    args = parser.parse_args()
    if not args.parts:
        raise SystemExit("No catalog part files found")
    count = merge_parts(args.parts, args.output)
    print(json.dumps({"merged_keys": count, "output": str(args.output)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
