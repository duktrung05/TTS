"""Evaluate Vietnamese utterance endpoints or manually annotated word spans (seconds).

Each JSONL row has audio_path, start and end; optional words [{text,start,end}].
With --parquet, audio_path matches audio.path in a FLEURS parquet shard.
"""
import argparse
from difflib import SequenceMatcher
import json
from pathlib import Path
import tempfile

import numpy as np
from asr_engine.app.audio import load_audio
from asr_engine.app.zipformer import audio_windows, open_zipformer, recognize_segments


def score(refs, source, decode):
    rows, word_errors = [], []
    ref_words = 0
    for ref in refs:
        samples = load_audio(source(ref["audio_path"])).samples
        segments = [s for a, b in audio_windows(samples) for s in recognize_segments(decode, samples[a:b], a)]
        words = [w for s in segments for w in s["words"]]
        row = {"audio_path": ref["audio_path"], "reference": [ref["start"], ref["end"]],
               "window": [0, len(samples) / 16000], "token": None}
        if segments and segments[0]["timing"] == segments[-1]["timing"] == "token":
            row["token"] = [segments[0]["start"], segments[-1]["end"]]
        rows.append(row)
        truth = ref.get("words", [])
        ref_words += len(truth)
        transcript = ref["transcription"].casefold().split() if "transcription" in ref else [
            w["text"].casefold() for w in truth]
        labels = {}
        for i, label in enumerate(truth):
            index = label.get("index", i)
            if transcript[index] != label["text"].casefold():
                raise ValueError(f"Reference word mismatch in {ref['audio_path']}")
            labels[index % len(transcript)] = label
        matches = SequenceMatcher(None, transcript, [w["text"].casefold() for w in words], autojunk=False)
        for i, j, n in matches.get_matching_blocks():
            for delta in range(n):
                if i + delta in labels:
                    a, b = labels[i + delta], words[j + delta]
                    word_errors.append([abs(a[k] - b[k]) for k in ("start", "end")])
    stats = {}
    for method in ("token", "window"):
        errors = [[abs(x-y) for x,y in zip(r[method], r["reference"])] for r in rows if r[method] is not None]
        stats[method] = {"count": len(errors), "mae_start_end_s": np.mean(errors, axis=0).tolist() if errors else None}
    return {"utterances": rows, "metrics": stats, "reference_words": ref_words,
            "matched_words": len(word_errors), "word_mae_start_end_s":
                np.mean(word_errors, axis=0).tolist() if word_errors else None}


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("references", type=Path)
    p.add_argument("--audio-dir", type=Path, default=Path("."))
    p.add_argument("--parquet", type=Path)
    p.add_argument("--model", type=Path, default=Path("models/ZipFormer-150M-CR-CTC-RNNT-6000h"))
    args = p.parse_args()
    refs = [json.loads(line) for line in args.references.read_text().splitlines() if line.strip()]
    with tempfile.TemporaryDirectory() as tmp, open_zipformer(args.model, threads=2) as decode:
        root = args.audio_dir
        if args.parquet:
            import pyarrow.parquet as pq
            root = Path(tmp)
            wanted = {r["audio_path"] for r in refs}
            for batch in pq.ParquetFile(args.parquet).iter_batches(batch_size=4, columns=["audio"]):
                for row in batch.to_pylist():
                    clip = row["audio"]
                    name = Path(clip["path"]).name
                    if name in wanted:
                        (root / name).write_bytes(clip["bytes"])
                        wanted.remove(name)
                if not wanted:
                    break
            if wanted:
                p.error("Audio absent from parquet: " + ", ".join(sorted(wanted)))
        print(json.dumps(score(refs, lambda name: root / name, decode), indent=2, ensure_ascii=False))
