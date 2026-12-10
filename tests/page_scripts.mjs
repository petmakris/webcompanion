// What the page tests share: the stand-in DOM, with a daemon and an event stream a test plays by hand.
import { pathToFileURL } from "node:url";
import { readFileSync } from "node:fs";
import vm from "node:vm";

export const shim = await import(pathToFileURL(process.env.WC_SHIM));
export const { settle, advance, setBody, document, ShimEvent } = shim;

const kept = new Map();
export const storage = { getItem: (k) => (kept.has(k) ? kept.get(k) : null), setItem: (k, v) => kept.set(k, String(v)), removeItem: (k) => kept.delete(k) };
// every stream the page opened; a test plays the daemon's frames and the browser's errors into one
export const streams = [];
class Stream {
  constructor(url) { this.url = url; this.readyState = 0; this.on = {}; streams.push(this); }
  addEventListener(name, fn) { (this.on[name] ||= []).push(fn); }
  send(name, data = {}) { this.readyState = 1; for (const fn of this.on[name] || []) fn({ data: JSON.stringify(data) }); }
  fail(readyState = 0) { this.readyState = readyState; this.onerror?.({}); }
  close() { this.readyState = 2; }
}
// path -> what the daemon answers: a value, or a function of (path, options)
export const daemon = {};
export const asked = [];
async function fetch(url, opts = {}) {
  const path = String(url).replace(/^.*\/s\/x\//, "");
  asked.push({ path, opts });
  let a = daemon[path];
  if (typeof a === "function") a = await a(path, opts);
  if (a === undefined) throw new TypeError("no answer");
  if (typeof a === "number") return { ok: false, status: a, json: async () => ({}), text: async () => "" };
  return { ok: true, status: 200, json: async () => JSON.parse(JSON.stringify(a)) };
}
export function open({ path = "/s/x/", hash = "" } = {}) {
  shim.install();
  const set = (k, v) => Object.defineProperty(globalThis, k, { value: v, configurable: true, writable: true });
  set("location", { pathname: path, hash, search: "", host: "example.org", reload() {} });
  set("sessionStorage", storage);
  set("history", { replaceState(s, t, url) { location.hash = (/#.*/.exec(url) || [""])[0]; } });
  set("Element", shim.Element);
  set("EventSource", Stream);
  set("fetch", fetch);
  globalThis.console.warn = () => {};
  Date.now = () => now;
}
let now = 1_700_000_000_000;
// time passes: the timers and the clock the page reads move together
export async function pass(ms, step = 1000) { for (let at = 0; at < ms; at += step) { now += step; await advance(step); await settle(); } }
export const run = (file) => vm.runInThisContext(readFileSync(file, "utf8"), file);
export const inline = (file) => /<script>([\s\S]*?)<\/script>/.exec(readFileSync(file, "utf8"))[1];
export const done = (out) => { process.stdout.write(JSON.stringify(out)); process.exit(0); };
