import { request, patchSegment } from "/services/jobs.js";
import * as api from "/services/meetings.js";

const el = id => document.getElementById(id);
const audio = el("audio");
const threads = new Map();
let current = null;
let version = 0;
let library = [];
let jobs = [];
let shownJobs = "";
let pollTimer;

function node(tag, text = "", className = "") {
  const element = document.createElement(tag);
  element.textContent = text;
  if (className) element.className = className;
  return element;
}
function button(text, action, className = "") {
  const element = node("button", text, className);
  element.type = "button";
  element.onclick = action;
  return element;
}
function notify(id, message = "", state = "info") {
  el(id).dataset.state = state;
  el(id).textContent = message;
}
const fail = (id, error) => notify(id, error.message, "error");

function clock(seconds) {
  const total = Math.floor(seconds || 0);
  const parts = [Math.floor(total / 60) % 60, total % 60];
  const hours = Math.floor(total / 3600);
  if (hours) parts.unshift(hours);
  return parts.map((part, i) => i ? String(part).padStart(2, "0") : part).join(":");
}
function duration(seconds) {
  const total = Math.round(seconds);
  if (total < 60) return total + " giây";
  const minutes = Math.floor(total / 60);
  if (minutes < 60) return minutes + " phút" + (minutes < 10 && total % 60 ? " " + total % 60 + " giây" : "");
  return Math.floor(minutes / 60) + " giờ" + (minutes % 60 ? " " + minutes % 60 + " phút" : "");
}
function dayGroup(date) {
  const start = new Date();
  start.setHours(0, 0, 0, 0);
  if (date >= start) return "Hôm nay";
  start.setDate(start.getDate() - 1);
  return date >= start ? "Hôm qua" : "Trước đó";
}

/* Sidebar */
function showLibrary() {
  const query = el("search").value.trim().toLocaleLowerCase("vi");
  const matches = library.filter(m => m.title.toLocaleLowerCase("vi").includes(query));
  el("library").replaceChildren();
  if (!matches.length) el("library").append(node("p", query ? "Không có cuộc họp nào khớp." : "Chưa có cuộc họp nào."));
  let group = "";
  for (const m of matches) {
    const created = new Date(m.created);
    const day = dayGroup(created);
    if (day !== group) el("library").append(node("h2", group = day));
    const time = created.toLocaleTimeString("vi-VN", {hour: "2-digit", minute: "2-digit"});
    const when = day === "Trước đó" ? created.toLocaleDateString("vi-VN") + " " + time : time;
    const link = node("a", m.title);
    link.href = "#" + m.id;
    link.dataset.id = m.id;
    link.setAttribute("aria-current", String(m.id === current?.id));
    link.append(node("span", when + " · " + duration(m.duration), "meta"));
    el("library").append(link);
  }
}
const jobStates = {queued: "Đang chờ", processing: "Đang chép", recording: "Đang thu", failed: "Bị lỗi", interrupted: "Bị gián đoạn"};
function showJobs() {
  el("pending").replaceChildren(...jobs.map(job => {
    const row = node("div", "", "job");
    const stopped = ["failed", "interrupted"].includes(job.status);
    const done = job.duration ? Math.floor(100 * job.processed / job.duration) : 0;
    row.append(node("strong", job.title), node("span", jobStates[job.status] + (done ? ` · ${done}%` : ""), "meta"));
    if (job.status === "processing") {
      const bar = node("progress");
      bar.max = 100;
      if (done) bar.value = done;
      bar.setAttribute("aria-label", "Tiến độ chép lời");
      row.append(bar);
    }
    if (stopped) {
      if (job.error) row.append(node("span", job.error, "meta"));
      const actions = node("div", "", "actions");
      actions.append(button("Tiếp tục", async event => {
        event.currentTarget.disabled = true;
        try { await request("/api/jobs/" + job.id + "/resume", {method: "POST"}); }
        catch (error) { fail("library-notice", error); }
        shownJobs = "";
        refresh().catch(error => fail("library-notice", error));
      }), button("Xóa", () => removeMeeting(job.id), "danger"));
      row.append(actions);
    }
    return row;
  }));
}
async function refresh() {
  clearTimeout(pollTimer);
  try {
    jobs = await request("/api/jobs");
    const state = JSON.stringify(jobs);
    // Redraw only on change so polling does not steal keyboard focus.
    if (state !== shownJobs) {
      const meetings = await api.list();
      if (JSON.stringify(meetings) !== JSON.stringify(library) || !shownJobs) {
        library = meetings;
        showLibrary();
      }
      shownJobs = state;
      showJobs();
    }
  } finally {
    clearTimeout(pollTimer);
    if (jobs.some(job => ["queued", "processing", "recording"].includes(job.status)))
      pollTimer = setTimeout(() => refresh().catch(() => {}), 2000);
  }
}
el("search").oninput = showLibrary;

