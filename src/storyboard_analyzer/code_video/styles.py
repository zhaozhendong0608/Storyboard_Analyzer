"""BB-Video 全量风格动态扫描器。

动态扫描 engines/bb-video/skills/bb-video/styles/ 下的所有风格目录，
自动解析风格名称、分类、简介、是否支持多角色与 STYLE.md 路径。
上游仓库新增风格时无需修改代码即可自动识别。
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from .env_check import get_bb_video_root


# 已知风格的中文名、分类与简短中文标签（上游新增风格会自动回退解析 STYLE.md）
_STYLE_META_ZH: dict[str, tuple[str, str, str]] = {
    "whiteboard": ("白板手绘", "科普手绘", "无限白板手绘推导，支持公式与卡通角色"),
    "marker": ("马克笔白板", "科普手绘", "干擦马克笔彩绘与高光标注，适合干货讲解"),
    "riso": ("孔版印刷", "资讯排版", "杂志专色套印与网点质感，适合趣味科普与数据"),
    "ink": ("水墨长卷", "艺术国风", "宣纸长卷逐笔书写，适合历史典故与传统文化"),
    "qinglu": ("青绿山水", "艺术国风", "唐风古绢 3D 国风画卷，适合历史地理与人文"),
    "shadow": ("皮影戏", "动漫剧情", "灯影幕布关节皮影，适合人物冲突与历史故事"),
    "launch": ("发布会动效", "资讯排版", "大字踩点与真实界面展示，适合软件与产品发布"),
    "origami": ("折纸纸艺", "艺术国风", "立体折纸展开与翻页，适合教育与温润消费品"),
    "pop": ("波普漫画", "动漫剧情", "60 年代美漫分格与对话气泡，适合社交与趣味科普"),
    "op": ("欧普视觉", "资讯排版", "黑白几何错视与透镜变形，适合科技与极客主题"),
    "cutout": ("马蒂斯剪纸", "艺术国风", "手工色纸剪贴撕页，适合创作与生活方式"),
    "ascii": ("ASCII 字符画", "资讯排版", "等宽字符解码与终端美学，适合开发者与硬核科技"),
    "bauhaus": ("包豪斯", "资讯排版", "红黑黄蓝几何构成与斜切大字，适合设计宣言"),
    "pixel": ("8-bit 像素", "动漫剧情", "复古游戏对话框与像素角色，适合游戏与科技史"),
    "chat": ("聊天剧场", "动漫剧情", "IM 聊天窗口逐条弹出，适合多角色对话与轻短剧"),
    "toy3d": ("玩具 3D", "3D微缩", "暗调桌面软胶公仔操作真实 UI，适合软件演示"),
    "newsreel": ("老新闻片", "资讯排版", "1930 年代胶片颗粒与档案照，适合历史事件复盘"),
    "filmroom": ("录像分析", "资讯排版", "定格画圈与慢放追踪，适合录屏拆解与战术复盘"),
    "mystery": ("悬疑探秘", "动漫剧情", "复古蓝屏伪科普与证据板，适合趣味反转清单"),
    "isometric": ("等距微缩世界", "3D微缩", "45° 上帝视角微缩城市，适合系统与供应链流程"),
    "trailer": ("电影预告片", "艺术国风", "2.39:1 宽银幕青橙色调，适合高燃故事与发布"),
    "dossier": ("财经剪报", "资讯排版", "报纸剪报与荧光笔高亮，适合财经政策与深度评论"),
    "manga": ("日漫分镜", "动漫剧情", "黑白网点分格与速度线，适合冲突反转与角色对决"),
    "map": ("地图动画", "资讯排版", "真实地理数据路线推进，适合城市历史与迁徙"),
    "swiss": ("瑞士动态排版", "资讯排版", "超大无衬线字体与网格图表，适合数据对比与榜单"),
    "lumen": ("暗调励志动画", "动漫剧情", "单光源暗调房间与极简主角，适合习惯与心理叙事"),
    "blueprint": ("蓝图工程图", "科普手绘", "青色工程图纸与真实齿轮传动，适合机械与原理"),
    "collage": ("纸艺拼贴新闻", "资讯排版", "2.5D 撕纸景深与红线时间轴，适合深度新闻解说"),
    "grain": ("扁平颗粒插画", "艺术国风", "双专色噪点颗粒与时代演进，适合城市与消费主题"),
    "storybook": ("手绘绘本吉祥物", "动漫剧情", "温暖绘本与可爱原创小角色，适合流程拟人化讲解"),
    "tapestry": ("贝叶挂毯", "艺术国风", "中世纪亚麻刺绣长卷，适合编年史与品牌故事"),
    "parable": ("3D 火柴人寓言", "3D微缩", "极简黑镜面舞台双人对比，适合习惯与复利短片"),
    "pencil": ("铅笔手绘动画", "科普手绘", "动画纸原画线稿与洋葱皮，适合人物运动与传记"),
    "drawnworld": ("线稿成世界", "科普手绘", "单支画笔一镜绘全图再上色，适合系统全景讲解"),
    "goldenage": ("美式黄金卡通", "动漫剧情", "夸张卡通物理与连锁笑料，适合轻松物理与趣味科普"),
    "rubberhose": ("黑白橡皮管卡通", "动漫剧情", "30 年代黑白拟人踩点，适合复古与日常习惯主题"),
    "supercut": ("踩点混剪", "资讯排版", "高速节拍快切与居中字幕胶囊，适合品牌情绪短片"),
    "cutaway": ("3D 剖视图解", "3D微缩", "3D 模型外壳剖开逐层导览，适合硬件与生物解剖"),
    "watercolour": ("水彩晕染", "艺术国风", "冷压水彩纸湿画晕染，适合自然生态与治愈叙事"),
    "impressionist": ("印象派油画", "艺术国风", "厚涂油画笔触与光影流转，适合艺术与人文主题"),
    "popup": ("3D 立体书纸雕", "3D微缩", "移轴微距立体纸雕展开，适合旅程与世界观叙事"),
    "hudson": ("哈德逊河画派", "艺术国风", "19 世纪宏大风光油画，适合自然地理与长远视角"),
    "monolith": ("巨物科幻", "3D微缩", "WebGL2 迷雾巨构与极简数据线，适合宇宙与 AI 宏大议题"),
    "tableau": ("暮色剧照", "艺术国风", "蓝调时刻静谧电影剧照，适合深夜情绪与心理主题"),
    "tarot": ("塔罗多米诺", "3D微缩", "Three.js 真实物理多米诺连锁，适合自动化与因果链"),
    "y2k": ("千禧年数码", "资讯排版", "CCD 相机与银铬渐变压纹，适合音乐与创意应用"),
    "kinetic-print": ("动态印刷", "资讯排版", "套印定位针与分层弹性排版，适合视觉标识与短标题"),
    "glitch": ("信号故障", "资讯排版", "红青通道分离与数字重同步，适合科技与电子音乐"),
    "arc-match": ("弧线匹配剪辑", "艺术国风", "画面内部弧线几何转场，适合设计美学与合集"),
}

# 支持命名多角色演绎的风格集合（同步自 BB-Video SKILL.md）
_CHARACTER_STYLES = {"whiteboard", "ink", "shadow", "pixel", "chat", "manga", "lumen", "tapestry"}


def _extract_title_from_style_md(style_md: Path) -> str:
    """从未知风格的 STYLE.md 首行提取标题作为兜底名称。"""
    if not style_md.exists():
        return ""
    try:
        for line in style_md.read_text(encoding="utf-8", errors="ignore").splitlines()[:15]:
            line = line.strip()
            if line.startswith("#"):
                return re.sub(r"^#+\s*", "", line).strip()
    except OSError:
        pass
    return ""


def scan_all_styles() -> list[dict[str, Any]]:
    """动态扫描 BB-Video 仓库中的所有风格目录，返回结构化风格列表。"""
    styles_dir = get_bb_video_root() / "styles"
    if not styles_dir.exists():
        return []

    items: list[dict[str, Any]] = []
    for entry in sorted(styles_dir.iterdir(), key=lambda p: p.name.lower()):
        if not entry.is_dir() or entry.name.startswith("."):
            continue
        style_id = entry.name
        style_md = entry / "STYLE.md"
        meta = _STYLE_META_ZH.get(style_id)
        if meta:
            name_zh, category, summary = meta
        else:
            fallback_title = _extract_title_from_style_md(style_md) or style_id
            name_zh, category, summary = fallback_title, "其他风格", "来自 BB-Video 仓库的扩展风格"

        items.append({
            "id": style_id,
            "name_zh": name_zh,
            "category": category,
            "summary": summary,
            "supports_explainer": style_id != "supercut",
            "supports_characters": style_id in _CHARACTER_STYLES,
            "has_style_md": style_md.exists(),
            "style_md_path": str(style_md) if style_md.exists() else "",
        })
    return items


def list_styles(keyword: str = "", category: str = "") -> list[dict[str, Any]]:
    """按关键词或分类筛选风格列表。"""
    styles = scan_all_styles()
    cat = category.strip()
    kw = keyword.strip().lower()
    if cat and cat != "全部":
        styles = [s for s in styles if s["category"] == cat]
    if kw:
        styles = [
            s for s in styles
            if kw in s["id"].lower()
            or kw in s["name_zh"].lower()
            or kw in s["summary"].lower()
            or kw in s["category"].lower()
        ]
    return styles


def get_style(style_id: str) -> dict[str, Any] | None:
    """根据风格 ID 获取单个风格详情。"""
    target = style_id.strip().lower()
    for item in scan_all_styles():
        if item["id"].lower() == target:
            return item
    return None


if __name__ == "__main__":
    import json

    all_items = scan_all_styles()
    categories: dict[str, int] = {}
    for it in all_items:
        categories[it["category"]] = categories.get(it["category"], 0) + 1
    print(json.dumps({
        "total": len(all_items),
        "categories": categories,
        "sample": all_items[:5],
    }, ensure_ascii=False, indent=2))
