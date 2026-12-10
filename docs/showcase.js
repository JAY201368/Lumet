"use strict";

const VIEWS = [
  {
    id: "grading",
    label: "单图暗房调色",
    image: "assets/studio-grading.png",
    ready: false,
    note: "单图暗房视图，加载 NEF，开启自然格调与双层 LUT。",
  },
  {
    id: "split",
    label: "分屏原图对比",
    image: "assets/studio-split.png",
    ready: false,
    note: "同一张照片开启分屏，保留原图与调色结果的分割线。",
  },
  {
    id: "grid",
    label: "网格检片",
    image: "assets/studio-grid.png",
    ready: false,
    note: "导入多张照片，显示网格和底部队列状态栏。",
  },
  {
    id: "lut",
    label: "33³ LUT 库",
    image: "assets/studio-lut-library.png",
    ready: false,
    note: "打开 LUT 库，显示收藏和默认照片格调。",
  },
];

// With one PNG, put two complete, equal-width photos side by side, export first.
const COMPARISON = {
  image: "assets/compare-original.png",
  ready: false,
  reference: "assets/compare-lumix.png",
  referenceReady: false,
};

function loadImage(path, alt) {
  return new Promise((resolve, reject) => {
    const image = new Image();
    image.alt = alt;
    image.onload = () => resolve(image);
    image.onerror = reject;
    image.src = path;
  });
}

function initStudioViews() {
  const frame = document.querySelector("#studio-frame");
  const group = document.querySelector("#view-switch");
  const buttons = [...group.querySelectorAll("button")];
  const placeholder = document.querySelector("#studio-placeholder");
  const path = document.querySelector("#studio-image-path");
  const note = document.querySelector("#studio-image-note");
  const meta = document.querySelector("#studio-image-meta");
  const imageButton = document.querySelector("#studio-image");
  const dialog = document.querySelector("#studio-zoom");
  const zoomImage = document.querySelector("#zoom-image");

  async function showView(view) {
    frame.dataset.layout = view.id;
    for (const button of buttons) {
      button.setAttribute("aria-pressed", String(button.dataset.view === view.id));
    }
    placeholder.hidden = false;
    imageButton.hidden = true;
    imageButton.replaceChildren();
    path.textContent = `docs/${view.image}`;
    note.textContent = view.note;
    meta.textContent = `${view.label}布局示意 · 建议 2800×1800`;
    if (!view.ready) return;

    try {
      const image = await loadImage(view.image, `Lumet Studio · ${view.label}实机截图`);
      if (frame.dataset.layout !== view.id) return;
      imageButton.replaceChildren(image);
      imageButton.hidden = false;
      placeholder.hidden = true;
      meta.textContent = `${view.label}实机截图 · 点击放大`;
    } catch {
      if (frame.dataset.layout === view.id) meta.textContent = "截图加载失败，请核对素材路径。";
    }
  }

  for (const button of buttons) {
    const view = VIEWS.find((entry) => entry.id === button.dataset.view);
    button.addEventListener("click", () => showView(view));
  }
  imageButton.addEventListener("click", () => {
    zoomImage.replaceChildren(imageButton.firstElementChild.cloneNode());
    dialog.showModal();
  });
  dialog.addEventListener("close", () => zoomImage.replaceChildren());
  group.hidden = false;
  showView(VIEWS[0]);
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

async function initComparison() {
  const frame = document.querySelector("#comparison-frame");
  const divider = document.querySelector("#comparison-divider");
  const grip = document.querySelector("#comparison-grip");
  const status = document.querySelector("#comparison-status");

  divider.addEventListener("input", () => {
    const value = `${divider.value}%`;
    frame.style.setProperty("--split", value);
    divider.setAttribute("aria-valuetext", value);
  });
  grip.hidden = false;
  divider.hidden = false;

  if (!COMPARISON.ready) return;

  try {
    const [exportPhoto, referencePhoto] = await Promise.all([
      loadImage(COMPARISON.image, ""),
      loadImage(COMPARISON.referenceReady ? COMPARISON.reference : COMPARISON.image, ""),
    ]);
    const photoWidth = COMPARISON.referenceReady ? exportPhoto.naturalWidth : exportPhoto.naturalWidth / 2;
    if (!COMPARISON.referenceReady) {
      exportPhoto.classList.add("comparison-pair");
      referencePhoto.classList.add("comparison-pair");
    }
    frame.style.aspectRatio = `${photoWidth} / ${exportPhoto.naturalHeight}`;
    document.querySelector("#export-layer").replaceChildren(exportPhoto);
    document.querySelector("#reference-layer").replaceChildren(referencePhoto);
    document.querySelector("#comparison-message").hidden = true;
    frame.classList.add("has-photos");
    status.textContent = "左右拖动或用方向键查看同一位置。";
  } catch {
    status.textContent = "对照照片加载失败，请核对素材路径。";
  }
}

initStudioViews();
initPipeline();
initComparison();
