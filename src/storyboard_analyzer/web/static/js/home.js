/* FrameMind Product Homepage — Interactive Storyboard Preview, Real Workspace Routing & Access Gate */

(function redirectLegacyWorkbenchHash() {
  const hash = window.location.hash || "";
  if (/^#(step-[1-6](\?.*)?|settings(-storage)?)$/.test(hash)) {
    document.addEventListener("DOMContentLoaded", () => {
      if (window.FMAuth) {
        FMAuth.requireOrNavigate("/workspace" + hash, "login");
      } else {
        window.location.replace("/workspace" + hash);
      }
    });
  }
})();

const $ = (id) => document.getElementById(id);

const createCanvas = () => {
  const c = document.createElement("canvas");
  c.width = 1440;
  c.height = 765;
  return c;
};

/* Original procedural storyboard illustration renderer from reference prototype */
function art(id) {
  let c = createCanvas(),
    g = c.getContext("2d"),
    s = 73,
    r = () => ((s = (s * 16807) % 2147483647) / 2147483647),
    R = (x, y, w, h, f) => {
      g.fillStyle = f;
      g.fillRect(x, y, w, h);
    },
    P = (d, f, k, w = 1) => {
      let p = new Path2D(d);
      if (f) {
        g.fillStyle = f;
        g.fill(p);
      }
      if (k) {
        g.strokeStyle = k;
        g.lineWidth = w;
        g.stroke(p);
      }
    },
    L = (a, b, c2, d, k, w) => P("M" + a + " " + b + "L" + c2 + " " + d, null, k, w),
    E = (x, y, a, b, f) => {
      g.fillStyle = f;
      g.beginPath();
      g.ellipse(x, y, a, b, 0, 0, 7);
      g.fill();
    },
    G = (a, b, ...cl) => {
      let u = g.createLinearGradient(0, a, 0, b);
      cl.forEach((v, i) => u.addColorStop(i / (cl.length - 1), v));
      return u;
    },
    glow = (x, y, z, col) => {
      let u = g.createRadialGradient(x, y, 0, x, y, z);
      u.addColorStop(0, col);
      u.addColorStop(1, col.slice(0, 7) + "00");
      R(x - z, y - z, z * 2, z * 2, u);
    },
    ink = "#122632",
    dark = "#19252a",
    gold = "#ffca70",
    pale = "#fff3be",
    sun = "#ff8646";
  g.scale(c.width / 960, c.height / 510);
  let n = id == 4;
  if (id == 0 || id == 4) {
    R(
      0,
      0,
      960,
      510,
      n
        ? G(0, 393, "#162d54", "#456284", "#e6aa86")
        : G(0, 354, "#d06854", "#ffa066", "#ffcf82", "#fff7c7")
    );
    for (let i = 0; i < 115; i++) E(r() * 960, r() * 248, r() * 148, r() * 5, "#ffedc91f");
    glow(326, 196, 240, n ? "#7ea7cb60" : "#ffec86ee");
    E(326, 174, 59, 59, n ? "#fbeec9" : pale);
    for (let j = 0; j < 4; j++) {
      let col = (
        n
          ? ["#676879", "#485574", "#304460", "#1e344a"]
          : ["#f4ae68", "#d77c50", "#a55340", "#763e38"]
      )[j];
      for (let x = 0; x < 645; ) {
        let w = 12 + r() * 35,
          y = 236 + r() * 70 + (j - 2) * 17 - Math.max(0, 180 - x) * 0.39;
        R(x, y, w, 376 - y, col);
        R(x + w * 0.3, y - 9, w * 0.48, 10, col);
        if (r() < 0.38) R(x + 3, y - r() * 41, 1.8, 45, col);
        for (let t = 0; t < 22; t++)
          if (r() < 0.54)
            R(
              x + 5 + (t % 3) * w * 0.3,
              y + 6 + 12 * Math.floor(t / 3),
              w * 0.14,
              6,
              r() < 0.38 ? "#ffe499ab" : "#3d263328"
            );
        x += w + 3;
      }
    }
    for (let i = 0; i < 6; i++) {
      g.save();
      g.translate(161 + r() * 229, 95 + r() * 44);
      g.rotate(r() - 0.5);
      let a = r() + 0.45;
      g.scale(a, a);
      P("M-9 -4Q-1 -3 0 1Q4 -3 10 -2Q2 0 0 4Z", "#482f2a");
      g.restore();
    }
    P("M0 5Q414 176 666 -13 M0 16Q415 172 661 0 M0 47Q322 148 582 -8", null, ink, 2);
    R(0, 349, 960, 161, G(349, 497, n ? "#52637a" : "#ca764d", "#4d4040", "#182a33"));
    glow(323, 352, 182, n ? "#fe969440" : "#ffc170c9");
    for (let i = 0; i < 970; i++) {
      let x = r() * 960,
        y = 351 + r() * 150;
      R(
        x,
        y,
        r() * 50,
        1 + r() * 3,
        Math.abs(x - 316) < r() * 260 ? "#ffc6797a" : "#121d2e45"
      );
    }
    for (let x of [107, 206, 263, 478, 531]) {
      let y = 335 - Math.abs(x - 322) * 1.16 - 29;
      R(x, y, 6, 360 - y, ink);
      R(x - 19, y + 13, 45, 4, ink);
      R(x - 15, y + 9, 4, 9, ink);
      if (x < 263)
        for (let i of [0, 14])
          P(
            "M-15 " +
              (i - 35) +
              "Q" +
              x * 0.52 +
              " " +
              (y + i + 87) +
              " " +
              x +
              " " +
              (y + i + 13) +
              "Q390 " +
              (y - 10) +
              " 657 " +
              (i - 115),
            null,
            ink,
            1.2
          );
    }
    P(
      "M0 91L92 133V365L0 397Z M81 218L156 230V352L81 365Z M151 252L197 263V349L151 353Z",
      ink
    );
    for (let i = 0; i < 16; i++) {
      let x = r() * 150,
        y = x > 84 ? 251 : 158;
      R(x, y + r() * 65, 7, 20, r() < 0.65 ? "#964432" : "#ffb85c");
    }
    P("M409 160L541 75V370L409 352Z", "#3c3333");
    R(444, 189, 71, 116, "#fa9650");
    R(445, 198, 63, 74, "#2e3939");
    R(457, 212, 36, 43, "#af6643");
    R(522, 0, 438, 389, ink);
    R(547, 0, 413, 161, "#244047");
    for (let i = 0; i < 7; i++) {
      let x = 558 + i * 74;
      R(x, 0, 60, 90, dark);
      R(x + 5, 0, 48, 61, i % 3 ? "#425155" : "#bf7546");
      R(x + 24, 0, 5, 62, dark);
    }
    R(504, 59, 456, 17, dark);
    R(513, 82, 447, 82, "#385051");
    R(538, 88, 371, 68, "#1b353a");
    g.textAlign = "center";
    g.fillStyle = pale;
    g.font = 'bold 44px Georgia, "Songti SC", serif';
    g.shadowBlur = 16;
    g.shadowColor = sun;
    g.fillText("C C  的 店", 722, 138);
    g.shadowBlur = 0;
    R(534, 185, 406, 178, G(185, 367, "#9b4330", "#ffaf4c", "#ffe895", "#bf582c"));
    for (let i = 0; i < 56; i++) R(530 + r() * 391, 351 - r() * 45, r() * 39, 69, "#68301b75");
    for (let x of [593, 709, 840]) {
      R(x, 204, 3, 47, dark);
      E(x, 263, 8, 8, pale);
      P("M" + (x - 23) + " 261q24 -35 48 0z", "#6d3424");
      glow(x, 268, 46, "#ffed77dd");
    }
    for (let x of [523, 538, 651, 664, 763, 779, 897, 933]) R(x, 195, 10, 195, ink);
    R(521, 291, 139, 5, dark);
    R(781, 287, 157, 5, dark);
    R(511, 357, 458, 42, ink);
    R(679, 324, 79, 67, "#724133");
    for (let i = 0; i < 12; i++) {
      let x = 519 + i * 37;
      P("M" + x + " 166h37l-11 43q-20 15 -37 0Z", i % 2 ? "#f7c789" : "#b7432a");
    }
    R(505, 157, 455, 8, dark);
    R(510, 211, 450, 8, "#51272965");
    R(812, 324, 39, 11, ink);
    R(818, 333, 4, 25, ink);
    R(848, 333, 4, 25, ink);
    R(585, 322, 48, 4, ink);
    R(606, 325, 5, 36, ink);
    R(600, 314, 13, 9, ink);
    g.save();
    g.translate(744, 299);
    g.rotate(-0.1);
    R(0, 0, 60, 97, "#bc7142");
    R(5, 6, 50, 69, ink);
    R(3, 79, 54, 20, ink);
    g.fillStyle = pale;
    g.font = "italic 16px serif";
    g.fillText("open", 30, 31);
    for (let k = 0; k < 4; k++) R(12, 41 + k * 6, 27 + r() * 10, 1, gold);
    g.restore();
    R(476, 369, 177, 21, dark);
    R(492, 383, 468, 15, "#352d2d");
    for (let i = 0; i < 390; i++) {
      let x = r() * 470 + 492;
      R(x, 399 + r() * 100, 26 * r(), r() * 4, r() > 0.5 ? "#ffab547a" : "#ff733942");
    }
    for (let [x, y] of [
      [473, 363],
      [545, 382],
      [856, 392],
      [915, 411],
      [116, 375],
      [196, 357],
    ]) {
      R(x - 17, y - 33, 34, 35, "#452a26");
      for (let i = 0; i < 50; i++) {
        let q = x + r() * 69 - 35,
          h = y - 38 - r() * 62;
        L(x, y - 31, q, h, ink, 2);
        E(q, h, 4 + r() * 9, 3 + r() * 6, ["#244137", "#172e2b", "#55552e", "#273125"][i % 4]);
      }
    }
    for (let i = 0; i < 610; i++) {
      let x = r() * 239,
        y = r() * 201;
      if (y < 152 - x * 0.67 + r() * 45) E(x, y, 6 + r() * 15, 3 + r() * 10, r() < 0.25 ? "#38412d" : ink);
      if (i % 2) E(970 - x * 0.42, 105 - y, 12, 8, ink);
    }
    glow(604, 290, 150, "#ffa53350");
    if (!n) {
      g.save();
      g.translate(355, 258);
      E(4, 148, 59, 5, "#2a28359a");
      P("M-17 88L-13 143L-27 147L-6 148L1 88L14 137L11 145L31 142L23 137L13 75Z", ink);
      P(
        "M-9 16Q-23 21 -24 54L-17 68L-37 113Q-15 118 30 111L14 60Q29 54 24 28L20 26L14 34L5 17Z",
        "#202633"
      );
      P("M-6 22L-13 60L-26 104L-19 68L-26 55L-19 28Z", "#9f4930");
      P(
        "M-8 16Q-16 10 -14 0Q-20 -13 -3 -16Q14-19 13-4L16 4L12 5Q12 14 5 13L8 22Q-23 28 -32 16Q-22 19 -14 6Z",
        "#241f25"
      );
      L(5, -26, 21, 54, ink, 3);
      g.translate(9, -9);
      g.rotate(-0.08);
      P("M-101 10Q-56-58 0-45Q72-42 103 10Q36 24 -101 10Z", "#7b231f");
      P(
        "M-103 12Q-69-43 0-49Q72-44 103 12Q78 4 55 9Q28 0 0 7Q-27-1 -60 9Q-82 4 -103 12",
        "#f43d24"
      );
      P("M-103 12Q-69-43 0-49Q-39-40 -60 9Q-82 4 -103 12", "#ff6c32");
      P("M0-49Q32-28 55 9Q73 5 103 12Q71-43 0-49", "#c8291a");
      L(0, -53, 0, -46, ink, 3);
      g.restore();
    }
    for (let i = 0; i < 210; i++) {
      let x = r() * 960,
        y = r() * 510;
      L(x, y, x - 2, y + r() * 22, "#ffebae24", 1);
    }
    if (n) R(0, 0, 960, 510, "#12234c43");
  } else {
    g.save();
    R(0, 0, 960, 510, G(0, 510, "#153440", "#467878", "#faac61"));
    for (let j = 0; j < 85; j++)
      E(r() * 960, r() * 425, 10 + r() * 26, 10 + r() * 25, r() < 0.6 ? "#ffdda754" : "#eaebae24");
    glow(337, 254, 311, "#ffd773ff");
    if (id == 2) {
      for (let x of [120, 171, 585, 906]) R(x, 0, 28, 520, ink);
      R(0, 314, 960, 16, ink);
      P(
        "M198 510Q220 413 403 398L414 317Q322 274 339 147Q373 -18 578 4Q822 68 806 369L965 510",
        ink
      );
      P(
        "M388 99Q411 154 512 155L530 217L560 262L533 275L538 291L526 298L533 307L526 315Q535 359 484 346Q454 361 479 402L389 435L419 302Q355 242 388 99",
        G(90, 407, "#ab5037", "#ee9b59", "#f2a85c", "#923f29")
      );
      P(
        "M679 425Q479 528 431 321Q421 295 420 253Q373 210 442 232Q442 174 427 164Q481 169 539 144Q481 148 442 111Q540 144 603 112L438 58L374 102L323 294L404 463L691 502",
        ink
      );
      P(
        "M469 216Q494 222 513 210L499 225Z M458 202Q495 186 507 198 M473 319L415 292Q408 259 430 241Q385 213 374 232L390 392L457 410Z",
        ink
      );
      P("M537 291L505 295L534 301", "#a94634");
      P(
        "M495 3Q698 34 552 183M523 73Q424 172 440 240M448 185Q365 357 506 426M430 210Q284 307 407 424",
        null,
        ink,
        4
      );
      P("M171 510Q211 424 337 389L383 349L529 410L658 510", G(365, 510, "#f37030", "#7b1b17"));
      P("M174 498Q204 416 337 389L381 353L525 410M387 233Q326 82 457 18", null, gold, 6);
      glow(340, 187, 113, "#fea22e8a");
    } else {
      R(0, 279, 960, 231, G(279, 510, "#773322", "#d78637", "#713220"));
      for (let i = 0; i < 220; i++) R(r() * 960, 279 + r() * 250, r() * 140, 1.5, "#26182130");
      if (id == 1) {
        g.translate(445, 260);
        g.rotate(-0.32);
        R(-330, -188, 646, 400, ink);
        R(-308, -174, 601, 362, "#f1bd74");
        for (let y = -145; y < 190; y += 26) R(-300, y, 585, 1, "#be7b43");
        R(-256, -171, 3, 351, "#a0392b");
        g.rotate(0.78);
        g.shadowColor = "#462317c0";
        g.shadowBlur = 12;
        g.shadowOffsetY = 18;
        P(
          "M-60 -24H207V33H187V14H163V38H143V4H-65Z M-40 -10A74 74 0 1 1 -188 -10A74 74 0 1 1 -40 -10M-78 -10A36 36 0 1 0 -150 -10A36 36 0 1 0 -78 -10",
          G(-82, 60, "#fff4a4", "#c28632", "#704014", "#ecaf50"),
          "#633b1e",
          4
        );
      } else {
        L(90, 0, 90, 279, ink, 38);
        L(139, 0, 139, 279, ink, 9);
        E(397, 380, 217, 31, "#3a2624");
        E(406, 356, 208, 35, "#ffc379");
        E(410, 345, 189, 22, "#ad5426");
        P("M500 218Q678 166 568 273Q530 310 485 292", null, "#f7b76b", 26);
        P(
          "M281 193Q288 357 363 357H459Q517 348 541 193Z",
          G(184, 354, "#ffeab1", "#ffc37d", "#9b4527")
        );
        E(411, 193, 130, 32, pale);
        E(410, 197, 113, 24, "#5e2c1a");
        P("M400 170C371 133 462 97 396 55M432 177Q470 139 441 110", null, "#ffffff90", 5);
        g.translate(716, 328);
        g.rotate(-0.16);
        R(-81, -36, 361, 193, "#ffdb99");
        P("M-81 -36L104 81L280 -36", "#ffe9b1", "#c47e42", 4);
        E(104, 73, 30, 24, "#b7341a");
      }
    }
    g.restore();
  }
  let v = g.createRadialGradient(417, 223, 130, 417, 223, 545);
  v.addColorStop(0, "#00000000");
  v.addColorStop(1, "#07122576");
  R(0, 0, 960, 510, v);
  let p = g.getImageData(0, 0, c.width, c.height),
    b = p.data;
  for (let i = 0; i < b.length; i += 4) {
    let o = r() * 21 - 10;
    b[i] += o;
    b[i + 1] += o;
    b[i + 2] += o;
  }
  g.putImageData(p, 0, 0);
  return c;
}

