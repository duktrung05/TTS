"""Recreate local demo assets from verified FLEURS and an existing checkpoint.

This script does not scrape unrelated websites or invent human recordings.
MP3/MP4 are derived demo formats of the first validation WAV, not new samples.
"""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[2]


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def copy_verified(source: Path, target: Path) -> None:
    expected = digest(source)
    if target.exists():
        if digest(target) != expected:
            raise ValueError(f"Existing file differs; preserved without overwrite: {target}")
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_suffix(target.suffix + ".part")
    shutil.copy2(source, partial)
    if digest(partial) != expected:
        raise ValueError(f"Copy checksum mismatch: {partial}")
    partial.replace(target)


def main() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    import imageio_ffmpeg

    ffmpeg = Path(sys.executable).parent / "ffmpeg.exe"
    copy_verified(Path(imageio_ffmpeg.get_ffmpeg_exe()), ffmpeg)
    subprocess.run([str(ffmpeg), "-version"], check=True, stdout=subprocess.DEVNULL)

    source_model = ROOT / "models/PhoWhisper-small"
    target_model = ROOT / "models/PhoWhisper-small-clean"
    required = ["config.json", "generation_config.json", "model.safetensors",
                "processor_config.json", "tokenizer.json", "tokenizer_config.json", "source.json"]
    for filename in required:
        copy_verified(source_model / filename, target_model / filename)
    for filename in ("preprocessor_config.json", "special_tokens_map.json", "vocab.json", "merges.txt", "normalizer.json"):
        if (source_model / filename).is_file():
            copy_verified(source_model / filename, target_model / filename)
    # Loading the actual local processor detects missing feature/tokenizer metadata.
    from transformers import AutoProcessor
    AutoProcessor.from_pretrained(target_model, local_files_only=True, trust_remote_code=False)

    data_root = ROOT / "data/fleurs_vi_clean"
    first = json.loads((data_root / "validation.jsonl").open(encoding="utf-8").readline())
    wav = data_root / first["audio_path"]
    expected = data_root / "audio/validation/000000_1594.wav"
    if wav.resolve() != expected.resolve():
        raise ValueError("Pinned snapshot does not match the sample path used by frontend/app.py")
    media = ROOT / "data/media_smoke"
    media.mkdir(parents=True, exist_ok=True)
    copy_verified(wav.with_suffix(".txt"), media / "sample.txt")
    source_hash = digest(wav)
    provenance = media / "source.json"
    saved = json.loads(provenance.read_text(encoding="utf-8-sig")) if provenance.exists() else {}
    prepared = dict(saved.get("derived_media", {}))
    for suffix in ("mp3", "mp4"):
        target = media / f"sample.{suffix}"
        if target.exists():
            known = prepared.get(target.name, {})
            if saved.get("source_wav_sha256") != source_hash or known.get("sha256") != digest(target):
                raise FileExistsError(f"Existing media differs or has no provenance; preserved: {target}")
            continue
        temporary = media / f"sample.part.{suffix}"
        if temporary.exists():
            raise FileExistsError(f"Incomplete media preserved for inspection: {temporary}")
        if suffix == "mp3":
            args = ["-i", str(wav), "-c:a", "libmp3lame", "-b:a", "128k", str(temporary)]
        else:
            args = ["-f", "lavfi", "-i", "color=c=0x172b3a:s=640x360:r=25",
                    "-i", str(wav), "-map", "0:v:0", "-map", "1:a:0",
                    "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-b:a", "128k", "-shortest", "-movflags", "+faststart", str(temporary)]
        subprocess.run([str(ffmpeg), "-nostdin", "-v", "error", "-n", *args], check=True)
        temporary.replace(target)
        prepared[target.name] = {"sha256": digest(target), "bytes": target.stat().st_size}
        saved.update(status="preparing", source_wav_sha256=source_hash, derived_media=prepared)
        provenance.write_text(json.dumps(saved, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    status = {
        "status": "ready", "updated_at": datetime.now(timezone.utc).isoformat(),
        "source_wav": str(wav.relative_to(ROOT)), "source_wav_sha256": source_hash,
        "reference": first["raw_transcription"], "dataset": first["dataset"],
        "dataset_revision": first["revision"],
        "derived_media": {p.name: {"sha256": digest(p), "bytes": p.stat().st_size}
                          for p in (media / "sample.mp3", media / "sample.mp4")},
        "note": "MP3 and MP4 are encoded from the same validation recording; not independent evaluation samples.",
        "local_model": str(target_model.relative_to(ROOT)),
        "model_source": json.loads((source_model / "source.json").read_text(encoding="utf-8-sig")),
        "model_files": {name: digest(target_model / name) for name in required},
        "ffmpeg": str(ffmpeg), "speech_accuracy_verified": False,
    }
    provenance.write_text(json.dumps(status, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(status, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
