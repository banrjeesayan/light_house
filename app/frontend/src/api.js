async function request(path, options = {}) {
  const headers = { ...options.headers };
  if (options.body) headers["Content-Type"] = "application/json";
  const response = await fetch(path, { ...options, headers });
  if (!response.ok) {
    const failure = await response.json().catch(() => ({}));
    const error = new Error(typeof failure.detail === "string" ? failure.detail : `Request failed (${response.status}).`);
    error.status = response.status;
    throw error;
  }
  return response;
}

export async function api(path, options = {}) {
  try {
    return await (await request(path, { cache: "no-store", ...options })).json();
  } catch (error) {
    if (error.name !== "TypeError" || (options.method ?? "GET") !== "GET" || options.signal?.aborted) throw error;
    await new Promise(resolve => setTimeout(resolve, 150));
    return (await request(path, { cache: "no-store", ...options })).json();
  }
}

export function bodyRequest(body, method = "POST") {
  return { method, body: JSON.stringify(body) };
}

export function actionKey() {
  return crypto.randomUUID?.() ?? `action-${Date.now()}-${Math.random().toString(36).slice(2)}`;
}

export async function* streamEvents(path, body, signal) {
  const response = await request(path, { ...bodyRequest(body), signal });
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += value;
      const blocks = buffer.split("\n\n");
      buffer = blocks.pop();
      for (const block of blocks) {
        const [event, line] = block.split("\n");
        if (event?.startsWith("event: ") && line?.startsWith("data: ")) {
          yield [event.slice(7), JSON.parse(line.slice(6))];
        }
      }
    }
  } finally {
    reader.releaseLock();
  }
}

const numeric = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 2 });
const money = new Intl.NumberFormat("en-IN", {
  style: "currency", currency: "INR", maximumFractionDigits: 2,
});

export const number = value => numeric.format(value);
export const calendarDate = (stamp, options = { day: "numeric", month: "short", year: "numeric" }) =>
  new Date(`${stamp}T12:00:00Z`).toLocaleDateString("en-IN", { ...options, timeZone: "UTC" });

export function periodText(period) {
  if (!period) return "";
  const [first, last] = period.split(" to ");
  return last ? `${calendarDate(first, { day: "numeric", month: "short" })} – ${calendarDate(last)}` : calendarDate(first);
}

export function display(value, metric, unit) {
  if (value == null) return "—";
  if (unit === "currency" || (!unit && ["sales", "basket"].includes(metric))) return money.format(value);
  if (unit === "percent" || (!unit && ["margin", "discounts"].includes(metric))) return `${number(value)}%`;
  return number(value);
}
