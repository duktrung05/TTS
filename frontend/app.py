from pathlib import Path
from tempfile import TemporaryDirectory

import streamlit as st

from asr_engine.app.errors import ASRError
from asr_engine.app.pipeline import transcribe_file


ROOT = Path(__file__).resolve().parents[1]
REFERENCE = ROOT / "data/fleurs_vi_clean/audio/validation/000000_1594.txt"
SAMPLES = {
    "MP3": ROOT / "data/media_smoke/sample.mp3",
    "MP4": ROOT / "data/media_smoke/sample.mp4",
    "WAV": REFERENCE.with_suffix(".wav"),
}
MIME = {".mp3": "audio/mpeg", ".mp4": "video/mp4", ".wav": "audio/wav"}
CHECKPOINT = ROOT / "models/ZipFormer-150M-CR-CTC-RNNT-6000h"


def main():
    st.set_page_config(page_title="Chép lời tiếng Việt", page_icon="🎙️")
    st.title("Chép lời tiếng Việt")
    st.caption("WAV, MP3 hoặc MP4 có âm thanh · Tối đa 5 phút và 100 MiB mỗi tệp")
    available = [name for name, path in SAMPLES.items() if path.is_file()]
    choices = ["Dùng mẫu", "Tải tệp lên"] if available else ["Tải tệp lên"]
    mode = st.radio("Nguồn âm thanh", choices, horizontal=True)
    sample = None
    uploaded = None
    if mode == "Dùng mẫu":
        sample = SAMPLES[st.selectbox("Bản đọc FLEURS · 15 giây", available)]
        suffix = sample.suffix
        media = sample.read_bytes()
        identity = ("sample", str(sample))
    else:
        uploaded = st.file_uploader("Chọn tệp trên máy", type=["wav", "mp3", "mp4"])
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
        identity = ("upload", uploaded.file_id)

    if suffix == ".mp4":
        st.video(media, format=MIME[suffix])
    else:
        st.audio(media, format=MIME[suffix])

    with st.expander("Gợi ý tên riêng, thuật ngữ"):
        vocabulary = st.text_input("Cụm từ gợi ý (tùy chọn)", max_chars=200,
                                   help="Ngăn cách các cụm từ bằng dấu phẩy.")
    identity = (identity, CHECKPOINT.name, vocabulary.strip())
    if st.button("Nhận dạng", type="primary"):
        st.session_state.pop("result", None)
        try:
            with st.spinner("Đang chép lời…"), TemporaryDirectory() as temporary:
                source = sample
                if source is None:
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
        st.subheader("Bản chép lời")
        if not result["text"]:
            st.info("Không nhận được lời nói.")
        edited_text = st.text_area("Nghe lại và sửa chữ nếu cần", value=result["text"],
                                   key=f"transcript-{folder.name}")
        st.caption(f'Âm thanh {result["duration_seconds"]:.1f} giây · Xử lý {result["timings"]["total_seconds"]:.1f} giây')
        st.download_button("Tải bản TXT", (edited_text + "\n").encode("utf-8"),
                           file_name="ban-chep-loi.txt", mime="text/plain")
        with st.expander("Kiểm tra âm thanh model đã nghe"):
            st.audio(str(folder / "normalized.wav"), format="audio/wav")
            meta = result["audio"]
            if meta.get("rms_dbfs") is not None:
                st.caption(f'Mức trung bình (RMS) {meta["rms_dbfs"]:.1f} dBFS · '
                           f'Đỉnh {meta["peak_dbfs"]:.1f} dBFS · '
                           f'{meta["near_rail_percent"]:.3f}% mẫu sát toàn thang')
            if meta["digital_silence"]:
                st.caption("Toàn bộ mẫu âm thanh bằng 0.")
        if edited_text != result["text"]:
            with st.expander("Xem bản model nhận dạng ban đầu"):
                st.text(result["text"])
        if sample and REFERENCE.is_file():
            with st.expander("Đối chiếu với lời đọc gốc"):
                st.text(REFERENCE.read_text(encoding="utf-8"))


if __name__ == "__main__":
    main()
