export const $ = (id) => document.getElementById(id);

const list = $("segments");
const editor = $("editor");
const readMode = $("read-mode");
const editMode = $("edit-mode");
const download = $("save-text");

export function status(state, message) {
  $("status").dataset.state = state;
  $("status").textContent = message;
}

export function feedback(message = "") {
  $("feedback").textContent = message;
  $("feedback").hidden = !message;
}

export function formatTime(seconds) {
  const whole = Math.floor(seconds);
  return [Math.floor(whole / 60), whole % 60]
    .map((value) => String(value).padStart(2, "0"))
    .join(":");
}

function showEditor(editing) {
  $("transcript-reading").hidden = editing;
  editor.hidden = !editing;
  readMode.setAttribute("aria-pressed", String(!editing));
  editMode.setAttribute("aria-pressed", String(editing));
}

export function resetTranscript(message) {
  showEditor(false);
  list.replaceChildren();
  list.hidden = true;
  list.scrollTop = 0;
  editor.value = "";
  download.disabled = true;
  editMode.disabled = true;
  $("empty-transcript").textContent = message;
  $("empty-transcript").hidden = false;
}

export function appendSegment(segment, followLive = false) {
  const follow = followLive && list.scrollHeight - list.scrollTop - list.clientHeight < 32;
  const row = document.createElement("li");
  if (Number.isFinite(segment.start) && Number.isFinite(segment.end)) {
    const label = document.createElement("time");
    label.textContent = `${formatTime(segment.start)}–${formatTime(segment.end)}`;
    row.append(label);
  } else {
    row.classList.add("no-timestamp");
  }
  const body = document.createElement("p");
  body.textContent = segment.text;
  row.append(body);
  list.append(row);
  list.hidden = false;
  if (follow) list.scrollTop = list.scrollHeight;
  $("empty-transcript").hidden = true;
  editor.value += (editor.value ? "\n\n" : "") + segment.text;
  download.disabled = false;
}

export function finishTranscript(text = editor.value) {
  editor.value = text;
  editMode.disabled = false;
  download.disabled = false;
}

readMode.addEventListener("click", () => showEditor(false));
editMode.addEventListener("click", () => {
  showEditor(true);
  editor.focus();
});
download.addEventListener("click", () => {
  const url = URL.createObjectURL(new Blob([editor.value + "\n"], { type: "text/plain;charset=utf-8" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = "ban-chep-loi.txt";
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
});

const view = document.documentElement.dataset.view;
document.querySelector(`[data-view-option="${view}"]`).setAttribute("aria-current", "page");
import(view === "live" ? "./capture.js" : "./upload.js").catch(() => {
  status("error", "Không thể mở chế độ này");
  feedback("Hãy tải lại trang rồi thử lại.");
});
