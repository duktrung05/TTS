"""Cluster segment-level spectral profiles for a user-specified speaker count."""
import numpy as np
from scipy.cluster.hierarchy import linkage, cut_tree
from scipy.fft import dct
from scipy.io import wavfile


def estimate(wav, segments, count):
    labels = [None] * len(segments)
    if not count or not segments:
        return labels
    rate, audio = wavfile.read(wav, mmap=True)
    features, indices = [], []
    for i, seg in enumerate(segments):
        clip = audio[int(seg["start"] * rate):int(seg["end"] * rate)]
        if len(clip) < 400:
            continue
        frames = np.lib.stride_tricks.sliding_window_view(clip, 400)[::160].astype(float)
        energy = np.mean(frames ** 2, axis=1)
        frames = frames[energy > max(1, energy.max() * 0.01)]
        if not len(frames):
            continue
        spectrum = np.abs(np.fft.rfft(frames * np.hanning(400), n=512)) ** 2
        edges = np.unique(np.geomspace(1, 257, 34).astype(int))
        bands = np.stack([spectrum[:, l:r].mean(axis=1) for l, r in zip(edges, edges[1:])], axis=1)
        coefficients = dct(np.log(bands + 1), norm="ortho", axis=1)[:, 1:14]
        features.append(np.median(coefficients, axis=0))
        indices.append(i)
    groups = np.zeros(len(indices), dtype=int)
    if count > 1 and len(indices) > 1:
        groups = cut_tree(linkage(features, method="ward"), n_clusters=min(count, len(indices))).ravel()
    names = {}
    for i, group in zip(indices, groups):
        labels[i] = names.setdefault(int(group), f"Người {len(names) + 1}")
    return labels
