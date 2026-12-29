from .embedding import rank


def summarize(segments):
    lines = [s["text"] for s in segments]
    order = rank(" ".join(lines), lines)
    return [lines[i] for i in sorted((order or list(range(len(lines))))[:3])]
