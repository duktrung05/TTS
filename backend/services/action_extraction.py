import re

ACTION = re.compile(r"\b(cần|phải|sẽ|phụ trách|chịu trách nhiệm|giao cho|hoàn thành|chuẩn bị|gửi lại|hạn chót)\b", re.I)


def extract(segments):
    return [s for s in segments if ACTION.search(s["text"])]
