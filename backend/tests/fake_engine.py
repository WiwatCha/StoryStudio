"""Stand-in for an MLX CLI in queue tests: prints tqdm-like progress, writes the output file."""
import argparse
import sys
import time

ap = argparse.ArgumentParser()
ap.add_argument("--out")
ap.add_argument("--steps", type=int, default=3)
ap.add_argument("--sleep", type=float, default=0.05)
ap.add_argument("--fail", action="store_true")
a = ap.parse_args()
start = time.time()
for i in range(a.steps + 1):
    sys.stderr.write(f"\r{int(100 * i / a.steps)}%|###| {i}/{a.steps} [00:01<00:01, 1.00s/it]")
    sys.stderr.flush()
    if i < a.steps:
        time.sleep(a.sleep)
print("\nPeak MLX memory: 1.25 GB", flush=True)
if a.fail:
    print("boom: something broke", file=sys.stderr)
    sys.exit(1)
with open(a.out, "w") as f:
    f.write(f"{start} {time.time()}")
