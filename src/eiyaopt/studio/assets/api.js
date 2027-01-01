import { said, t } from "./i18n.js";

let token = "";
let askToken = null;
let desktop = false; // the packaged app offers native dialogs through the local API
export const isDesktop = () => desktop;

export function readFragment() {
  // The fragment never reaches a server or a log. Remove it once it has been read.
  const fragment = new URLSearchParams(location.hash.slice(1));
  if (fragment.has("token")) sessionStorage.setItem("eiyaopt-token", fragment.get("token"));
  if (fragment.has("desktop")) sessionStorage.setItem("eiyaopt-desktop", "1");
  token = sessionStorage.getItem("eiyaopt-token") || "";
  desktop = Boolean(sessionStorage.getItem("eiyaopt-desktop"));
  if (location.hash.length > 1 && (fragment.has("token") || fragment.has("model"))) {
    history.replaceState(null, "", location.pathname);
  }
  return fragment.get("model");
}
export const onTokenNeeded = handler => { askToken = handler; };
export function setToken(value) {
  token = value.trim();
  sessionStorage.setItem("eiyaopt-token", token);
}

async function send(path, body, options = {}) {
  const headers = { "Content-Type": "application/json" };
  if (token) headers.Authorization = `Bearer ${token}`;
  let response;
  try {
    response = await fetch(path, {
      method: body === undefined ? "GET" : "POST", headers,
      body: body === undefined ? undefined : JSON.stringify(body), ...options,
    });
  } catch (error) {
    if (error.name === "AbortError") throw error;
    throw new Error(t("offline"));
  }
  if (response.status === 401 && askToken && await askToken()) return send(path, body, options);
  if (!response.ok) {
    if (response.status === 503) throw new Error(t("crowded"));
    const detail = await response.json().catch(() => ({}));
    const error = new Error(typeof detail.detail === "string" ? said(detail.detail) : response.statusText);
    error.status = response.status;
    throw error;
  }
  return response;
}
export const call = async (path, body, options) => (await send(path, body, options)).json();

// Read server-sent events from a POST response. Returns the final result.
export async function stream(path, body, signal, onevent) {
  const response = await send(path, body, { signal });
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) throw new Error(t("offline"));
    buffer += value;
    const parts = buffer.split("\n\n");
    buffer = parts.pop();
    for (const part of parts) {
      const { type, data } = JSON.parse(part.replace(/^data: /, ""));
      if (type === "result") return data;
      if (type === "error") throw new Error(said(data));
      onevent(type, data);
    }
  }
}
export const solve = (job, { signal, onjob, onprogress, onview }) => stream("/api/solve/stream", job, signal,
  (type, data) => ({ job: () => onjob?.(data.id), progress: () => onprogress?.(data), view: () => onview?.(data) })[type]?.());

export async function save(name, content, type = "text/plain", base64 = false) {
  if (desktop) return (await call("/api/desktop/save", { name, content, base64 })).saved;
  const data = base64 ? Uint8Array.from(atob(content), c => c.charCodeAt(0)) : content;
  const url = URL.createObjectURL(new Blob([data], { type: base64 ? type : `${type};charset=utf-8` }));
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 10000);
  return true;
}

// A page of another site, in the browser of the person.
export function visit(url) {
  if (desktop) return call("/api/desktop/open", { url });
  open(url, "_blank", "noopener");
  return undefined;
}

export async function copy(text) {
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    const area = document.createElement("textarea");
    area.value = text;
    (document.querySelector("dialog[open]") || document.body).append(area);
    area.select();
    document.execCommand("copy");
    area.remove();
  }
}
