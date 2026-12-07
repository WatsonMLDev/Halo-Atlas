/**
 * Zero-dependency PebbleKit JS Companion host for Halo-Atlas.
 * Speaks standard Pebble Protocol (0x0030 AppMessage, 0x0034 AppRunState)
 * over an inherited socket FD (--proto-fd).
 */

import { spawn } from "node:child_process";
import crypto from "node:crypto";
import fs from "node:fs";
import http from "node:http";
import net from "node:net";
import path from "node:path";
import readline from "node:readline";
import vm from "node:vm";

const EP_APP_MESSAGE = 0x0030;
const EP_APP_RUN_STATE = 0x0034;

const APP_MSG_PUSH = 0x01;
const APP_MSG_ACK = 0xff;
const APP_MSG_NACK = 0x7f;

const RUN_STATE_START = 0x01;
const RUN_STATE_STOP = 0x02;

const TUPLE_BYTE_ARRAY = 0;
const TUPLE_CSTRING = 1;
const TUPLE_UINT = 2;
const TUPLE_INT = 3;

const DEFAULT_LAT = 37.7749;
const DEFAULT_LON = -122.4194;

function parseArgs(argv) {
  const out = {};
  for (let i = 0; i < argv.length; i++) {
    const arg = argv[i];
    if (arg === "--proto-fd" && i + 1 < argv.length) {
      out.protoFd = Number(argv[++i]);
    } else if (arg === "--js" && i + 1 < argv.length) {
      out.jsPath = argv[++i];
    } else if (arg === "--meta" && i + 1 < argv.length) {
      out.metaPath = argv[++i];
    }
  }
  return out;
}

function uuidStringToBytes(uuidStr) {
  if (!uuidStr || typeof uuidStr !== "string") {
    return Buffer.alloc(16, 0);
  }
  const hex = uuidStr.replace(/-/g, "").trim();
  if (hex.length !== 32 || !/^[0-9a-fA-F]+$/.test(hex)) {
    return Buffer.alloc(16, 0);
  }
  return Buffer.from(hex, "hex");
}

function packProtoFrame(endpoint, payload) {
  const frame = Buffer.allocUnsafe(4 + payload.length);
  frame.writeUInt16BE(payload.length, 0);
  frame.writeUInt16BE(endpoint, 2);
  payload.copy(frame, 4);
  return frame;
}

function encodeDictionary(obj, appKeys) {
  const entries = [];
  for (const [rawKey, rawVal] of Object.entries(obj || {})) {
    if (rawVal === null || rawVal === undefined) {
      continue;
    }
    let keyId;
    if (Object.prototype.hasOwnProperty.call(appKeys, rawKey)) {
      keyId = appKeys[rawKey];
    } else if (/^\d+$/.test(rawKey)) {
      keyId = Number(rawKey);
    } else {
      continue;
    }
    if (!Number.isInteger(keyId) || keyId < 0 || keyId > 0xffffffff) {
      continue;
    }

    let ttype;
    let valBuf;
    if (typeof rawVal === "string") {
      ttype = TUPLE_CSTRING;
      const utf8 = Buffer.from(rawVal, "utf8");
      valBuf = Buffer.allocUnsafe(utf8.length + 1);
      utf8.copy(valBuf, 0);
      valBuf[utf8.length] = 0;
    } else if (typeof rawVal === "boolean") {
      ttype = TUPLE_INT;
      valBuf = Buffer.allocUnsafe(4);
      valBuf.writeInt32LE(rawVal ? 1 : 0, 0);
    } else if (typeof rawVal === "number") {
      const n = Math.trunc(rawVal);
      if (n >= 0x80000000 && n <= 0xffffffff) {
        ttype = TUPLE_UINT;
        valBuf = Buffer.allocUnsafe(4);
        valBuf.writeUInt32LE(n >>> 0, 0);
      } else {
        ttype = TUPLE_INT;
        valBuf = Buffer.allocUnsafe(4);
        valBuf.writeInt32LE(n | 0, 0);
      }
    } else if (rawVal instanceof Uint8Array || Buffer.isBuffer(rawVal)) {
      ttype = TUPLE_BYTE_ARRAY;
      valBuf = Buffer.from(rawVal);
    } else if (Array.isArray(rawVal)) {
      ttype = TUPLE_BYTE_ARRAY;
      valBuf = Buffer.from(rawVal.map((b) => Number(b) & 0xff));
    } else {
      continue;
    }

    entries.push({ keyId, ttype, valBuf });
    if (entries.length >= 255) {
      break;
    }
  }

  let total = 1;
  for (const e of entries) {
    total += 7 + e.valBuf.length;
  }
  const out = Buffer.allocUnsafe(total);
  out[0] = entries.length;
  let off = 1;
  for (const e of entries) {
    out.writeUInt32LE(e.keyId >>> 0, off);
    out[off + 4] = e.ttype;
    out.writeUInt16LE(e.valBuf.length, off + 5);
    e.valBuf.copy(out, off + 7);
    off += 7 + e.valBuf.length;
  }
  return out;
}

