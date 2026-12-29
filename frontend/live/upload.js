import { waitJob, request } from "/services/jobs.js";
import { $, appendSegment, feedback, finishTranscript, formatTime, resetTranscript, setMeeting, status } from "./workspace.js";

const fileInput = $("file");
const drop = $("file-drop");
const recognize = $("recognize");
const video = $("preview");
const audio = $("file-audio");
let selected = null;
let objectUrl = null;

video.controls = true;
video.preload = "metadata";
$("video-preview").hidden = true;

function resetAudio() {
  for (const element of [video, audio, $("video-audio-player"), $("normalized-audio")]) {
    element.removeAttribute("src");
    element.load();
  }
  video.hidden = true;
  audio.hidden = true;
  $("video-preview").hidden = true;
  $("video-audio").hidden = true;
  $("diagnostics").hidden = true;
}

function selectFile(file) {
  if (fileInput.disabled || !file) return;
  const suffix = "." + file.name.split(".").at(-1).toLowerCase();
  if (![".wav", ".mp3", ".mp4"].includes(suffix) || !file.size || file.size > 2 * 1024 ** 3) {
    feedback(file.size > 2 * 1024 ** 3 ? "Tệp vượt giới hạn 2 GiB." : "Hãy chọn tệp WAV, MP3 hoặc MP4 có dữ liệu.");
    return;
  }

  resetAudio();
  if (objectUrl) URL.revokeObjectURL(objectUrl);
  objectUrl = URL.createObjectURL(file);
  const isVideo = suffix === ".mp4";
  const player = isVideo ? video : audio;
  player.src = objectUrl;
  player.hidden = false;
  $("video-preview").hidden = !isVideo;
  $("preview-placeholder").hidden = true;
  $("file-label").textContent = file.name;
  $("file-detail").textContent = `${(file.size / 1024 ** 2).toFixed(1)} MiB · Bấm để đổi tệp`;
  selected = { file, suffix, isVideo };
  feedback();
  status("idle", "Sẵn sàng nhận dạng");
  $("transcript-hint").textContent = "Mốc tính từ đầu tệp.";
  resetTranscript("Bấm Nhận dạng để tạo bản chép.");
  recognize.disabled = false;
}

function showAudio(result) {
  const stats = result.audio;
  $("diagnostics").hidden = false;
  $("signal-levels").textContent = stats.digital_silence
    ? "Toàn bộ mẫu âm thanh bằng 0."
    : `RMS ${stats.rms_dbfs.toFixed(1)} dBFS · Đỉnh ${stats.peak_dbfs.toFixed(1)} dBFS · ${stats.near_rail_percent.toFixed(3)}% mẫu sát toàn thang`;
  const player = selected.isVideo ? $("video-audio-player") : $("normalized-audio");
  player.src = result.audio_url;
  $("normalized-audio").hidden = selected.isVideo;
  $("video-audio").hidden = !selected.isVideo;
}

async function transcribe() {
  if (!selected || recognize.disabled) return;
  recognize.disabled = true;
  fileInput.disabled = true;
  $("vocabulary").disabled = true;
  $("video-audio").hidden = true;
  $("diagnostics").hidden = true;
  feedback();
  status("waiting", "Đang nhận dạng");
  resetTranscript("Đang xử lý âm thanh…");
  $("transcript-hint").textContent = "Mốc tính từ đầu tệp.";

  try {
    const job = await request("/api/transcribe", {
      method: "POST",
      headers: {
        "Prefer": "respond-async",
        "Content-Type": "application/octet-stream",
        "X-File-Extension": selected.suffix,
        "X-File-Name": encodeURIComponent(selected.file.name),
        "X-Vocabulary": encodeURIComponent($("vocabulary").value),
      },
      body: selected.file,
    });
    await waitJob(job.id, message => status("waiting", message), " Mở trang Cuộc họp để tiếp tục hoặc xóa.");
    const result = await request("/api/jobs/" + job.id + "/result");
    setMeeting(job.id);
    if (result.segments.length) result.segments.forEach((segment) => appendSegment(segment));
    else if (result.text) appendSegment({ text: result.text });
    else resetTranscript("Không nhận được lời nói.");
    finishTranscript(result.text);
    showAudio(result);
    $("transcript-hint").textContent = `${formatTime(result.duration)} âm thanh · ${result.processing_seconds.toFixed(1)} giây xử lý`;
    status("live", "Đã nhận dạng");
  } catch (error) {
    feedback(error.message);
    resetTranscript("Bấm Nhận dạng để thử lại.");
    status("error", "Xử lý chưa hoàn tất");
  } finally {
    recognize.disabled = false;
    fileInput.disabled = false;
    $("vocabulary").disabled = false;
  }
}

fileInput.addEventListener("change", () => {
  selectFile(fileInput.files[0]);
  fileInput.value = "";
});
drop.addEventListener("dragover", (event) => {
  event.preventDefault();
  if (!fileInput.disabled) drop.classList.add("dragging");
});
drop.addEventListener("dragleave", () => drop.classList.remove("dragging"));
drop.addEventListener("drop", (event) => {
  event.preventDefault();
  drop.classList.remove("dragging");
  selectFile(event.dataTransfer.files[0]);
});
recognize.addEventListener("click", transcribe);
