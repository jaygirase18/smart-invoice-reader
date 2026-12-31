import json
from datasets import load_dataset

print("Downloading CORD sample...")
ds = load_dataset("naver-clova-ix/cord-v2", split="test")

sample = ds[0]
image = sample["image"]
image.save("sample_receipt.png")

ground_truth = json.loads(sample["ground_truth"])
print("Saved image as: sample_receipt.png")
print("Image size:", image.size)
print("Ground truth preview:")
print(json.dumps(ground_truth.get("valid_line", [])[:3], indent=2))