const projects = [
  {
    name: "软件宣讲实战",
    tag: "软件教学",
    desc: "用 FrameMind 写脚本、照着分镜拍，3 分钟做出一条软件宣讲成品片。",
    cover: 0,
    script:
      "开场：主讲人举起手机里的逐镜清单。\n主讲人：你现在看到的这条软件教学片，就是用它自己生成脚本、再照着逐镜拍出来的。\n电脑屏幕演示：输入软件卖点与时长，一键生成逐镜机位、动作与纯口播稿。\n现场拍摄：手机架在三脚架上，拍完一镜点勾，自动跳到下一镜。\n成品收尾：按镜号对齐录屏与口播素材，3 分钟剪出完整宣讲成片。",
    shots: [
      [0, "全景", "开场亮出分镜表", "桌面固定机位，主讲人举起手机展示清单，用“用软件拍软件”作为前 3 秒钩子。"],
      [1, "特写", "一键生成视频脚本", "屏幕录制或近拍电脑界面，展示输入主题与卖点后自动拆出逐镜台词与秒数。"],
      [2, "近景", "照着脚本逐镜拍摄", "手机平拍齐眼高度，展示逐镜卡片上的大白话机位提示，拍完一镜点勾自动切下一镜。"],
      [3, "特写", "导出纯口播与分镜表", "展示一键复制纯口播稿与导出 Excel/PDF，按镜号与录屏素材快速对齐。"],
      [4, "远景", "剪出完整宣讲成片", "切回剪辑时间线与成片画面，引导观众立即免费生成自己的第一条逐镜清单。"],
    ],
    actors:
      "主讲人\n开场自然面向镜头，举起手机清单后停顿 1 秒。\n“你现在看到的这条软件教学片，就是用它自己生成脚本、再照着逐镜拍出来的。”\n\n演示与收尾\n边操作界面边放慢语速，重点词加重语气。\n“按镜号对齐录屏和口播，3 分钟就能剪出一条完整的宣讲成片。”\n\n道具与设备\n电脑（打开 FrameMind 工作台）、手机与三脚架、录屏软件。",
  },
  {
    name: "窗边的咖啡",
    tag: "生活方式",
    desc: "用光线、热气和细节，拍出一杯咖啡的温度。",
    cover: 3,
    script:
      "晨光从窗边照进店里。\n一杯热咖啡放在桌上。\n她看着窗外，短暂地放下手机。\n旁白：留十分钟，给今天的自己。",
    shots: [
      [0, "全景", "清晨的小店", "以店面建立环境，保留窗户反射。"],
      [3, "特写", "杯口的热气", "使用侧逆光，固定手机，等待热气升起。"],
      [2, "近景", "窗边的人", "人物居中偏左，给视线留出空间。"],
      [3, "特写", "安静的桌面", "静置两秒，留出旁白的结束空间。"],
    ],
    actors:
      "人物\n坐在窗边，放松肩膀，抬头看向窗外。\n\n旁白\n“留十分钟，给今天的自己。”\n\n道具\n咖啡杯、信封、手机。",
  },
  {
    name: "迟到的信",
    tag: "情绪短片",
    desc: "用人物反应和道具特写，讲一个关于等待的故事。",
    cover: 2,
    script:
      "她坐在窗边，手边放着一封信。\n她从抽屉里找出一把钥匙。\n旁白：原来有些答案，一直就在这里。\n天暗下来，她关上小店。",
    shots: [
      [2, "近景", "等待", "从人物侧面开始，保持两秒静止。"],
      [3, "特写", "桌上的信", "浅景深突出信封的封口。"],
      [1, "特写", "熟悉的钥匙", "动作结束后停留一拍，接入旁白。"],
      [4, "远景", "夜晚的店铺", "用空镜结束，保留自然环境声。"],
    ],
    actors:
      "女主角\n视线停在信封上，想伸手时又停住，最后看向窗外。\n\n旁白\n“原来有些答案，一直就在这里。”\n\n道具\n信封、钥匙、咖啡杯。",
  },
];

