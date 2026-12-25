# FrameMind 产品信息架构与模块映射

本文档记录 FrameMind 从产品首页到创作工作台及管理后台的整体信息架构、真实路由映射与当前实现状态。

## 产品架构图

```mermaid
flowchart TD
    Home["FrameMind 产品首页<br/>/"]

    Cases["公开案例中心<br/>/#examples"]
    Gate["访问验证<br/>/api/access/*"]
    Feedback["需求共创中心<br/>/#community"]

    Workspace["创作工作台<br/>/workspace"]
    FeedbackAdmin["需求管理后台<br/>待接入"]

    Video["视频拆解<br/>/workspace#step-1 & #step-2"]
    Script["脚本创作<br/>/workspace#step-5"]
    Drama["剧情工坊<br/>/workspace#step-6"]

    Report["分镜报告<br/>/workspace#step-3"]
    Distill["风格蒸馏<br/>/workspace#step-4"]

    Writer["AI 编剧<br/>#step-6?subtab=writer"]
    Director["导演分镜<br/>#step-6?subtab=edit & result"]
    Actor["演员台本<br/>#step-6?subtab=result&view=actor"]
    Export["文件导出<br/>Excel / PDF / Obsidian"]

    Home --> Cases
    Home --> Gate
    Home --> Feedback

    Gate --> Workspace
    Feedback --> FeedbackAdmin

    Workspace --> Video
    Workspace --> Script
    Workspace --> Drama

    Video --> Report --> Distill
    Drama --> Writer --> Director
    Director --> Actor
    Director --> Export
```

## 模块路由与代码映射表

| 架构节点 | 访问路径 / 接口 | 核心实现文件 | 当前状态 |
| :--- | :--- | :--- | :--- |
| **FrameMind 产品首页** | `GET /` | `web/static/home.html`、`css/home.css`、`js/home.js` | 已上线（游客可访问） |
| **公开案例中心** | `/#examples`（首页内交互弹窗 + Canvas 预演） | `web/static/js/home.js` | 已上线（公开示例） |
| **访问验证** | `GET /api/access/status`、`POST /api/access/verify` | `web/server.py`、`js/home.js`、`js/app.js` | 已上线（问答 / 体验码 Cookie 鉴权） |
| **需求共创中心** | `/#community`（预留 `POST /api/feedback`） | `web/static/js/home.js` | 前端收集与导出已就绪，后端持久化待接入 |
| **需求管理后台** | 规划 `/admin` 扩展（现有体验码管理位于 `/admin`） | `web/static/admin.html`、`web/routes/quota.py` | 待接入（配合 `POST /api/feedback` 实现） |
| **创作工作台** | `GET /workspace`（兼容旧书签 `/#step-1`~`#step-6` 自动跳转） | `web/static/index.html`、`js/app.js` | 已上线 |
| **视频拆解** | `/workspace#step-1`（导入素材）、`#step-2`（协作打包） | `preprocessor.py`、`packer.py`、`server.py` | 已上线 |
| **分镜报告** | `/workspace#step-3` | `exporter.py`、`server.py`、`js/app.js` | 已上线 |
| **风格蒸馏** | `/workspace#step-4` | `server.py`、`js/distill.js` | 已上线 |
| **脚本创作** | `/workspace#step-5` | `web/routes/script_studio.py`、`js/script_studio.js` | 已上线 |
| **剧情工坊** | `/workspace#step-6` | `web/routes/drama_studio.py`、`js/drama_studio.js` | 已上线 |
| **AI 编剧** | `/workspace#step-6?subtab=writer` | `web/routes/drama_studio.py`、`js/drama_studio.js` | 已上线 |
| **导演分镜** | `/workspace#step-6?subtab=edit` / `subtab=result` | `web/routes/drama_studio.py`、`js/drama_studio.js` | 已上线 |
| **演员台本** | `/workspace#step-6?subtab=result&view=actor` | `web/routes/drama_studio.py`、`js/drama_studio.js` | 已上线 |
| **文件导出** | Excel（`.xlsx`）、A4 演员本 PDF、Obsidian Markdown | `exporter.py`、`script_studio.py`、`drama_studio.py` | 已上线 |
