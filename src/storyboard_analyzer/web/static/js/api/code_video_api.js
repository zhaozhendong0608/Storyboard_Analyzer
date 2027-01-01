/**
 * 代码视频工坊 — 纯前端 API 客户端层（window.CodeVideoApi）
 *
 * 职责边界：
 * - 集中声明所有 `/api/code-video/*` 接口调用，彻底解耦后端 URL 契约与前端 DOM 交互；
 * - 底层统一复用 `window.FrameMindHttp`（JSON 请求与 SSE 流式解析）。
 */

(function (global) {
  "use strict";

  const BASE = "/api/code-video";

  function _http() {
    if (!global.FrameMindHttp) {
      throw new Error("公共网络底座 FrameMindHttp 尚未加载");
    }
    return global.FrameMindHttp;
  }

  const CodeVideoApi = {
    /** 环境探测 */
    getEnv() {
      return _http().requestJson(`${BASE}/env`);
    },

    /** 获取全量风格列表 */
    listStyles(keyword, category) {
      const qs = new URLSearchParams();
      if (keyword) qs.set("keyword", keyword);
      if (category) qs.set("category", category);
      const q = qs.toString();
      return _http().requestJson(`${BASE}/styles${q ? `?${q}` : ""}`);
    },

    /** 获取项目列表 */
    listProjects() {
      return _http().requestJson(`${BASE}/projects`);
    },

    /** 获取单个项目详情 */
    getProject(projectId) {
      return _http().requestJson(`${BASE}/projects/${encodeURIComponent(projectId)}`);
    },

    /** 删除项目 */
    deleteProject(projectId) {
      return _http().requestJson(`${BASE}/projects/${encodeURIComponent(projectId)}`, {
        method: "DELETE",
      });
    },

    /** 导入纯文案创建项目 */
    importCopy(payload) {
      return _http().requestJson(`${BASE}/projects/import-copy`, {
        method: "POST",
        json: payload,
      });
    },

    /** 切换项目视觉风格 */
    switchStyle(projectId, styleId) {
      return _http().requestJson(`${BASE}/projects/${encodeURIComponent(projectId)}/style`, {
        method: "POST",
        json: { style_id: styleId },
      });
    },

    /** 流式 TTS 配音合成 */
    streamTts(projectId, { signal, onEvent }) {
      return _http().streamSse(`${BASE}/projects/${encodeURIComponent(projectId)}/tts/stream`, {
        method: "POST",
        signal,
        onEvent,
      });
    },

    /** 流式 AI 生成初始代码 */
    streamGenerateCode(projectId, payload, { signal, onEvent }) {
      return _http().streamSse(
        `${BASE}/projects/${encodeURIComponent(projectId)}/generate-code/stream`,
        { method: "POST", json: payload, signal, onEvent }
      );
    },

    /** 流式全局自愈修复 */
    streamFixRuntime(projectId, payload, { signal, onEvent }) {
      return _http().streamSse(
        `${BASE}/projects/${encodeURIComponent(projectId)}/fix-runtime/stream`,
        { method: "POST", json: payload, signal, onEvent }
      );
    },

    /** 流式整片 MP4 渲染 */
    streamRender(projectId, payload, { signal, onEvent }) {
      return _http().streamSse(`${BASE}/projects/${encodeURIComponent(projectId)}/render/stream`, {
        method: "POST",
        json: payload,
        signal,
        onEvent,
      });
    },
  };

  global.CodeVideoApi = Object.freeze(CodeVideoApi);
})(window);
