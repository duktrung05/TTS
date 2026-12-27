import json

import numpy as np
import pytest
from scipy.io import wavfile

from asr_engine.app.audio import SAMPLE_RATE
from asr_engine.app.errors import ASRError
from asr_engine.app.pipeline import transcribe_file
from asr_engine.app.zipformer import audio_windows, decode_window, missed_speech_split


def test_long_upload_preserves_samples_and_prefers_a_quiet_cut():
    samples = np.ones(65 * SAMPLE_RATE + 1, dtype=np.float32)
    samples[17 * SAMPLE_RATE:18 * SAMPLE_RATE] = 0
    windows = list(audio_windows(samples))
    assert windows[0][0] == 0
    assert 17 * SAMPLE_RATE <= windows[0][1] < 18 * SAMPLE_RATE
    assert windows[-1][1] == len(samples)
    assert all(first[1] == second[0] for first, second in zip(windows, windows[1:]))
    assert all(0 < end - start <= 21 * SAMPLE_RATE for start, end in windows)


def test_retry_split_requires_sustained_audio_between_recognized_tokens():
    samples = np.zeros(10 * SAMPLE_RATE, dtype=np.float32)
    timestamps = [0.4, 0.7, 8.0, 8.2]
    samples[:SAMPLE_RATE] = 0.05
    samples[8 * SAMPLE_RATE:] = 0.05
    assert missed_speech_split(samples, timestamps) is None

    samples[SAMPLE_RATE:8 * SAMPLE_RATE] = 0.02
    samples[int(7.6 * SAMPLE_RATE):int(7.8 * SAMPLE_RATE)] = 0
    split = missed_speech_split(samples, timestamps)
    assert split is not None
    assert 7.6 <= split / SAMPLE_RATE <= 7.8


def test_demo_with_missing_checkpoint_records_failure(tmp_path):
    source = tmp_path / "input.wav"
    wavfile.write(source, SAMPLE_RATE, np.ones(SAMPLE_RATE, dtype=np.int16))
    output = tmp_path / "outputs"
    with pytest.raises(ASRError):
        transcribe_file(source, output, engine="zipformer", model_id=str(tmp_path / "missing"))
    run = next(output.glob("*/run.json"))
    assert json.loads(run.read_text())["status"] == "failed"
    assert not (run.parent / "transcript.txt").exists()


def test_windows_without_speech_never_reach_the_recognizer():
    class Vad:
        def __init__(self, speech):
            self.speech = speech

        def reset(self):
            pass

        def accept_waveform(self, block):
            assert np.max(np.abs(block)) == pytest.approx(0.5)
            assert len(block) == 512

        def is_speech_detected(self):
            return self.speech

    class Recognizer:
        def create_stream(self, _hotwords):
            raise RuntimeError("decoded")

    samples = np.full(1000, 0.001, dtype=np.float32)
    assert decode_window(Recognizer(), Vad(False), samples).text == ""
    with pytest.raises(RuntimeError, match="decoded"):
        decode_window(Recognizer(), Vad(True), samples)