/* Player */
function seek(seconds, play = true) {
  audio.currentTime = seconds;
  if (play) audio.play().catch(error => {
    // Pausing or switching meetings while loading is not a failure.
    if (error.name === "NotAllowedError") notify("notice", "Trình duyệt đang chặn phát âm thanh. Bấm nút phát để thử lại.", "error");
  });
}
function followAudio() {
  el("now").textContent = clock(audio.currentTime);
  el("seek").value = audio.currentTime;
  if (!current) return;
  const active = current.segments.find(s => audio.currentTime >= s.start && audio.currentTime < s.end);
  const started = !audio.paused || audio.currentTime > 0;
  for (const row of el("transcript").children) {
    const playing = started && !!active && row.dataset.id === String(active.id);
    if (playing && !row.classList.contains("playing") && !audio.paused && !el("transcript").contains(document.activeElement?.closest("form")))
      row.scrollIntoView({block: "nearest", behavior: "smooth"});
    row.classList.toggle("playing", playing);
  }
}
audio.ontimeupdate = followAudio;
audio.onplay = audio.onpause = () => {
  el("play").classList.toggle("on", !audio.paused);
  el("play").setAttribute("aria-label", audio.paused ? "Phát" : "Tạm dừng");
};
audio.onerror = () => {
  el("play").disabled = el("seek").disabled = true;
  notify("notice", "Không tìm thấy bản ghi âm của cuộc họp này. Bạn vẫn đọc được bản chép.", "error");
};
el("play").onclick = () => audio.paused ? seek(audio.currentTime) : audio.pause();
el("seek").oninput = () => seek(Number(el("seek").value), false);
el("speed").onclick = () => {
  const speeds = [1, 1.25, 1.5, 2];
  audio.defaultPlaybackRate = audio.playbackRate = speeds[(speeds.indexOf(audio.playbackRate) + 1) % speeds.length];
  el("speed").textContent = String(audio.playbackRate).replace(".", ",") + "×";
};

/* Notes */
function showTab(name) {
  el("detail").dataset.tab = name;
  for (const tab of document.querySelectorAll("[data-show]")) tab.setAttribute("aria-pressed", String(tab.dataset.show === name));
}
for (const tab of document.querySelectorAll("[data-show]")) tab.onclick = () => showTab(tab.dataset.show);
matchMedia("(max-width: 78rem)").onchange = event => {
  if (!event.matches && el("detail").dataset.tab === "assistant") showTab("transcript");
};