function decodeDictionary(buf, reverseKeys) {
  if (!buf || buf.length < 1) {
    return null;
  }
  const count = buf[0];
  let off = 1;
  const payload = {};
  for (let i = 0; i < count; i++) {
    if (off + 7 > buf.length) {
      return null;
    }
    const key = buf.readUInt32LE(off);
    const ttype = buf[off + 4];
    const length = buf.readUInt16LE(off + 5);
    off += 7;
    if (off + length > buf.length) {
      return null;
    }
    const slice = buf.subarray(off, off + length);
    off += length;

    let value;
    if (ttype === TUPLE_CSTRING) {
      let end = slice.indexOf(0);
      if (end < 0) end = slice.length;
      value = slice.subarray(0, end).toString("utf8");
    } else if (ttype === TUPLE_UINT) {
      if (length === 1) value = slice.readUInt8(0);
      else if (length === 2) value = slice.readUInt16LE(0);
      else if (length === 4) value = slice.readUInt32LE(0);
      else value = 0;
    } else if (ttype === TUPLE_INT) {
      if (length === 1) value = slice.readInt8(0);
      else if (length === 2) value = slice.readInt16LE(0);
      else if (length === 4) value = slice.readInt32LE(0);
      else value = 0;
    } else if (ttype === TUPLE_BYTE_ARRAY) {
      value = Array.from(slice);
    } else {
      value = Array.from(slice);
    }

    const keyName = reverseKeys.get(key);
    if (keyName !== undefined) {
      payload[keyName] = value;
    }
    payload[String(key)] = value;
  }
  return payload;
}

function createLocalStorage(storagePath, preseedConfig) {
  const store = new Map();
  if (storagePath && fs.existsSync(storagePath)) {
    try {
      const parsed = JSON.parse(fs.readFileSync(storagePath, "utf8"));
      if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) {
        for (const [k, v] of Object.entries(parsed)) {
          store.set(String(k), String(v));
        }
      }
    } catch {
      // Ignore corrupt storage file and start fresh.
    }
  }

  const flush = () => {
    if (!storagePath) return;
    try {
      fs.mkdirSync(path.dirname(storagePath), { recursive: true });
      const obj = {};
      for (const [k, v] of store.entries()) {
        obj[k] = v;
      }
      const tmp = `${storagePath}.tmp.${process.pid}`;
      fs.writeFileSync(tmp, JSON.stringify(obj, null, 2), "utf8");
      fs.renameSync(tmp, storagePath);
    } catch {
      // Ignore write failures on shutdown.
    }
  };

  if (preseedConfig && typeof preseedConfig === "string") {
    try {
      const parsed = JSON.parse(preseedConfig);
      if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) {
        for (const [k, v] of Object.entries(parsed)) {
          store.set(String(k), typeof v === "string" ? v : JSON.stringify(v));
        }
        flush();
      }
    } catch {
      // Non-JSON config string still delivered to webviewclosed.
    }
  }

  const api = {
    get length() {
      return store.size;
    },
    key(index) {
      const keys = Array.from(store.keys());
      return index >= 0 && index < keys.length ? keys[index] : null;
    },
    getItem(key) {
      const k = String(key);
      return store.has(k) ? store.get(k) : null;
    },
    setItem(key, value) {
      store.set(String(key), String(value));
      flush();
    },
    removeItem(key) {
      store.delete(String(key));
      flush();
    },
    clear() {
      store.clear();
      flush();
    },
  };

  const proxy = new Proxy(api, {
    get(target, prop, receiver) {
      if (typeof prop === "string" && !(prop in target)) {
        return store.has(prop) ? store.get(prop) : undefined;
      }
      return Reflect.get(target, prop, receiver);
    },
    set(target, prop, value) {
      if (typeof prop === "string" && !(prop in target)) {
        store.set(prop, String(value));
        flush();
        return true;
      }
      return Reflect.set(target, prop, value);
    },
    deleteProperty(target, prop) {
      if (typeof prop === "string" && !(prop in target)) {
        store.delete(prop);
        flush();
        return true;
      }
      return Reflect.deleteProperty(target, prop);
    },
    ownKeys() {
      return Array.from(store.keys());
    },
    getOwnPropertyDescriptor(target, prop) {
      if (typeof prop === "string" && store.has(prop)) {
        return {
          enumerable: true,
          configurable: true,
          value: store.get(prop),
        };
      }
      return Reflect.getOwnPropertyDescriptor(target, prop);
    },
  });

  return { localStorage: proxy, flush };
}

