from .embedding import rank


def answer(question, segments):
    indices = rank(question, [s["text"] for s in segments])[:3]
    sources = [segments[i] for i in indices]
    return {"answer": " ".join(s["text"] for s in sources) or "Không tìm thấy đoạn phù hợp.",
            "sources": sources}