function timeButton(s) {
  const element = button(clock(s.start), () => seek(s.start), "time");
  element.setAttribute("aria-label", "Phát từ " + clock(s.start));
  return element;
}
async function saveSegment(meeting, s, changes) {
  await patchSegment(meeting.id, s.id, changes);
  const fresh = await api.get(meeting.id);
  if (current?.id !== meeting.id) return;
  // Keep the player, the conversation and other open editors as they are.
  current = fresh;
  const row = el("transcript").querySelector(`[data-id="${s.id}"]`);
  row.replaceWith(segmentRow(fresh, fresh.segments.find(item => item.id === s.id)));
  showOverview();
  followAudio();
}
function segmentRow(meeting, s) {
  const row = node("section", "", "segment");
  row.dataset.id = s.id;
  const body = node("div");
  const head = node("div", "", "segment-head");
  if (s.speaker) {
    const names = [...new Set(meeting.segments.map(item => item.speaker).filter(Boolean))];
    const avatar = node("span", s.speaker.trim().split(/\s+/).at(-1).slice(0, 1).toUpperCase(), "avatar");
    avatar.style.setProperty("--hue", (175 + names.indexOf(s.speaker) * 137) % 360);
    avatar.setAttribute("aria-hidden", "true");
    row.append(avatar);
    head.append(node("strong", s.speaker));
  } else row.classList.add("no-speaker");
  const tools = node("span", "", "tools");
  const mark = button(s.is_bookmarked ? "★ Đã đánh dấu" : "☆ Đánh dấu", async () => {
    mark.disabled = true;
    try { await saveSegment(meeting, s, {is_bookmarked: !s.is_bookmarked}); }
    catch (error) { fail("notice", error); mark.disabled = false; }
  });
  mark.setAttribute("aria-pressed", String(s.is_bookmarked));
  const text = node("p", s.text, "segment-text");
  const edit = button("Sửa", () => { text.hidden = true; edit.disabled = true; body.append(editor(meeting, s, () => {
    body.querySelector("form").remove();
    text.hidden = edit.disabled = false;
    edit.focus();
  })); body.querySelector("textarea").focus(); });
  tools.append(mark, edit);
  head.append(timeButton(s), tools);
  body.append(head, text);
  row.append(body);
  return row;
}
function editor(meeting, s, close) {
  const form = node("form");
  const words = node("textarea");
  words.value = s.edited_text;
  words.maxLength = 4000;
  words.rows = 4;
  const speaker = node("input");
  speaker.value = s.speaker_name;
  speaker.maxLength = 120;
  const wordsLabel = node("label", "Lời thoại");
  wordsLabel.append(words);
  const speakerLabel = node("label", "Người nói (chỉ đoạn này)");
  speakerLabel.append(speaker);
  const actions = node("div", "", "actions");
  const save = node("button", "Lưu", "primary");
  actions.append(save, button("Hủy", close, "secondary"));
  form.append(wordsLabel, speakerLabel);
  if (s.original_text !== s.edited_text) form.append(node("p", "Bản gốc: " + s.original_text, "meta"));
  form.append(actions);
  form.onkeydown = event => { if (event.key === "Escape" && !event.isComposing) close(); };
  form.onsubmit = async event => {
    event.preventDefault();
    save.disabled = true;
    try {
      await saveSegment(meeting, s, {edited_text: words.value, speaker_name: speaker.value.trim()});
      notify("notice");
    } catch (error) { fail("notice", error); save.disabled = false; }
  };
  return form;
}
function showOverview() {
  const m = current;
  el("summary").replaceChildren(...(m.summary.length ? m.summary : ["Chưa có lời thoại."]).map(text => node("li", text)));
  el("tasks").replaceChildren(...m.tasks.map(task => {
    const row = node("label");
    const box = node("input");
    box.type = "checkbox";
    box.checked = task.done;
    box.onchange = async () => {
      box.disabled = true;
      try {
        await api.update(m.id, task.segment_id, box.checked);
        task.done = box.checked;
      } catch (error) { box.checked = !box.checked; fail("notice", error); }
      finally { box.disabled = false; }
    };
    row.append(box, node("span", task.text));
    return row;
  }));
  if (!m.tasks.length) el("tasks").append(node("p", "Chưa tìm thấy đầu việc.", "meta"));
}

