import { $, appendSegment, feedback, finishTranscript, formatTime, resetTranscript, status } from "./workspace.js";

const startButton = $("start");
const stopButton = $("stop");
const recordOption = $("record");
const video = $("preview");
const recording = $("recording-download");
const sampleRate = 16000;
const sessionSeconds = 300;

let active = null;
let sessionNumber = 0;
let recordingUrl = null;

video.muted = true;
video.autoplay = true;
status("idle", "Chưa kết nối");
$("transcript-hint").textContent = "Mốc tính từ lúc bắt đầu chia sẻ.";
resetTranscript("Bản chép sẽ hiện theo từng đoạn khi tab phát tiếng nói.");

function stopRecording(session) {
  if (session.recorder?.state === "recording") session.recorder.stop();
}

function stopTracks(session) {
  session.stream?.getTracks().forEach((track) => track.stop());
}

function complete(session, state, label, message = "") {
  if (active !== session) return;
  active = null;
  clearTimeout(session.limitTimer);
  clearTimeout(session.finishTimer);
  stopRecording(session);
  stopTracks(session);
  if (session.node) session.node.port.onmessage = null;
  session.context?.close().catch(() => {});
  if (session.socket && session.socket.readyState < WebSocket.CLOSING) session.socket.close();
  video.srcObject = null;
  video.hidden = true;
  $("preview-placeholder").hidden = false;
  $("level").value = 0;
  startButton.disabled = false;
  stopButton.disabled = true;
  recordOption.disabled = false;
  status(state, label);
  if (message) feedback(message);
  if (session.started) {
    if ($("editor").value) finishTranscript();
    else resetTranscript("Chưa nhận được lời nói trong phiên này.");
  }
}

function stop(session, limit = false) {
  if (active !== session || session.stopping) return;
  session.stopping = true;
  session.atLimit = limit;
  stopButton.disabled = true;
  status("waiting", "Đang xử lý đoạn cuối");
  stopRecording(session);
  session.node.port.postMessage("finish");
  session.finishTimer = setTimeout(
    () => complete(session, "error", "Kết nối quá lâu", "Phiên đã dừng. Bạn có thể tải phần chữ đã nhận được."),
    30000,
  );
}

function startRecording(session) {
  try {
    const mimeType = ["video/mp4", "video/webm;codecs=vp8,opus"]
      .find((type) => MediaRecorder.isTypeSupported(type));
    if (!mimeType) throw new Error("unsupported recording format");
    session.recorder = new MediaRecorder(session.stream, { mimeType });
    const parts = [];
    session.recorder.addEventListener("dataavailable", (event) => {
      if (event.data.size) parts.push(event.data);
    });
    session.recorder.addEventListener("stop", () => {
      if (!parts.length || session.number !== sessionNumber) return;
      const type = session.recorder.mimeType || parts[0].type;
      recordingUrl = URL.createObjectURL(new Blob(parts, { type }));
      recording.href = recordingUrl;
      recording.download = `ban-quay-tab.${type.startsWith("video/mp4") ? "mp4" : "webm"}`;
      recording.hidden = false;
    });
    session.recorder.addEventListener("error", () => feedback("Trình duyệt gặp lỗi khi lưu bản quay."));
    session.recorder.start(1000);
  } catch {
    feedback("Trình duyệt gặp lỗi khi bắt đầu lưu bản quay.");
  }
}

function connect(session) {
  const url = new URL("./ws", import.meta.url);
  url.protocol = location.protocol === "https:" ? "wss:" : "ws:";
  const socket = new WebSocket(url);
  session.socket = socket;
  socket.addEventListener("message", (event) => {
    if (active !== session) return;
    const result = JSON.parse(event.data);
    if (result.type === "segment") appendSegment(result, true);
    if (result.type === "done") {
      complete(session, "idle", result.limit || session.atLimit ? "Đã đủ 5 phút" : "Đã dừng");
    }
    if (result.type === "error") complete(session, "error", "Lỗi nhận dạng", result.message);
  });
  socket.addEventListener("close", () => {
    complete(session, "error", "Mất kết nối", "Hãy kiểm tra máy chủ rồi chọn chia sẻ tab lại.");
  });
  return new Promise((resolve, reject) => {
    socket.addEventListener("open", resolve, { once: true });
    socket.addEventListener("error", () => reject(new Error("Chưa kết nối được máy chủ nhận dạng.")), { once: true });
    socket.addEventListener("close", () => reject(new Error("Kết nối đã đóng.")), { once: true });
  });
}