const images = [0, 1, 2, 3, 4].map(art);
let current = 0,
  pos = 0,
  playing = false,
  previous = 0,
  frameHandle = 0;

const modal = $("modal"),
  wide = $("wide"),
  main = $("mainCanvas"),
  ctx = main.getContext("2d"),
  range = $("range");

const fmt = (n) => "00:" + String(Math.floor(n)).padStart(2, "0");

function escHtml(s) {
  return String(s || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function showToast(msg) {
  const el = $("toast");
  if (!el) return;
  el.textContent = msg;
  el.classList.add("show");
  clearTimeout(showToast._t);
  showToast._t = setTimeout(() => el.classList.remove("show"), 2400);
}

function canvasCopy(i, w = 340) {
  const c = document.createElement("canvas");
  c.width = w;
  c.height = Math.round((w * 510) / 960);
  c.getContext("2d").drawImage(images[i], 0, 0, c.width, c.height);
  return c;
}

function draw() {
  const movie = projects[current];
  if (!movie || !Array.isArray(movie.shots) || movie.shots.length === 0) return;
  const duration = movie.shots.length * 4;
  // 防御性钳制播放进度，避免首帧时间戳倒挂或异常值导致索引越界
  const safePos = Math.max(0, Math.min(duration, Number.isFinite(pos) ? pos : 0));
  pos = safePos;
  const index = Math.max(0, Math.min(movie.shots.length - 1, Math.floor(safePos / 4))),
    shot = movie.shots[index],
    img = images[shot[0]];
  const zoom = 1 + (safePos - index * 4) * 0.009;
  const w = main.width * zoom,
    h = main.height * zoom;
  ctx.drawImage(img, (main.width - w) / 2, (main.height - h) / 2, w, h);
  $("count").textContent =
    String(index + 1).padStart(2, "0") + " / " + String(movie.shots.length).padStart(2, "0");
  $("filmName").textContent = movie.name;
  $("shotName").textContent = shot[1] + "　" + shot[2];
  $("clock").textContent = fmt(safePos) + " / " + fmt(duration);
  range.value = safePos;
  range.style.setProperty("--progress", (safePos / duration) * 100 + "%");
  [...$("timeline").children].forEach((e, i) => e.classList.toggle("selected", i === index));
}

function pause() {
  playing = false;
  cancelAnimationFrame(frameHandle);
  $("picon").setAttribute("href", "#play");
}

function tick(now) {
  if (!playing) return;
  // rAF 传入的帧时间戳可能略早于 togglePlay 中的 performance.now()，需保证步长非负
  const dt = Math.max(0, Math.min(0.1, (now - previous) / 1000));
  pos += dt;
  previous = now;
  if (pos >= range.max * 1) {
    pos = range.max * 1;
    pause();
    draw();
    return;
  }
  draw();
  frameHandle = requestAnimationFrame(tick);
}

function togglePlay() {
  if (playing) {
    pause();
    return;
  }
  if (pos >= range.max * 1) pos = 0;
  playing = true;
  $("picon").setAttribute("href", "#pause");
  previous = performance.now();
  frameHandle = requestAnimationFrame(tick);
}

function startPreview() {
  if (!wide.open) $("preview").scrollIntoView({ behavior: "smooth", block: "center" });
  if (!playing) togglePlay();
}

function choose(i, auto = false) {
  pause();
  current = i;
  pos = 0;
  const movie = projects[i];
  range.max = movie.shots.length * 4;
  $("caption").textContent = "《" + movie.name + "》 · " + movie.shots.length + " 个示例分镜";
  const t = $("timeline");
  t.innerHTML = "";
  t.style.gridTemplateColumns = "repeat(" + movie.shots.length + ",1fr)";
  movie.shots.forEach((shot, j) => {
    const b = document.createElement("button");
    b.className = "thumb";
    b.setAttribute("aria-label", "查看第" + (j + 1) + "镜 " + shot[2]);
    b.append(canvasCopy(shot[0]));
    const num = document.createElement("b");
    num.textContent = String(j + 1).padStart(2, "0");
    b.append(num);
    b.onclick = () => {
      pause();
      pos = j * 4;
      draw();
    };
    t.append(b);
  });
  draw();
  if (auto) startPreview();
}

range.oninput = () => {
  pos = +range.value;
  draw();
};
main.onclick = togglePlay;
main.style.cursor = "pointer";

function expandPlayer() {
  if (wide.open) {
    wide.close();
    return;
  }
  $("screenHost").append($("player"));
  wide.showModal();
}

wide.addEventListener("close", () => {
  $("playerHome").append($("player"));
});

for (const d of [wide, modal]) {
  d.addEventListener("click", (e) => {
    if (e.target === d) {
      const a = d.getBoundingClientRect();
      if (e.clientX < a.left || e.clientX > a.right || e.clientY < a.top || e.clientY > a.bottom) {
        d.close();
      }
    }
  });
}

projects.forEach((p, i) => {
  const b = document.createElement("button");
  b.className = "case";
  b.innerHTML =
    '<div class="casepic"><small>' +
    escHtml(p.tag) +
    '</small><span class="cp"><svg><use href="#play"/></svg></span></div><div class="casename"><strong>' +
    escHtml(p.name) +
    "</strong><span>" +
    p.shots.length +
    " 个分镜</span></div><p>" +
    escHtml(p.desc) +
    "</p>";
  b.firstChild.prepend(canvasCopy(p.cover, 780));
  b.onclick = () => detail(i);
  $("caseList").append(b);
});

choose(0);

function pop(title, html, badgeText = "示例体验") {
  pause();
  $("mt").textContent = title;
  const badge = $("mbadge");
  if (badge) {
    badge.textContent = badgeText;
    badge.style.display = badgeText ? "inline-block" : "none";
  }
  $("mb").innerHTML = html;
  if (!modal.open) modal.showModal();
  modal.scrollTop = 0;
}

function rows(i) {
  const a = document.createElement("div");
  projects[i].shots.forEach((s, j) => {
    const e = document.createElement("div");
    e.className = "shotrow";
    e.innerHTML =
      "<div><strong>" +
      String(j + 1).padStart(2, "0") +
      "　" +
      escHtml(s[2]) +
      "</strong><b>" +
      escHtml(s[1]) +
      " · 4秒</b><p>" +
      escHtml(s[3]) +
      "</p></div><button>预览</button>";
    e.prepend(canvasCopy(s[0]));
    e.querySelector("button").onclick = () => {
      modal.close();
      choose(i);
      pos = j * 4;
      draw();
      $("preview").scrollIntoView({ behavior: "smooth", block: "center" });
    };
    a.append(e);
  });
  return a;
}

function detail(i, tab = 1) {
  const p = projects[i];
  pop(
    p.name,
    '<div class="tabs">' +
      ["剧本原稿", "导演分镜", "演员台本"]
        .map(
          (a, j) =>
            '<button class="' +
            (j === tab ? "active" : "") +
            '" onclick="detail(' +
            i +
            "," +
            j +
            ')">' +
            a +
            "</button>"
        )
        .join("") +
      "</div>" +
      '<div id="details"></div><div class="end"><button class="btn outline" onclick="modal.close();choose(' +
      i +
      ',true)"><svg><use href="#play"/></svg>播放分镜</button><button class="btn orange" onclick="enterWorkspace(\'/workspace#step-6?subtab=edit\', \'进入工作台创作\')">进入工作台创作 <svg><use href="#arrow"/></svg></button></div><p class="note">本案例为公开演示项目，画面为原创示意插画；点击「进入工作台创作」即可调用真实 AI 分镜与剧本工作流。</p>',
    "公开案例"
  );
  if (tab === 1) $("details").append(rows(i));
  else {
    $("details").className = "result";
    $("details").textContent = tab === 0 ? p.script : p.actors;
  }
}

/* Real Workspace & Co-Create Navigation with Unified Auth Check */
async function enterWorkspace(targetUrl, label = "创作工作台") {
  const dest = targetUrl || "/workspace";
  if (window.FMAuth) {
    await FMAuth.requireOrNavigate(dest, "register");
    return;
  }
  window.location.href = dest;
}

async function initHomeAuthState() {
  if (!window.FMAuth) return;
  await FMAuth.refresh();
  FMAuth.renderHeader("homeHeader", "home");
}
document.addEventListener("DOMContentLoaded", initHomeAuthState);

function openAccessGateModal(question, label) {
  pop(
    "访问验证",
    '<p class="explain">即将进入「' +
      escHtml(label) +
      '」。当前工作台已开启访问保护，请输入验证答案或体验码继续；你也可以关闭弹窗继续浏览首页公开案例。</p>' +
      '<label class="field" for="homeGateInput">' +
      escHtml(question) +
      "</label>" +
      '<input id="homeGateInput" type="text" placeholder="输入验证答案或体验码..." onkeydown="if(event.key===\'Enter\')submitHomeAccessGate()" />' +
      '<div id="homeGateError" class="gate-err"></div>' +
      '<div class="end"><button class="btn outline" onclick="modal.close();document.getElementById(\'examples\').scrollIntoView({behavior:\'smooth\'})">先看公开案例</button><button class="btn orange" id="homeGateBtn" onclick="submitHomeAccessGate()">验证并进入 <svg><use href="#arrow"/></svg></button></div>' +
      '<p class="note">验证状态将保存在安全 HttpOnly Cookie 中，不影响你已有的项目数据与历史记录。</p>',
    "权限验证"
  );
  setTimeout(() => $("homeGateInput")?.focus(), 80);
}

async function submitHomeAccessGate() {
  const input = $("homeGateInput");
  const errEl = $("homeGateError");
  const btn = $("homeGateBtn");
  const answer = (input?.value || "").trim();
  if (!answer) {
    if (errEl) errEl.textContent = "请先输入答案或体验码";
    input?.focus();
    return;
  }
  if (btn) btn.disabled = true;
  if (errEl) errEl.textContent = "";
  try {
    const res = await fetch("/api/access/verify", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ answer }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      if (errEl) errEl.textContent = data.detail || "回答或体验码不对哦，再试试～";
      input?.select();
      return;
    }
    showToast("验证通过，正在进入工作台…");
    window.location.href = pendingWorkspaceUrl;
  } catch (err) {
    if (errEl) errEl.textContent = "网络异常：" + err.message;
  } finally {
    if (btn) btn.disabled = false;
  }
}

/* Feedback Module — Frontend interaction & API client wrapper (honestly marks backend API as not yet implemented) */
const FEEDBACK_ENDPOINT = "/api/feedback";

async function submitFeedbackRequest(payload) {
  // Placeholder client wrapper for future POST /api/feedback endpoint.
  // Backend persistence is not yet implemented; return an explicit unsubmitted state.
  return {
    submitted: false,
    endpoint: FEEDBACK_ENDPOINT,
    reason: "当前项目尚未接入后端需求提交接口（待实现 POST /api/feedback），需求内容暂未上传至服务器。",
    payload,
  };
}

function feedback() {
  enterWorkspace("/cocreate", "共创空间");
}

async function makeIdea() {
  const q = $("issue").value.trim();
  if (!q) {
    $("issue").focus();
    $("result").textContent = "先描述一下你遇到的困难吧。";
    $("resultActions").style.display = "none";
    if ($("feedbackWarn")) $("feedbackWarn").style.display = "none";
    return;
  }
  const payload = {
    category: $("kind").value,
    issue: q,
    frequency: $("freq").value,
    join_beta: $("beta").checked,
  };
  const resp = await submitFeedbackRequest(payload);
  const warn = $("feedbackWarn");
  if (warn && !resp.submitted) {
    warn.textContent = "提示：" + resp.reason + "你可以直接复制或导出下方整理好的需求内容。";
    warn.style.display = "block";
  }
  $("result").textContent =
    "FrameMind 功能建议\n\n创作方向　" +
    payload.category +
    "\n实际困难　" +
    payload.issue +
    "\n出现频率　" +
    payload.frequency +
    "\n参与测试　" +
    (payload.join_beta ? "愿意" : "暂不参与");
  $("resultActions").style.display = "flex";
  $("result").scrollIntoView({ behavior: "smooth", block: "nearest" });
}

async function clip(text) {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    const a = document.createElement("textarea");
    a.value = text;
    a.style.position = "fixed";
    a.style.left = "-9999px";
    (modal.open ? $("mb") : document.body).append(a);
    a.select();
    let ok = false;
    try {
      ok = document.execCommand("copy");
    } catch {}
    a.remove();
    return ok;
  }
}

async function copyResult() {
  const ok = await clip($("result").textContent);
  const b = $("resultActions").querySelector("button");
  b.textContent = ok ? "已复制 ✓" : "请选中文字复制";
  setTimeout(() => {
    if (b.isConnected) b.textContent = "复制内容";
  }, 1800);
}

function exportText() {
  const url = URL.createObjectURL(
    new Blob(["\ufeff" + $("result").textContent], { type: "text/plain;charset=utf-8" })
  );
  const a = document.createElement("a");
  a.href = url;
  a.download = "FrameMind_需求建议.txt";
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1500);
}

document.addEventListener("visibilitychange", () => {
  if (document.hidden) pause();
});
document.addEventListener("keydown", (e) => {
  if (e.key === " " && wide.open && e.target.tagName !== "BUTTON") {
    e.preventDefault();
    togglePlay();
  }
});
