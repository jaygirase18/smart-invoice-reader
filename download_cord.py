import json
import os
from datasets import load_dataset

ds = load_dataset("naver-clova-ix/cord-v2", split="test")  # 100 receipts
os.makedirs("cord_100", exist_ok=True)

for i, item in enumerate(ds):
    item["image"].save(f"cord_100/receipt_{i:03d}.jpg")
    with open(f"cord_100/receipt_{i:03d}.json", "w", encoding="utf-8") as f:
        json.dump(json.loads(item["ground_truth"]), f, indent=2)

print(f"Done! Saved {len(ds)} receipts to ./cord_100/")