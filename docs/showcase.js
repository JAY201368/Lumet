"use strict";

const VIEWS = {
  grading: {
    alt: "Lumet Studio 单图暗房，右侧检查器显示自然格调和 Ektar100 Plady",
    caption: "Nikon Zf NEF · 自然格调 + Ektar100 Plady",
  },
  split: {
    alt: "Lumet Studio 分屏，左侧为原片基准，右侧为当前调色",
    caption: "原片基准与 Ektar100 Plady 调色同屏对比",
  },
  grid: {
    alt: "Lumet Studio 网格中排列同一曝光的 NEF 与兼容 RW2",
    caption: "同一帧的 NEF 与兼容 RW2 · 底部显示队列状态",
  },
  "lut-library": {
    alt: "Lumet Studio LUT 库以两行三列实时预览六款 LUT，包括 Ektar100 Plady",
    caption: "同一张 Nikon Zf NEF · 六款 33³ LUT 同屏预览",
  },
};

function initStudioViews() {
  const group = document.querySelector("#view-switch");
  const buttons = [...group.querySelectorAll("button")];
  const meta = document.querySelector("#studio-image-meta");
  const imageLink = document.querySelector("#studio-image");
  const dialog = document.querySelector("#studio-zoom");
  const zoomImage = document.querySelector("#zoom-image");
  let requestedView;

  for (const button of buttons) {
    button.addEventListener("click", async () => {
      const view = button.dataset.view;
      requestedView = view;
      const path = `assets/studio-${view}.webp`;
      const image = new Image();
      image.alt = VIEWS[view].alt;
      image.src = path;

      try {
        await image.decode();
      } catch {
        if (requestedView === view) meta.textContent = "截图加载失败，请重试。";
        return;
      }
      if (requestedView !== view) return;
      imageLink.replaceChildren(image);
      imageLink.setAttribute("href", path);
      for (const option of buttons) {
        option.setAttribute("aria-pressed", String(option === button));
      }
      meta.textContent = VIEWS[view].caption;
    });
  }
  imageLink.setAttribute("aria-haspopup", "dialog");
  imageLink.addEventListener("click", (event) => {
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    if (!imageLink.firstElementChild.naturalWidth) return;
    event.preventDefault();
    zoomImage.replaceChildren(imageLink.firstElementChild.cloneNode());
    dialog.showModal();
  });
  dialog.addEventListener("close", () => zoomImage.replaceChildren());
  group.hidden = false;
}

function initPipeline() {
  const group = document.querySelector("#pipeline-switch");
  const buttons = [...group.querySelectorAll("button")];

  function showStage(active) {
    for (const button of buttons) {
      const selected = button === active;
      button.setAttribute("aria-pressed", String(selected));
      document.getElementById(button.getAttribute("aria-controls")).hidden = !selected;
    }
  }

  for (const button of buttons) {
    button.addEventListener("click", () => showStage(button));
  }
  showStage(buttons[0]);
  group.hidden = false;
}

function initComparison() {
  const frame = document.querySelector("#comparison-frame");
  const divider = document.querySelector("#comparison-divider");

  function updateSplit() {
    const value = `${divider.value}%`;
    frame.style.setProperty("--split", value);
    divider.setAttribute("aria-valuetext", value);
  }

  divider.addEventListener("input", updateSplit);
  updateSplit();
  document.querySelector("#comparison-grip").hidden = false;
  document.querySelector("#comparison-hint").hidden = false;
  divider.hidden = false;
}

initStudioViews();
initPipeline();
initComparison();