function forwardAudio(session, event) {
  if (active !== session || session.socket.readyState !== WebSocket.OPEN) return;
  if (event.data.type === "finished") {
    stopTracks(session);
    session.socket.send("finish");
    return;
  }

  const samples = event.data.samples;
  if (session.socket.bufferedAmount > 512 * 1024) {
    complete(session, "error", "Kết nối quá chậm", "Phiên đã dừng. Bạn có thể tải phần chữ đã nhận được.");
    return;
  }
  session.socket.send(samples);
  session.samples += samples.length;
  $("elapsed").textContent = formatTime(session.samples / sampleRate);
  let power = 0;
  for (const value of samples) power += (value / 32768) ** 2;
  const db = 10 * Math.log10(power / samples.length);
  $("level").value = Math.max(0, Math.min(100, (db + 60) * 100 / 60));
}

async function start() {
  if (active) return;
  if (!navigator.mediaDevices?.getDisplayMedia || !window.AudioWorkletNode) {
    status("error", "Trình duyệt chưa hỗ trợ");
    feedback("Mở trang này trong Chrome trên máy tính qua localhost hoặc HTTPS.");
    return;
  }

  const session = { number: ++sessionNumber, samples: 0 };
  active = session;
  startButton.disabled = true;
  recordOption.disabled = true;
  feedback();
  status("waiting", "Đang chọn tab");
  try {
    session.stream = await navigator.mediaDevices.getDisplayMedia({
      video: { displaySurface: "browser", width: { max: 1280 }, frameRate: { max: 24 } },
      audio: true,
      systemAudio: "exclude",
      selfBrowserSurface: "exclude",
    });
    const [videoTrack] = session.stream.getVideoTracks();
    const audioTracks = session.stream.getAudioTracks();
    const surface = videoTrack.getSettings().displaySurface;
    if ((surface && surface !== "browser") || !audioTracks.length) {
      throw new Error("Chọn tab có âm thanh và bật Chia sẻ âm thanh của tab.");
    }

    status("waiting", "Đang kết nối");
    session.context = new AudioContext({ sampleRate });
    await session.context.resume();
    await session.context.audioWorklet.addModule(new URL("./pcm-worklet.js", import.meta.url));
    await connect(session);
    if (session.stream.getTracks().some((track) => track.readyState === "ended")) {
      throw new Error("Tab đã ngừng chia sẻ. Hãy chọn tab lại.");
    }
    resetTranscript("Đang chờ lời nói từ tab.");
    $("elapsed").textContent = "00:00";
    if (recordingUrl) URL.revokeObjectURL(recordingUrl);
    recordingUrl = null;
    recording.hidden = true;

    video.srcObject = session.stream;
    video.hidden = false;
    $("preview-placeholder").hidden = true;
    session.node = new AudioWorkletNode(session.context, "pcm-capture");
    session.node.port.onmessage = (event) => forwardAudio(session, event);
    const audio = session.context.createMediaStreamSource(new MediaStream(audioTracks));
    audio.connect(session.node);
    session.node.connect(session.context.destination);
    session.stream.getTracks().forEach((track) => track.addEventListener("ended", () => stop(session), { once: true }));
    if (recordOption.checked) startRecording(session);
    session.started = true;
    session.limitTimer = setTimeout(() => stop(session, true), sessionSeconds * 1000);
    status("live", "Đang chép lời");
    stopButton.disabled = false;
  } catch (error) {
    const cancelled = error.name === "NotAllowedError";
    complete(session, cancelled ? "idle" : "error", cancelled ? "Chưa chia sẻ" : "Chưa bắt đầu",
      cancelled ? "Bạn có thể bấm Chia sẻ tab để thử lại." : error.message);
  }
}

startButton.addEventListener("click", start);
stopButton.addEventListener("click", () => {
  if (active) stop(active);
});
