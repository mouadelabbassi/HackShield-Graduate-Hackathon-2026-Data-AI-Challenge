# VehiDE training source and release record

The final Kaggle run is `20261210-230255-03c269`. The verified export identifies YOLO11m-seg, random initialization, Ultralytics 8.4.231, seed 42, 60 epochs at 768 px, and two training devices. The epoch log contains all 60 rows. The recorded training duration was 22,137.399 seconds, or 6.149 hours. The final epoch log reports 22,061.2 seconds, or 6.128 hours. Keep those timing scopes distinct.

The split digest is `0f8492d4135acec9160fe005d7f6c8d6dbc5e6ae3ed6f612c7062154f5e70607` from sorted, compact JSON of `splits.json`, with 10,422 fit and 1,158 development source images. The scored holdout contains 2,322 images with 2 excluded and 86 residual near-duplicate flags. The development precision/recall gate failed. The frozen release uses the plain 768 px FP32 profile, NMS IoU 0.70, a 0.01 candidate floor and a 0.20 operating threshold for all seven classes. See the [holdout metrics and CPU verification](../results/README.md#real-vehicle-image-model).

The saved notebook output associates the checkpoint with [Kaggle script version 381009255](https://www.kaggle.com/code/mouadelabbassi/vericlaim-vehide-yolo-fine-tuning/output?scriptVersionId=381009255). The export manifest SHA-256 is `20b3085f5fc61d744379e95538c1bafba94b6baf07420e8b01d8147881ac2b1e`, the checkpoint SHA-256 is `7727756f1a6df803e366a94d59ef74e1a1b4a1d7b91a2d4c956f7c05f7aa9541`, and the ONNX SHA-256 is `7ffd291a532ba6dbb955b4d342a16b437ddd279cea0de2e3718d5809d9a7f770`. The converted manifest SHA-256 is `f6fb8de8c61b16e6ed3f49919e22fae611e6cf90e30aa641969a793273152c4a`. Keep the dataset, notebooks and trained artifacts outside Git. Confirm jury access and redistribution rights before delivery.

| Local source copy | Code cells | SHA-256 of ordered code cell sources |
| --- | ---: | --- |
| `VeriClaim_VehiDE_Scratch_Training.ipynb` and `vericlaim-vehide-yolo-fine-tuning (1).ipynb` | 16 | `a9bdc155796cd4c2935fae1cdea42229c03ffae57003cee9ae0fb38a092c2dd1` |
| `vericlaim-vehide-yolo-fine-tuning.ipynb` | 20 | `a940de54e00f6d1778a247e54be497afeb6d6e4cd65cd3492690760bb35c22da` |

Calculate the same fingerprint from the confirmed source. This reads code cells in notebook order, preserves their exact text with LF line endings, and hashes compact UTF-8 JSON. Notebook runtime metadata and cell outputs are outside this digest.

```python
import hashlib
import json
from pathlib import Path

notebook = json.loads(Path("confirmed-notebook.ipynb").read_text(encoding="utf-8"))
sources = []
for cell in notebook["cells"]:
    if cell["cell_type"] == "code":
        source = cell["source"]
        if isinstance(source, list):
            source = "".join(source)
        sources.append(source.replace("\r\n", "\n"))
payload = json.dumps(sources, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
print(hashlib.sha256(payload).hexdigest())
```

For a reproducible release, record these items from the same training revision.

1. Notebook version and code fingerprint, dependency versions, architecture YAML, initialization mode, seed, hyperparameters, GPU configuration, and precision mode.
2. Dataset source and revision, verified terms, image counts and hashes of the split manifests and annotation files. Freeze the fit, development and holdout assignments before reporting final metrics.
3. Selected checkpoint hash, seven-class order, evaluated preprocessing, inference profile, and measured holdout counts and metrics. Keep measured inference and training costs separate from claim-pipeline figures.
4. If publication is approved, review a source-only export as text first. Clear outputs and runtime metadata and remove credentials, personal paths, private dataset references and unauthorized images. Keep the notebook, checkpoints, datasets and model exports outside this repository until any permitted source publication is agreed.

Pin the exported manifest digest from a trusted release channel. The converter binds the original checkpoint to the selected profile and copies only the checked ONNX graph in ONNX mode. The Kaggle parity report records 22 matched detections across 16 images and zero failures. Local verification used this ONNX graph through VeriClaim on CPU. It did not run the PyTorch checkpoint or any downloaded Python helper. The [final verification guide](../FINAL_VERIFICATION.md#vehide-handoff) gives the conversion and smoke-test commands.
