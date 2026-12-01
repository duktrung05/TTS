"""Verify every exported FLEURS record against its pinned Parquet source."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path

import pyarrow.parquet as pq
from scipy.io import wavfile

from download_fleurs_vi import FILES, REVISION, sha256


def audit(root: Path) -> dict:
    root = root.resolve()
    status = json.loads((root / "download_status.json").read_text(encoding="utf-8"))
    if status["status"] != "ready" or status["revision"] != REVISION:
        raise ValueError("Dataset download/export is not ready at the pinned revision")
    result = {"status": "checking", "revision": REVISION, "root": str(root),
              "checked_at": datetime.now(timezone.utc).isoformat(), "splits": {}}
    for split in FILES:
        parquet = root / "parquet" / f"{split}-00000-of-00001.parquet"
        expected_size, expected_digest = FILES[split]
        actual_digest = sha256(parquet)
        if parquet.stat().st_size != expected_size or actual_digest != expected_digest:
            raise ValueError(f"Parquet integrity mismatch: {split}")
        count = frames = 0
        ids = set()
        with (root / f"{split}.jsonl").open(encoding="utf-8") as manifest:
            for batch in pq.ParquetFile(parquet).iter_batches(
                    batch_size=16, columns=["id", "audio", "num_samples", "transcription", "raw_transcription"]):
                for original in batch.to_pylist():
                    line = manifest.readline()
                    if not line:
                        raise ValueError(f"Manifest has fewer rows than Parquet: {split}")
                    record = json.loads(line)
                    path = (root / record["audio_path"]).resolve()
                    if not path.is_relative_to(root):
                        raise ValueError(f"Audio path escapes dataset: {path}")
                    if record["id"] in ids or record["split"] != split or record["revision"] != REVISION:
                        raise ValueError(f"Duplicate or inconsistent record: {record['id']}")
                    ids.add(record["id"])
                    if (record["source_id"] != original["id"]
                            or record["text"] != original["transcription"]
                            or record["raw_transcription"] != original["raw_transcription"]
                            or record["num_samples"] != original["num_samples"]):
                        raise ValueError(f"Manifest differs from source: {path}")
                    if path.read_bytes() != original["audio"]["bytes"]:
                        raise ValueError(f"WAV bytes differ from source: {path}")
                    if path.with_suffix(".txt").read_text(encoding="utf-8") != record["raw_transcription"] + "\n":
                        raise ValueError(f"Reference text differs from source: {path}")
                    # FLEURS embeds IEEE-float WAV (format tag 3), which Python
                    # 3.11's wave module cannot read. Use the application's decoder.
                    rate, samples = wavfile.read(path, mmap=True)
                    if rate != 16000 or samples.ndim != 1 or len(samples) != record["num_samples"]:
                        raise ValueError(f"Unexpected WAV metadata: {path}")
                    frames += len(samples)
                    del samples
                    count += 1
            if manifest.readline():
                raise ValueError(f"Manifest has extra records: {split}")
        if count != pq.ParquetFile(parquet).metadata.num_rows or count != status["exported_samples"][split]:
            raise ValueError(f"Split count mismatch: {split}")
        result["splits"][split] = {"records": count, "hours": frames / 16000 / 3600,
                                   "parquet_bytes": expected_size, "sha256": actual_digest,
                                   "all_wav_bytes_and_references_match_source": True}
        print(f"Verified {split}: {count} WAV/reference pairs", flush=True)
    result["status"] = "verified"
    result["total_records"] = sum(s["records"] for s in result["splits"].values())
    result["total_hours"] = sum(s["hours"] for s in result["splits"].values())
    result["verification_scope"] = "File integrity, manifest, WAV headers and source references; no ASR accuracy or human review."
    (root / "audit.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("data/fleurs_vi_clean"))
    args = parser.parse_args()
    print(json.dumps(audit(args.root), ensure_ascii=False, indent=2))
