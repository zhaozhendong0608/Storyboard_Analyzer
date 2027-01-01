/**
 * FrameMind 前端公共网络与工具底座（window.FrameMindHttp）
 *
 * 职责边界：
 * - 统一封装 JSON 请求（自动解析 FastAPI 错误 detail 与中文兜底提示）；
 * - 统一封装基于 fetch ReadableStream 的 SSE 流式帧解析器（处理跨块断行与取消）；
 * - 提供统一的 HTML 转义工具，避免各业务脚本重复实现。
 */

(function (global) {
  "use strict";

  /**
   * HTML 特殊字符转义，防止 XSS 注入。
   * @param {any} str
   * @returns {string}
   */
  function escapeHtml(str) {
    return String(str == null ? "" : str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  /**
   * 发起 JSON HTTP 请求并统一处理错误。
   * @param {string} url
   * @param {RequestInit & { json?: any }} [options]
   * @returns {Promise<any>}
   */
  async function requestJson(url, options) {
    const opts = Object.assign({}, options || {});
    const headers = Object.assign({}, opts.headers || {});
    if (opts.json !== undefined) {
      headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(opts.json);
      delete opts.json;
    }
    opts.headers = headers;

    const resp = await fetch(url, opts);
    let data = null;
    const text = await resp.text();
    if (text) {
      try {
        data = JSON.parse(text);
      } catch (_) {
        data = { raw: text };
      }
    }
    if (!resp.ok) {
      const msg =
        (data && (data.detail || data.message || data.error)) ||
        `请求失败（HTTP ${resp.status}）`;
      const err = new Error(typeof msg === "string" ? msg : JSON.stringify(msg));
      err.status = resp.status;
      err.payload = data;
      throw err;
    }
    return data;
  }

  /**
   * 消费标准 SSE 流（event: xxx\ndata: {...}\n\n），自动处理网络分包断行。
   * @param {string} url
   * @param {{ method?: string, json?: any, headers?: Record<string,string>, signal?: AbortSignal, onEvent: (eventName: string, data: any) => void }} config
   * @returns {Promise<void>}
   */
  async function streamSse(url, config) {
    const cfg = config || {};
    const headers = Object.assign({ Accept: "text/event-stream" }, cfg.headers || {});
    let body = cfg.body;
    if (cfg.json !== undefined) {
      headers["Content-Type"] = "application/json";
      body = JSON.stringify(cfg.json);
    }

    const resp = await fetch(url, {
      method: cfg.method || "POST",
      headers,
      body,
      signal: cfg.signal,
    });

    if (!resp.ok) {
      let detail = `流式请求失败（HTTP ${resp.status}）`;
      try {
        const errData = await resp.json();
        if (errData && errData.detail) detail = String(errData.detail);
      } catch (_) {
        // 忽略非 JSON 错误体
      }
      throw new Error(detail);
    }

    if (!resp.body) {
      throw new Error("当前浏览器不支持流式响应读取");
    }

    const reader = resp.body.getReader();
    const decoder = new TextDecoder("utf-8");
    let buffer = "";

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });

      const blocks = buffer.split("\n\n");
      buffer = blocks.pop() || "";

      for (const block of blocks) {
        const lines = block.split("\n");
        let eventName = "message";
        const dataLines = [];
        for (const rawLine of lines) {
          const line = rawLine.trimEnd();
          if (line.startsWith("event:")) {
            eventName = line.slice(6).trim();
          } else if (line.startsWith("data:")) {
            dataLines.push(line.slice(5).trim());
          }
        }
        if (!dataLines.length) continue;
        const rawData = dataLines.join("\n");
        let parsed = rawData;
        try {
          parsed = JSON.parse(rawData);
        } catch (_) {
          // 保持纯文本
        }
        if (typeof cfg.onEvent === "function") {
          cfg.onEvent(eventName, parsed);
        }
      }
    }
  }

  global.FrameMindHttp = Object.freeze({
    escapeHtml,
    requestJson,
    streamSse,
  });
})(window);