class PebbleXMLHttpRequest {
  static UNSENT = 0;
  static OPENED = 1;
  static HEADERS_RECEIVED = 2;
  static LOADING = 3;
  static DONE = 4;

  constructor() {
    this.UNSENT = 0;
    this.OPENED = 1;
    this.HEADERS_RECEIVED = 2;
    this.LOADING = 3;
    this.DONE = 4;

    this.readyState = 0;
    this.status = 0;
    this.statusText = "";
    this.responseText = "";
    this.response = "";
    this.responseType = "";
    this.responseURL = "";
    this.timeout = 0;

    this.onreadystatechange = null;
    this.onload = null;
    this.onerror = null;
    this.ontimeout = null;
    this.onabort = null;

    this._method = "GET";
    this._url = "";
    this._headers = new Map();
    this._respHeaders = new Map();
    this._listeners = new Map();
    this._controller = null;
  }

  addEventListener(type, fn) {
    if (typeof fn !== "function") return;
    if (!this._listeners.has(type)) this._listeners.set(type, new Set());
    this._listeners.get(type).add(fn);
  }

  removeEventListener(type, fn) {
    const set = this._listeners.get(type);
    if (set) set.delete(fn);
  }

  _emit(type, evt = { type, target: this }) {
    const handler = this[`on${type}`];
    if (typeof handler === "function") {
      try {
        handler.call(this, evt);
      } catch (err) {
        console.error("[pebblekit-js] XHR handler error:", err);
      }
    }
    const set = this._listeners.get(type);
    if (set) {
      for (const fn of Array.from(set)) {
        try {
          fn.call(this, evt);
        } catch (err) {
          console.error("[pebblekit-js] XHR listener error:", err);
        }
      }
    }
  }

  open(method, url) {
    this._method = String(method || "GET").toUpperCase();
    this._url = String(url);
    this.readyState = 1;
    this._emit("readystatechange");
  }

  setRequestHeader(name, value) {
    this._headers.set(String(name), String(value));
  }

  overrideMimeType() {}

  getResponseHeader(name) {
    return this._respHeaders.get(String(name).toLowerCase()) ?? null;
  }

  getAllResponseHeaders() {
    let out = "";
    for (const [k, v] of this._respHeaders.entries()) {
      out += `${k}: ${v}\r\n`;
    }
    return out;
  }

  abort() {
    if (this._controller) {
      this._controller.abort();
      this._controller = null;
    }
  }

