export async function request(path, options) {
  const response = await fetch(path, options);
  if (!response.ok) {
    const problem = await response.json().catch(() => ({}));
    throw new Error(problem.error || `Lỗi máy chủ (${response.status})`);
  }
  return response.json();
}

export async function waitJob(id, notify, hint = "") {
  while (true) {
    const job = await request("/api/jobs/" + id);
    if (job.status === "ready") return job;
    if (["failed", "interrupted"].includes(job.status)) {
      throw new Error((job.error || "Tác vụ bị gián đoạn.") + hint);
    }
    notify(job.duration ? `Đã chép ${Math.floor(job.processed / 60)} phút · ${Math.floor(100 * job.processed / job.duration)}%` : "Đang chờ hoặc chuẩn hóa bản ghi…");
    await new Promise(resolve => setTimeout(resolve, 1300));
  }
}
export const json = (method, body) => ({method, headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)});
export const patchSegment = (id, sid, changes) => request(`/api/meetings/${id}/segments/${sid}`, json("PATCH", changes));
