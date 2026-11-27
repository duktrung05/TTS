import json

import numpy as np
import pytest
from scipy.io import wavfile

from asr_engine.app.audio import SAMPLE_RATE
from asr_engine.app.errors import ASRError
from asr_engine.app.pipeline import transcribe_file
from asr_engine.app.zipformer import audio_windows


def test_long_upload_preserves_samples_and_prefers_a_quiet_cut():
    samples = np.ones(65 * SAMPLE_RATE + 1, dtype=np.float32)
    samples[27 * SAMPLE_RATE:28 * SAMPLE_RATE] = 0
    windows = list(audio_windows(samples))
    assert windows[0][0] == 0
    assert 27 * SAMPLE_RATE <= windows[0][1] < 28 * SAMPLE_RATE
    assert windows[-1][1] == len(samples)
    assert all(first[1] == second[0] for first, second in zip(windows, windows[1:]))
    assert all(0 < end - start <= 31 * SAMPLE_RATE for start, end in windows)


def test_demo_with_missing_checkpoint_records_failure(tmp_path):
    source = tmp_path / "input.wav"
    wavfile.write(source, SAMPLE_RATE, np.ones(SAMPLE_RATE, dtype=np.int16))
    output = tmp_path / "outputs"
    with pytest.raises(ASRError):
        transcribe_file(source, output, engine="zipformer", model_id=str(tmp_path / "missing"))
    run = next(output.glob("*/run.json"))
    assert json.loads(run.read_text())["status"] == "failed"
    assert not (run.parent / "transcript.txt").exists()
