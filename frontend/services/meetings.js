import { waitJob } from "./jobs.js";
const base = "/api/meetings";

async function request(path, options) {
  const response = await fetch(base + path, options);
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(body.error || `Lỗi máy chủ (${response.status})`);
  }
  return response.json();
}

export const list = () => request("");
export const get = id => request("/" + encodeURIComponent(id));
export async function create(title, speakers, file, notify) {
  const job = await request("?" + new URLSearchParams({title, speakers}), {
    method: "POST", headers: {Prefer:"respond-async", "x-file-extension": file.name.slice(file.name.lastIndexOf(".")).toLowerCase()}, body: file
  });
  await waitJob(job.id, notify);
  return get(job.id);
}
function json(method, data) {
  return {method, headers: {"Content-Type":"application/json"}, body:JSON.stringify(data)};
}
export const ask = (id, question) => request(`/${id}/chat`, json("POST", {question}));
export const update = (id, segment, done) => request(`/${id}/tasks/${segment}`, json("PATCH", {done}));