/* Assistant */
function say(id, content, className = "") {
  const message = node("div", "", "message " + className);
  message.append(...[content].flat());
  threads.get(id).push(message);
  if (current?.id === id) {
    el("thread").append(message);
    el("thread").scrollTop = el("thread").scrollHeight;
  }
  return message;
}
function sourceCard(s) {
  const card = button("", () => {
    showTab("transcript");
    el("transcript").querySelector(`[data-id="${s.id}"]`)?.scrollIntoView({block: "center"});
    if (!el("play").disabled) seek(s.start);
  }, "source");
  card.append(node("b", clock(s.start) + (s.speaker ? " · " + s.speaker : "")), s.text);
  return card;
}
const answers = {
  summary: m => {
    if (!m.summary.length) return "Cuộc họp chưa có lời thoại để tóm tắt.";
    const points = node("ul");
    points.append(...m.summary.map(text => node("li", text)));
    return ["Những câu nổi bật trong cuộc họp:", points];
  },
  tasks: m => m.tasks.length ? [`Có ${m.tasks.length} đoạn có thể là đầu việc:`, ...m.tasks.map(sourceCard)] : "Tôi chưa thấy câu nào giống đầu việc.",
  bookmarks: m => {
    const marked = m.segments.filter(s => s.is_bookmarked);
    return marked.length ? [`Bạn đã đánh dấu ${marked.length} đoạn:`, ...marked.map(sourceCard)] : "Bạn chưa đánh dấu đoạn nào. Bấm “Đánh dấu” ở một đoạn trong bản chép để lưu lại.";
  },
};
for (const prompt of document.querySelectorAll("[data-prompt]")) prompt.onclick = () => {
  say(current.id, prompt.textContent, "user");
  say(current.id, answers[prompt.dataset.prompt](current));
};
const chat = el("chat");
chat.onsubmit = async event => {
  event.preventDefault();
  const id = current.id;
  const question = chat.elements.question.value.trim();
  const send = chat.querySelector("button");
  if (!question || send.disabled) return;
  send.disabled = true;
  chat.reset();
  say(id, question, "user");
  const reply = say(id, "Đang tìm trong bản chép…", "pending");
  try {
    const {sources} = await api.ask(id, question);
    reply.replaceChildren(...(sources.length ? [`Tìm thấy ${sources.length} đoạn liên quan:`, ...sources.map(sourceCard)]
      : ["Không có đoạn nào khớp. Thử dùng từ đã được nói trong cuộc họp."]));
    reply.className = "message";
  } catch (error) {
    reply.textContent = error.message;
    reply.className = "message error";
  } finally {
    send.disabled = false;
    if (current?.id === id) el("thread").scrollTop = el("thread").scrollHeight;
  }
};
chat.onkeydown = event => {
  // Enter also confirms a word in Vietnamese input methods.
  if (event.key !== "Enter" || event.shiftKey || event.isComposing) return;
  event.preventDefault();
  chat.requestSubmit();
};

/* Navigation: the address holds the open meeting, so reload and Back work. */
function render(m) {
  current = m;
  el("title").textContent = m.title;
  document.title = m.title + " · Trợ lý họp";
  const created = new Date(m.created);
  const speakers = new Set(m.segments.map(s => s.speaker).filter(Boolean)).size;
  el("meta").textContent = [created.toLocaleDateString("vi-VN") + ", " + created.toLocaleTimeString("vi-VN", {hour: "2-digit", minute: "2-digit"}), duration(m.duration),
    speakers ? speakers + " người nói (ước lượng)" : ""].filter(Boolean).join(" · ");
  notify("notice");
  el("menu").open = false;
  el("play").disabled = el("seek").disabled = false;
  el("seek").max = m.duration;
  el("total").textContent = clock(m.duration);
  audio.src = m.audio_url;
  el("transcript").replaceChildren(...m.segments.map(s => segmentRow(m, s)));
  if (!m.segments.length) el("transcript").append(node("p", "Không nhận được lời nói trong bản ghi này.", "meta"));
  el("transcript").scrollTop = 0;
  followAudio();
  showOverview();
  showTab("transcript");
  if (!threads.has(m.id)) {
    threads.set(m.id, []);
    say(m.id, "Bạn muốn tìm gì trong cuộc họp này? Mỗi câu trả lời kèm mốc thời gian để nghe lại.");
  }
  el("thread").replaceChildren(...threads.get(m.id));
  chat.reset();
}
function showView() {
  el("home").hidden = !!current;
  el("detail").hidden = !current;
  document.body.classList.toggle("viewing", !!current);
  for (const link of el("library").querySelectorAll("a")) link.setAttribute("aria-current", String(link.dataset.id === current?.id));
}
async function route() {
  const token = ++version;
  const id = location.hash.slice(1);
  if (/^\d{8}T\d{6}-[0-9a-f]{8}$/.test(id)) {
    try {
      const meeting = await api.get(id);
      if (token !== version) return;
      notify("library-notice");
      render(meeting);
    } catch (error) { if (token === version) fail("library-notice", error); return; }
  } else {
    current = null;
    document.title = "Trợ lý họp";
    audio.removeAttribute("src");
    audio.load();
  }
  showView();
}
addEventListener("hashchange", route);

