from .punctuation import punctuate


def structured(segment):
    """Upgrade old rows on read; edits and source text have separate lifetimes."""
    source = segment.get("original_text", segment["text"])
    edited = segment.get("edited_text", segment["text"])
    speaker = segment.get("speaker_name", segment.get("speaker")) or ""
    return dict(segment, id=segment["segment_id"], original_text=source, edited_text=edited,
                speaker_id=segment.get("speaker_id", segment.get("speaker") or ""),
                speaker_name=speaker, is_bookmarked=bool(segment.get("is_bookmarked")),
                speaker=speaker or None, text=edited)


def align(segments, speakers):
    return [structured(dict(s, original_text=s["text"], edited_text=punctuate(s["text"]), speaker=name))
            for s, name in zip(segments, speakers, strict=True)]
