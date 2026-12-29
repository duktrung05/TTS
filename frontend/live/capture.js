import { $, appendSegment, feedback, finishTranscript, formatTime, resetTranscript, setMeeting, status } from "./workspace.js";

const startButton = $("start");
const stopButton = $("stop");
const recordOption = $("record");
const video = $("preview");
let directory = null;
const source = $("source");
const sampleRate = 16000;
const sessionSeconds = 7200;

let active = null;
let sessionNumber = 0;


video.muted = true;
video.autoplay = true;
status("idle", "Chưa kết nối");
$("transcript-hint").textContent = "Mốc tính từ lúc bắt đầu chia sẻ.";
resetTranscript("Bản chép sẽ hiện theo từng đoạn khi có tiếng nói.");

function stopRecording(session) {
  for (const recorder of session.recorders) {
    if (recorder.state !== "inactive") recorder.stop();
  }
}

function stopTracks(session) {
  for (const stream of session.streams) stream.getTracks().forEach(track => track.stop());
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
  recordOption.disabled = source.disabled = $("consent").disabled = $("choose-folder").disabled = false;
  $("consent").checked = false;
  status(state, label);
  if (message) feedback(message);
  if (session.started) {
    finishTranscript();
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

$("choose-folder").onclick = async () => {
  try {
    directory = await window.showDirectoryPicker({mode:"readwrite"});
    recordOption.checked = true;
    $("folder-name").textContent = directory.name;
  } catch (e) { if (e.name !== "AbortError") feedback("Cần trình duyệt hỗ trợ chọn thư mục ghi âm."); }
};

// Write each MediaRecorder chunk to disk with a bounded backlog.
async function record(session, stream, name) {
  const recorder = new MediaRecorder(stream);
  const ext = recorder.mimeType.includes("mp4") ? "mp4" : "webm";
  const handle = await directory.getFileHandle(session.prefix + "-" + name + "." + ext, {create:true});
  const writer = await handle.createWritable();
  let tail = Promise.resolve(), pending = 0, failed = false;
  recorder.ondataavailable = event => {
    if (failed || !event.data.size) return;
    pending += event.data.size;
    if (pending > 16 * 1024 ** 2) {
      failed = true;
      feedback("Ổ đĩa ghi quá chậm. Đã dừng lưu tệp " + name);
      if (recorder.state !== "inactive") recorder.stop();
      return;
    }
    tail = tail.then(() => writer.write(event.data)).catch(() => {
      failed = true;
      feedback("Không ghi được tệp " + name);
      if (recorder.state !== "inactive") recorder.stop();
    }).finally(() => {pending -= event.data.size;});
  };
  recorder.onstop = () => tail.then(() => writer.close()).catch(() => feedback("Không đóng được tệp " + name));
  recorder.onerror = () => feedback("Lỗi ghi nguồn " + name);
  session.recorders.push(recorder);
  try { recorder.start(1000); } catch (error) { await writer.abort(); throw error; }
}

function connect(session) {
  const url = new URL("./ws?save=1", import.meta.url);
  url.protocol = location.protocol === "https:" ? "wss:" : "ws:";
  const socket = new WebSocket(url);
  session.socket = socket;
  socket.addEventListener("message", (event) => {
    if (active !== session) return;
    const result = JSON.parse(event.data);
    if (result.type === "segment") appendSegment(result, true);
    if (result.type === "done") {
      if (result.meeting_id) setMeeting(result.meeting_id);
      complete(session, "idle", result.limit || session.atLimit ? "Đã đủ 120 phút" : "Đã dừng");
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
  if (!$("consent").checked) { feedback("Cần xác nhận sự đồng ý trước khi thu."); return; }
  if (recordOption.checked && !directory) { feedback("Chọn thư mục lưu tệp trước khi bắt đầu."); return; }
  const session = {number:++sessionNumber, samples:0, streams:[], recorders:[], prefix:"hop-" + Date.now()};
  active = session;
  startButton.disabled = source.disabled = recordOption.disabled = $("consent").disabled = $("choose-folder").disabled = true;
  feedback();
  status("waiting", "Đang xin quyền thu âm");
  try {
    if (source.value !== "mic") {
      session.tab = await navigator.mediaDevices.getDisplayMedia({
        video:{displaySurface:"browser", frameRate:{max:24}}, audio:true, selfBrowserSurface:"exclude"
      });
      session.streams.push(session.tab);
      const surface = session.tab.getVideoTracks()[0]?.getSettings().displaySurface;
      if ((surface && surface !== "browser") || !session.tab.getAudioTracks().length)
        throw new Error("Chọn tab và bật chia sẻ âm thanh của tab.");
    }
    if (source.value !== "tab") {
      session.mic = await navigator.mediaDevices.getUserMedia({audio:{echoCancellation:true}, video:false});
      session.streams.push(session.mic);
    }
    status("waiting", "Đang kết nối");
    session.context = new AudioContext({ sampleRate });
    await session.context.resume();
    await session.context.audioWorklet.addModule(new URL("./pcm-worklet.js", import.meta.url));
    await connect(session);
    if (session.streams.flatMap(s => s.getTracks()).some((track) => track.readyState === "ended")) {
      throw new Error("Tab đã ngừng chia sẻ. Hãy chọn tab lại.");
    }
    resetTranscript("Đang chờ lời nói.");
    $("elapsed").textContent = "00:00";
    video.srcObject = session.tab || null;
    video.hidden = !session.tab;
    $("preview-placeholder").hidden = !!session.tab;
    session.node = new AudioWorkletNode(session.context, "pcm-capture");
    session.node.port.onmessage = event => forwardAudio(session, event);
    for (const stream of session.streams) {
      const input = session.context.createMediaStreamSource(new MediaStream(stream.getAudioTracks()));
      const gain = session.context.createGain();
      gain.gain.value = 1 / session.streams.length;
      input.connect(gain).connect(session.node);
      stream.getTracks().forEach(track => track.addEventListener("ended", () => stop(session), {once:true}));
    }
    if (recordOption.checked) {
      if (session.tab) await record(session, session.tab, "tab");
      if (session.mic) await record(session, session.mic, "microphone");
    }
    session.node.connect(session.context.destination);
    session.started = true;
    session.limitTimer = setTimeout(() => stop(session, true), sessionSeconds * 1000);
    status("live", "● Đang thu và lưu biên bản");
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