  send(body = null) {
    const controller = new AbortController();
    this._controller = controller;
    let timedOut = false;
    let timer = null;
    if (this.timeout > 0) {
      timer = setTimeout(() => {
        timedOut = true;
        controller.abort();
        this.readyState = 4;
        this._emit("readystatechange");
        this._emit("timeout");
      }, this.timeout);
    }

    const headers = {};
    for (const [k, v] of this._headers.entries()) {
      headers[k] = v;
    }
    const init = {
      method: this._method,
      headers,
      signal: controller.signal,
    };
    if (body !== null && body !== undefined && this._method !== "GET" && this._method !== "HEAD") {
      init.body = body;
    }

    fetch(this._url, init)
      .then(async (resp) => {
        if (timer) clearTimeout(timer);
        if (timedOut) return;
        this.status = resp.status;
        this.statusText = resp.statusText;
        this.responseURL = resp.url || this._url;
        this._respHeaders.clear();
        resp.headers.forEach((val, key) => {
          this._respHeaders.set(key.toLowerCase(), val);
        });
        this.readyState = 2;
        this._emit("readystatechange");
        this.readyState = 3;
        this._emit("readystatechange");

        if (this.responseType === "arraybuffer") {
          const ab = await resp.arrayBuffer();
          this.response = ab;
          this.responseText = "";
        } else {
          const text = await resp.text();
          this.responseText = text;
          if (this.responseType === "json") {
            try {
              this.response = JSON.parse(text);
            } catch {
              this.response = null;
            }
          } else {
            this.response = text;
          }
        }
        this.readyState = 4;
        this._emit("readystatechange");
        this._emit("load");
      })
      .catch((err) => {
        if (timer) clearTimeout(timer);
        if (timedOut) return;
        if (err && err.name === "AbortError") {
          this.readyState = 4;
          this._emit("readystatechange");
          this._emit("abort");
          return;
        }
        this.readyState = 4;
        this._emit("readystatechange");
        this._emit("error");
      });
  }
}

function decodeDataHtmlUri(rawUrl) {
  if (!rawUrl.startsWith("data:")) {
    return null;
  }
  const hashIdx = rawUrl.indexOf("#");
  const withoutHash = hashIdx >= 0 ? rawUrl.slice(0, hashIdx) : rawUrl;
  const hash = hashIdx >= 0 ? rawUrl.slice(hashIdx) : "";
  const commaIdx = withoutHash.indexOf(",");
  if (commaIdx < 0) {
    return null;
  }
  const header = withoutHash.slice(5, commaIdx).toLowerCase();
  if (!header.startsWith("text/html")) {
    return null;
  }
  const body = withoutHash.slice(commaIdx + 1);
  let html;
  try {
    html = header.includes(";base64")
      ? Buffer.from(body, "base64").toString("utf8")
      : decodeURIComponent(body);
  } catch {
    html = body;
  }
  return { html, hash };
}

function appendReturnTo(rawUrl, callbackUrl) {
  const hashIdx = rawUrl.indexOf("#");
  const base = hashIdx >= 0 ? rawUrl.slice(0, hashIdx) : rawUrl;
  const hash = hashIdx >= 0 ? rawUrl.slice(hashIdx) : "";
  const sep = base.includes("?") ? "&" : "?";
  return `${base}${sep}return_to=${encodeURIComponent(callbackUrl)}${hash}`;
}

function openSystemBrowser(url) {
  let cmd;
  let args;
  if (process.platform === "darwin") {
    cmd = "open";
    args = [url];
  } else if (process.platform === "win32") {
    cmd = "cmd";
    args = ["/c", "start", "", url];
  } else {
    cmd = "xdg-open";
    args = [url];
  }
  try {
    const child = spawn(cmd, args, { detached: true, stdio: "ignore" });
    child.unref();
  } catch {
    // Best-effort browser open.
  }
}