/* New meeting */
const create = el("create");
const createButton = create.querySelector("button");
const fileInput = create.elements.file;
const drop = el("file-drop");
let suggestedTitle = "";
for (let i = 1; i <= 8; i++) create.elements.speakers.add(new Option(i + " người", i));
function showFile() {
  const file = fileInput.files[0];
  el("file-label").textContent = file ? file.name : "Chọn hoặc kéo thả bản ghi";
  el("file-detail").textContent = file ? (file.size / 1024 ** 2).toFixed(1).replace(".", ",") + " MiB · Bấm để đổi tệp" : "";
}
fileInput.onchange = () => {
  const file = fileInput.files[0];
  notify("create-notice");
  if (file) {
    const problem = !/\.(wav|mp3|mp4)$/i.test(file.name) || !file.size ? "Hãy chọn tệp WAV, MP3 hoặc MP4 có dữ liệu."
      : file.size > 2 * 1024 ** 3 ? "Tệp vượt giới hạn 2 GiB." : "";
    if (problem) {
      fileInput.value = "";
      notify("create-notice", problem, "error");
    } else {
      // Keep a title the user typed; only replace an earlier suggestion.
      const title = create.elements.title;
      if (!title.value.trim() || title.value === suggestedTitle)
        title.value = suggestedTitle = file.name.replace(/\.[^.]+$/, "").trim().slice(0, 160);
    }
  }
  showFile();
};
drop.ondragover = event => {
  event.preventDefault();
  if (!fileInput.disabled) drop.classList.add("dragging");
};
drop.ondragleave = () => drop.classList.remove("dragging");
drop.ondrop = event => {
  event.preventDefault();
  drop.classList.remove("dragging");
  if (fileInput.disabled || !event.dataTransfer.files.length) return;
  const chosen = new DataTransfer();
  chosen.items.add(event.dataTransfer.files[0]);
  fileInput.files = chosen.files;
  fileInput.onchange();
};
create.onsubmit = async event => {
  event.preventDefault();
  const {title, speakers} = create.elements;
  const file = fileInput.files[0];
  const view = version;
  createButton.disabled = fileInput.disabled = true;
  notify("create-notice", "Đang tải bản ghi lên…");
  try {
    const meeting = await api.create(title.value, speakers.value, file, message => {
      notify("create-notice", message);
      if (!jobs.length) refresh().catch(() => {});
    });
    create.reset();
    suggestedTitle = "";
    showFile();
    notify("create-notice");
    shownJobs = "";
    await refresh();
    // Do not pull the user away from a meeting opened in the meantime.
    if (view === version) location.hash = meeting.id;
    else notify("library-notice", "Đã tạo biên bản “" + meeting.title + "”.", "success");
  } catch (error) {
    fail("create-notice", error);
    refresh().catch(() => {});
  } finally { createButton.disabled = fileInput.disabled = false; }
};

/* Meeting actions */
async function removeMeeting(id) {
  if (!confirm("Xóa vĩnh viễn bản ghi, bản chép và các đầu việc?")) return;
  try {
    await request("/api/meetings/" + id, {method: "DELETE"});
    threads.delete(id);
    if (id === current?.id) location.hash = "new";
    shownJobs = "";
    await refresh();
    notify("library-notice", "Đã xóa.", "success");
  } catch (error) { fail(id === current?.id ? "notice" : "library-notice", error); }
}
el("delete").onclick = () => { el("menu").open = false; removeMeeting(current.id); };
el("download").onclick = () => {
  el("menu").open = false;
  const lines = current.segments.map(s => `[${clock(s.start)}] ${s.speaker ? s.speaker + ": " : ""}${s.text}`);
  const url = URL.createObjectURL(new Blob([current.title + "\n\n" + lines.join("\n") + "\n"], {type: "text/plain;charset=utf-8"}));
  const link = node("a");
  link.href = url;
  link.download = current.title.replace(/[\\/:*?"<>|]/g, "-") + ".txt";
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
};
document.addEventListener("click", event => { if (!el("menu").contains(event.target)) el("menu").open = false; });
el("menu").onkeydown = event => {
  if (event.key !== "Escape") return;
  el("menu").open = false;
  el("menu").querySelector("summary").focus();
};

refresh().catch(error => fail("library-notice", error));
route();
