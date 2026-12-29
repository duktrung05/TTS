import { patchSegment } from "/services/jobs.js";
export const $ = id => document.getElementById(id);
const list = $("segments");
const segments = [];
let meetingId = null;
export function setMeeting(id) {
  meetingId = id;
  $("open-meeting").hidden = !id;
  if (id) $("open-meeting").href = "/meetings/#" + id;
}

export function status(state, message) {
  $("status").dataset.state = state;
  $("status").textContent = message;
}
export function feedback(message = "") {
  $("feedback").textContent = message;
  $("feedback").hidden = !message;
}
export function formatTime(seconds) {
  return [Math.floor(seconds / 60), Math.floor(seconds % 60)].map(v => String(v).padStart(2,"0")).join(":");
}
function mode(edit) {
  list.dataset.edit = String(edit);
  $("read-mode").setAttribute("aria-pressed", String(!edit));
  $("edit-mode").setAttribute("aria-pressed", String(edit));
}
export function resetTranscript(message) {
  segments.length = 0;
  setMeeting(null);
  mode(false);
  list.replaceChildren();
  list.hidden = true;
  for (const id of ["save-text","save-json","edit-mode"]) $(id).disabled = true;
  $("empty-transcript").textContent = message;
  $("empty-transcript").hidden = false;
}
export function appendSegment(segment, followLive = false) {
  const s = {...segment, id:segment.id || segment.segment_id || segments.length + 1,
    original_text:segment.original_text ?? segment.text, edited_text:segment.edited_text ?? segment.text,
    speaker_id:segment.speaker_id || "", speaker_name:segment.speaker_name || "", is_bookmarked:!!segment.is_bookmarked};
  segments.push(s);
  const row = document.createElement("li");
  const time = document.createElement("time");
  time.textContent = formatTime(s.start || 0) + "–" + formatTime(s.end || 0);
  const body = document.createElement("p");
  body.textContent = s.edited_text;
  row.append(time, body);
  const form = document.createElement("form");
  const inputs = {};
  for (const [key, caption] of [["speaker_id","Mã người nói"],["speaker_name","Tên người nói"],["edited_text","Lời đã chỉnh"],["is_bookmarked","Đánh dấu"]]) {
    const label = document.createElement("label");
    label.textContent = caption;
    const input = document.createElement(key === "edited_text" ? "textarea" : "input");
    if (key === "is_bookmarked") {input.type = "checkbox"; input.checked = s[key];}
    else input.value = s[key];
    label.append(input);
    inputs[key] = input;
    form.append(label);
  }
  const save = document.createElement("button");
  save.textContent = "Lưu đoạn";
  form.append(save);
  form.onsubmit = async event => {
    event.preventDefault();
    save.disabled = true;
    try {
      const changes = Object.fromEntries(Object.entries(inputs).map(([k,v]) => [k, v.type === "checkbox" ? v.checked : v.value]));
      if (meetingId) await patchSegment(meetingId, s.id, changes);
      Object.assign(s, changes, {text:changes.edited_text});
      body.textContent = s.edited_text;
      feedback(meetingId ? "Đã lưu đoạn." : "Đã sửa trong phiên. Tải JSON để lưu bản chép.");
    } catch (e) { feedback(e.message); }
    finally { save.disabled = false; }
  };
  row.append(form);
  const follow = followLive && list.scrollHeight - list.scrollTop - list.clientHeight < 32;
  list.append(row);
  list.hidden = false;
  if (follow) list.scrollTop = list.scrollHeight;
  $("empty-transcript").hidden = true;
  $("save-text").disabled = $("save-json").disabled = false;
}
export function finishTranscript() { $("edit-mode").disabled = !segments.length; }
$("read-mode").onclick = () => mode(false);
$("edit-mode").onclick = () => mode(true);
function download(json) {
  const content = json ? JSON.stringify({meeting_id:meetingId, segments}, null, 2) : segments.map(s=>s.edited_text).join("\n\n");
  const url = URL.createObjectURL(new Blob([content], {type:json ? "application/json" : "text/plain;charset=utf-8"}));
  const link = document.createElement("a");
  link.href = url;
  link.download = "ban-chep." + (json ? "json" : "txt");
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
$("save-text").onclick = () => download(false);
$("save-json").onclick = () => download(true);
const view = document.documentElement.dataset.view;
document.querySelector(`[data-view-option="${view}"]`).setAttribute("aria-current", "page");
import(view === "live" ? "./capture.js" : "./upload.js").catch(() => status("error","Không thể mở chế độ này"));