function main() {
  const args = parseArgs(process.argv.slice(2));
  if (!Number.isInteger(args.protoFd) || !args.jsPath || !args.metaPath) {
    console.error("usage: pebblekit_js.mjs --proto-fd <fd> --js <path> --meta <json>");
    process.exit(2);
  }

  const meta = JSON.parse(fs.readFileSync(args.metaPath, "utf8"));
  const jsSource = fs.readFileSync(args.jsPath, "utf8");
  const appKeys = meta.appKeys && typeof meta.appKeys === "object" ? meta.appKeys : {};
  const reverseKeys = new Map();
  for (const [name, id] of Object.entries(appKeys)) {
    if (Number.isInteger(id)) {
      reverseKeys.set(id, name);
    }
  }

  let appUuidBytes = uuidStringToBytes(meta.uuid);
  const uuidSeed = meta.uuid || "00000000-0000-0000-0000-000000000000";
  const accountToken = crypto
    .createHash("sha256")
    .update(`halo-atlas-account:${uuidSeed}`)
    .digest("hex")
    .slice(0, 32);
  const watchToken = crypto
    .createHash("sha256")
    .update(`halo-atlas-watch:${uuidSeed}`)
    .digest("hex")
    .slice(0, 32);

  const { localStorage, flush: flushStorage } = createLocalStorage(
    meta.storagePath || null,
    meta.config || null,
  );

  const listeners = new Map();
  function emitPebbleEvent(type, evt) {
    const set = listeners.get(type);
    if (!set) return;
    for (const fn of Array.from(set)) {
      try {
        fn(evt);
      } catch (err) {
        console.error(`[pebblekit-js] error in '${type}' listener:`, err);
      }
    }
  }

  const sock = new net.Socket({
    fd: args.protoFd,
    readable: true,
    writable: true,
  });

  let nextTxId = 1;
  const outboundQueue = [];
  let inflight = null;

  function finishInflight(isAck, errMessage = "NACK") {
    if (!inflight) return;
    clearTimeout(inflight.timer);
    const cur = inflight;
    inflight = null;
    const cb = isAck ? cur.ack : cur.nack;
    if (typeof cb === "function") {
      try {
        if (isAck) {
          cb({ data: { transactionId: cur.txId } });
        } else {
          cb({ data: { transactionId: cur.txId }, error: { message: errMessage } });
        }
      } catch (err) {
        console.error(`[pebblekit-js] ${isAck ? "ack" : "nack"} callback error:`, err);
      }
    }
    pumpOutbound();
  }

  function pumpOutbound() {
    if (inflight !== null || outboundQueue.length === 0) {
      return;
    }
    const item = outboundQueue.shift();
    const payload = Buffer.allocUnsafe(18 + item.dictBuf.length);
    payload[0] = APP_MSG_PUSH;
    payload[1] = item.txId;
    appUuidBytes.copy(payload, 2);
    item.dictBuf.copy(payload, 18);

    inflight = {
      ...item,
      timer: setTimeout(() => {
        if (inflight && inflight.txId === item.txId) {
          finishInflight(false, "timeout");
        }
      }, 5000),
    };

    try {
      sock.write(packProtoFrame(EP_APP_MESSAGE, payload));
    } catch {
      finishInflight(false, "write failed");
    }
  }

  let activeConfigServer = null;
  function closeActiveConfigServer(reason = "unspecified") {
    if (activeConfigServer) {
      const addr = activeConfigServer.address();
      const port = typeof addr === "object" && addr ? addr.port : "?";
      console.error(`[DEBUG-cfg] closing config server on port ${port} (reason=${reason})`);
      try {
        activeConfigServer.close();
      } catch {
        // Ignore close error.
      }
      activeConfigServer = null;
    }
  }

  function shutdown(endSocket = false, reason = "unspecified") {
    console.error(`[DEBUG-cfg] companion shutdown (reason=${reason})`);
    flushStorage();
    closeActiveConfigServer(`shutdown:${reason}`);
    if (endSocket) {
      sock.end();
    }
    process.exit(0);
  }

  const Pebble = {
    addEventListener(type, fn) {
      if (typeof fn !== "function") return;
      if (!listeners.has(type)) listeners.set(type, new Set());
      listeners.get(type).add(fn);
    },
    removeEventListener(type, fn) {
      const set = listeners.get(type);
      if (set) set.delete(fn);
    },
    sendAppMessage(dict, ack, nack) {
      const txId = nextTxId & 0xff;
      nextTxId = (nextTxId + 1) & 0xff;
      const dictBuf = encodeDictionary(dict, appKeys);
      outboundQueue.push({ txId, dictBuf, ack, nack });
      pumpOutbound();
      return txId;
    },
    getAccountToken() {
      return accountToken;
    },
    getWatchToken() {
      return watchToken;
    },
    getActiveWatchInfo() {
      const platform = meta.platform || "chalk";
      return {
        platform,
        model: `qemu_platform_${platform}`,
        language: "en_US",
        firmware: { major: 4, minor: 3, patch: 0, suffix: "" },
      };
    },
    openURL(url) {
      closeActiveConfigServer("openURL");
      const rawUrl = String(url);
      const dataPage = decodeDataHtmlUri(rawUrl);
      let callbackUrl = "";
      const server = http.createServer((req, res) => {
        const reqUrl = new URL(req.url || "/", "http://127.0.0.1");
        console.error(`[DEBUG-cfg] HTTP ${req.method} ${req.url}`);
        if (req.method === "GET" && reqUrl.pathname === "/config" && dataPage !== null) {
          const renderedHtml = dataPage.html.replaceAll("pebblejs://close#", callbackUrl);
          res.writeHead(200, { "Content-Type": "text/html; charset=utf-8" });
          res.end(renderedHtml);
          return;
        }
        if (req.method === "POST" && (reqUrl.pathname === "/submit" || reqUrl.pathname === "/close")) {
          const chunks = [];
          req.on("data", (c) => chunks.push(c));
          req.on("end", () => {
            const response = Buffer.concat(chunks).toString("utf8");
            res.writeHead(200, { "Content-Type": "text/plain; charset=utf-8" });
            res.end("Configuration saved. You can close this tab.");
            closeActiveConfigServer(`POST ${reqUrl.pathname}`);
            emitPebbleEvent("webviewclosed", { type: "webviewclosed", response });
          });
          return;
        }
        if (req.method === "GET" && (reqUrl.pathname === "/close" || reqUrl.pathname.startsWith("/close/"))) {
          const direct =
            reqUrl.searchParams.get("response") ??
            (reqUrl.pathname.startsWith("/close/")
              ? reqUrl.pathname.slice("/close/".length)
              : null);
          if (direct !== null) {
            res.writeHead(200, { "Content-Type": "text/plain; charset=utf-8" });
            res.end("Configuration saved. You can close this tab.");
            closeActiveConfigServer(`GET ${reqUrl.pathname} (direct)`);
            emitPebbleEvent("webviewclosed", { type: "webviewclosed", response: direct });
            return;
          }
          res.writeHead(200, { "Content-Type": "text/html; charset=utf-8" });
          res.end(
            `<!doctype html><html><body><p id="s">Saving configuration...</p><script>
const hash = window.location.hash ? window.location.hash.slice(1) : "";
fetch("/submit", { method: "POST", body: hash }).then(() => {
  document.getElementById("s").textContent = "Configuration saved. You can close this tab.";
});
</script></body></html>`,
          );
          return;
        }
        res.writeHead(404);
        res.end("Not found");
      });

      activeConfigServer = server;
      server.listen(0, "127.0.0.1", () => {
        const addr = server.address();
        const port = typeof addr === "object" && addr ? addr.port : 0;
        callbackUrl = `http://127.0.0.1:${port}/close#`;
        const targetUrl =
          dataPage !== null
            ? `http://127.0.0.1:${port}/config?return_to=${encodeURIComponent(callbackUrl)}${dataPage.hash}`
            : appendReturnTo(rawUrl, callbackUrl);
        process.stdout.write(`HALO_ATLAS_OPEN_URL:${targetUrl}\n`);
        if (!meta.noBrowser && !process.env.HALO_ATLAS_NO_BROWSER) {
          openSystemBrowser(targetUrl);
        }
      });
    },
  };

  const lat = typeof meta.lat === "number" ? meta.lat : DEFAULT_LAT;
  const lon = typeof meta.lon === "number" ? meta.lon : DEFAULT_LON;
  let nextWatchId = 1;
  const makePosition = () => ({
    coords: {
      latitude: lat,
      longitude: lon,
      accuracy: 10,
      altitude: null,
      altitudeAccuracy: null,
      heading: null,
      speed: null,
    },
    timestamp: Date.now(),
  });

  const navigatorObj = {
    userAgent: "Halo-Atlas-PebbleKit-JS/1.0",
    language: "en-US",
    geolocation: {
      getCurrentPosition(success) {
        if (typeof success === "function") {
          setTimeout(() => success(makePosition()), 0);
        }
      },
      watchPosition(success) {
        const id = nextWatchId++;
        if (typeof success === "function") {
          setTimeout(() => success(makePosition()), 0);
        }
        return id;
      },
      clearWatch() {},
    },
  };

  const sandbox = {
    Pebble,
    localStorage,
    navigator: navigatorObj,
    XMLHttpRequest: PebbleXMLHttpRequest,
    fetch: globalThis.fetch,
    Headers: globalThis.Headers,
    Request: globalThis.Request,
    Response: globalThis.Response,
    URL: globalThis.URL,
    URLSearchParams: globalThis.URLSearchParams,
    TextEncoder: globalThis.TextEncoder,
    TextDecoder: globalThis.TextDecoder,
    AbortController: globalThis.AbortController,
    atob: globalThis.atob,
    btoa: globalThis.btoa,
    console,
    setTimeout,
    clearTimeout,
    setInterval,
    clearInterval,
  };
  sandbox.window = sandbox;
  sandbox.self = sandbox;
  sandbox.globalThis = sandbox;

  const ctx = vm.createContext(sandbox);
  try {
    vm.runInContext(jsSource, ctx, { filename: "pebble-js-app.js" });
  } catch (err) {
    console.error("[pebblekit-js] error loading pebble-js-app.js:", err);
  }

  let readyFired = false;
  let rxBuf = Buffer.alloc(0);

  function handleFrame(endpoint, payload) {
    if (endpoint === EP_APP_RUN_STATE) {
      if (payload.length >= 1) {
        const cmd = payload[0];
        if (cmd === RUN_STATE_START) {
          if (payload.length >= 17) {
            appUuidBytes = Buffer.from(payload.subarray(1, 17));
          }
          if (!readyFired) {
            readyFired = true;
            emitPebbleEvent("ready", { type: "ready", ready: true });
            if (meta.config !== null && meta.config !== undefined) {
              emitPebbleEvent("webviewclosed", {
                type: "webviewclosed",
                response: encodeURIComponent(String(meta.config)),
              });
            }
            if (meta.configure) {
              emitPebbleEvent("showConfiguration", { type: "showConfiguration" });
            }
          }
        } else if (cmd === RUN_STATE_STOP) {
          shutdown(true, "RUN_STATE_STOP");
        }
      }
      return;
    }

    if (endpoint === EP_APP_MESSAGE && payload.length >= 2) {
      const cmd = payload[0];
      const txId = payload[1];
      if (cmd === APP_MSG_ACK) {
        if (inflight && inflight.txId === txId) {
          finishInflight(true);
        }
      } else if (cmd === APP_MSG_NACK) {
        if (inflight && inflight.txId === txId) {
          finishInflight(false, "NACK");
        }
      } else if (cmd === APP_MSG_PUSH) {
        if (payload.length < 18) {
          sock.write(packProtoFrame(EP_APP_MESSAGE, Buffer.from([APP_MSG_NACK, txId])));
          return;
        }
        const dictBuf = payload.subarray(18);
        const decoded = decodeDictionary(dictBuf, reverseKeys);
        if (decoded === null) {
          sock.write(packProtoFrame(EP_APP_MESSAGE, Buffer.from([APP_MSG_NACK, txId])));
          return;
        }
        sock.write(packProtoFrame(EP_APP_MESSAGE, Buffer.from([APP_MSG_ACK, txId])));
        emitPebbleEvent("appmessage", { type: "appmessage", payload: decoded });
      }
    }
  }

  sock.on("data", (chunk) => {
    rxBuf = rxBuf.length === 0 ? chunk : Buffer.concat([rxBuf, chunk]);
    while (rxBuf.length >= 4) {
      const payloadLen = rxBuf.readUInt16BE(0);
      const endpoint = rxBuf.readUInt16BE(2);
      if (rxBuf.length < 4 + payloadLen) {
        break;
      }
      const payload = rxBuf.subarray(4, 4 + payloadLen);
      rxBuf = rxBuf.subarray(4 + payloadLen);
      handleFrame(endpoint, payload);
    }
  });

  sock.on("end", () => shutdown(false, "sock.end"));
  sock.on("error", (err) => shutdown(false, `sock.error:${err && err.message}`));

  if (process.stdin && !process.stdin.destroyed) {
    const rl = readline.createInterface({ input: process.stdin });
    rl.on("line", (line) => {
      const trimmed = line.trim();
      if (!trimmed) return;
      try {
        const msg = JSON.parse(trimmed);
        if (msg.type === "showConfiguration") {
          emitPebbleEvent("showConfiguration", { type: "showConfiguration" });
        }
      } catch {
        // Ignore malformed control line.
      }
    });
  }
}

main();
