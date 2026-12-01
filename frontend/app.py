from html import escape
from pathlib import Path
from tempfile import TemporaryDirectory

import streamlit as st

from asr_engine.app.errors import ASRError
from asr_engine.app.pipeline import transcribe_file


ROOT = Path(__file__).resolve().parents[1]
MIME = {".mp3": "audio/mpeg", ".mp4": "video/mp4", ".wav": "audio/wav"}
CHECKPOINT = ROOT / "models/ZipFormer-150M-CR-CTC-RNNT-6000h"


def render_source():
    st.subheader("Tệp nguồn")
    uploaded = st.file_uploader("Chọn tệp trên máy", type=["wav", "mp3", "mp4"])
    st.caption("WAV, MP3 hoặc MP4 có âm thanh · Tối đa 5 phút và 100 MiB")
    if uploaded is None:
        st.session_state.pop("result", None)
        return
    if uploaded.size > 100 * 1024**2:
        st.error("Tệp vượt giới hạn 100 MiB. Hãy chọn tệp nhỏ hơn.")
        return
    suffix = Path(uploaded.name).suffix.lower()
    if suffix not in MIME:
        st.error("Hãy chọn tệp WAV, MP3 hoặc MP4.")
        return
    media = uploaded.getvalue()

    is_video = suffix == ".mp4"
    if is_video:
        st.video(media, format=MIME[suffix])
        video_audio = st.empty()
    else:
        st.audio(media, format=MIME[suffix])

    with st.expander("Gợi ý tên riêng, thuật ngữ"):
        vocabulary = st.text_input("Cụm từ gợi ý (tùy chọn)", max_chars=200,
                                   help="Ngăn cách các cụm từ bằng dấu phẩy.")
    identity = (("upload", uploaded.file_id), CHECKPOINT.name, vocabulary.strip())
    if st.button("Nhận dạng", type="primary", key="recognize"):
        st.session_state.pop("result", None)
        try:
            with st.spinner("Đang chép lời…"), TemporaryDirectory() as temporary:
                source = Path(temporary) / ("upload" + suffix)
                source.write_bytes(media)
                result, folder = transcribe_file(
                    source, ROOT / "outputs/demo",
                    model_id=str(CHECKPOINT), engine="zipformer", threads=2,
                    max_duration=300, vocabulary=vocabulary,
                )
                st.session_state.result = identity, result, folder
        except (ASRError, OSError) as exc:
            st.error(str(exc))

    saved = st.session_state.get("result")
    if saved and saved[0] == identity:
        _, result, folder = saved
        if is_video:
            with video_audio.container():
                st.caption("Nghe riêng âm thanh từ video")
                st.audio(str(folder / "normalized.wav"), format="audio/wav")
        return result, folder, is_video


def format_time(seconds):
    minutes, seconds = divmod(int(seconds), 60)
    return f"{minutes:02}:{seconds:02}"


def render_segments(result):
    if not result["text"]:
        st.info("Không nhận được lời nói.")
        return

    segments = result["segments"]
    if not segments:
        st.html(f'<p class="transcript-text">{escape(result["text"])}</p>')
        return

    rows = []
    for segment in segments:
        start = format_time(segment["start"])
        end = format_time(segment["end"])
        rows.append(
            f'<li><span class="transcript-time">{start}–{end}</span>'
            f'<p class="transcript-text">{escape(segment["text"])}</p></li>'
        )
    st.html('<ol class="transcript-segments" role="list">' + "".join(rows) + "</ol>")


def render_transcript(result, folder, is_video):
    text_key = f"transcript-{folder.name}"
    text = st.session_state.get(text_key, result["text"])
    st.caption(
        f'{format_time(result["duration_seconds"])} âm thanh · '
        f'{result["timings"]["total_seconds"]:.1f} giây xử lý'
    )
    st.download_button(
        "Tải bản TXT", (text + "\n").encode("utf-8"),
        file_name="ban-chep-loi.txt", mime="text/plain",
    )

    reading, editing = st.tabs(["Đọc theo đoạn", "Chỉnh sửa"])
    with reading:
        render_segments(result)
    with editing:
        st.text_area("Nội dung bản chép", value=result["text"], key=text_key, height=420)

    with st.expander("Kiểm tra âm thanh model đã nghe"):
        if not is_video:
            st.audio(str(folder / "normalized.wav"), format="audio/wav")
        meta = result["audio"]
        if meta.get("rms_dbfs") is not None:
            st.caption(f'Mức trung bình (RMS) {meta["rms_dbfs"]:.1f} dBFS · '
                       f'Đỉnh {meta["peak_dbfs"]:.1f} dBFS · '
                       f'{meta["near_rail_percent"]:.3f}% mẫu sát toàn thang')
        if meta["digital_silence"]:
            st.caption("Toàn bộ mẫu âm thanh bằng 0.")


def main():
    st.set_page_config(page_title="Chép lời tiếng Việt", page_icon="🎙️", layout="wide")
    st.html(Path(__file__).with_name("styles.css"))
    st.title("Chép lời tiếng Việt")

    with st.container(key="workspace"):
        source, transcript = st.columns([1, 1.7], gap="medium")
        with source, st.container(key="source-panel", border=True):
            selected = render_source()
        with transcript, st.container(key="transcript-panel", border=True):
            st.subheader("Bản chép lời")
            if selected is None:
                st.info("Tải tệp lên, rồi bấm Nhận dạng.")
            else:
                render_transcript(*selected)


if __name__ == "__main__":
    main()
