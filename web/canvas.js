"use strict";
const stage = $("stage"),
  paper = $("paper"),
  overlay = $("overlay");
let scale = 1,
  offsetX = 0,
  offsetY = 0,
  drag = null,
  space = false,
  pendingBox = null,
  annotations = true;
const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));
function fitScale() {
  const padding = stage.clientWidth < 510 ? 92 : 116;
  return Math.min(
    (stage.clientWidth - padding) / current.width,
    (stage.clientHeight - 108) / current.height,
  );
}
// Pan only translates the existing layers. Reflow captions only at a new scale.
function positionPaper() {
  const w = current.width * scale,
    h = current.height * scale;
  offsetX = clamp(offsetX, 32 - w, stage.clientWidth - 50);
  offsetY = clamp(offsetY, 32 - h, stage.clientHeight - 32);
  paper.style.transform = `translate3d(${offsetX}px,${offsetY}px,0)`;
}
function captionEdge(el, b) {
  el.classList.toggle(
    "edge",
    (current.width - b.x) * scale < 130 && b.width * scale < 130,
  );
}
function transform() {
  if (!current) return;
  positionPaper();
  paper.style.width = current.width * scale + "px";
  paper.style.height = current.height * scale + "px";
  $("actual").textContent = Math.round(scale * 100) + "%";
  current.boxes.forEach((b, i) => {
    const el = overlay.children[i];
    if (el) captionEdge(el, b);
  });
}
let wheelFrame = 0;
function finishZoom() {
  if (!wheelFrame) return;
  cancelAnimationFrame(wheelFrame);
  wheelFrame = 0;
  transform();
}
function resetView() {
  cancelAnimationFrame(wheelFrame);
  wheelFrame = 0;
  hideGuide();
  if (!current) return;
  scale = fitScale();
  offsetX = (stage.clientWidth - current.width * scale) / 2 - 16;
  offsetY = (stage.clientHeight - current.height * scale) / 2;
  transform();
}
new ResizeObserver(resetView).observe(stage);
function zoomTo(
  value,
  x = stage.clientWidth / 2,
  y = stage.clientHeight / 2,
  defer = false,
) {
  if (!current || drag || pendingBox) return;
  const target = clamp(
    value,
    Math.min(fitScale() / 3, 1),
    Math.max(8, fitScale() * 4),
  );
  offsetX = x - ((x - offsetX) * target) / scale;
  offsetY = y - ((y - offsetY) * target) / scale;
  scale = target;
  hideGuide();
  if (defer) wheelFrame ||= requestAnimationFrame(finishZoom);
  else transform();
  if (!$("picker").hidden) closePicker();
}
stage.addEventListener(
  "wheel",
  (e) => {
    e.preventDefault();
    const bounds = stage.getBoundingClientRect();
    zoomTo(
      scale * (e.deltaY < 0 ? 1.15 : 1 / 1.15),
      e.clientX - bounds.left,
      e.clientY - bounds.top,
      true,
    );
  },
  { passive: false },
);
$("plus").onclick = () => zoomTo(scale * 1.25);
$("minus").onclick = () => zoomTo(scale / 1.25);
$("actual").onclick = () => zoomTo(1);
$("fit").onclick = resetView;
function place(el, b) {
  Object.assign(el.style, {
    left: (100 * b.x) / current.width + "%",
    top: (100 * b.y) / current.height + "%",
    width: (100 * b.width) / current.width + "%",
    height: (100 * b.height) / current.height + "%",
  });
}
function renderCanvas() {
  overlay.replaceChildren();
  hideGuide();
  if (!current) return;
  current.boxes.forEach((b, i) => {
    const c = findClass(b.class_id);
    const el = document.createElement("div");
    el.dataset.index = i;
    el.className = "rect" + (i === selected ? " selected" : "");
    el.style.setProperty("--mark", c.color);
    place(el, b);
    captionEdge(el, b);
    const caption = document.createElement("span");
    caption.textContent = c.name;
    el.append(caption);
    if (i === selected) {
      for (const dir of ["nw", "n", "ne", "e", "se", "s", "sw", "w"]) {
        const handle = document.createElement("i");
        handle.dataset.dir = dir;
        Object.assign(handle.style, {
          left: dir.includes("w") ? "0" : dir.includes("e") ? "100%" : "50%",
          top: dir.includes("n") ? "0" : dir.includes("s") ? "100%" : "50%",
          cursor: dir + "-resize",
        });
        el.append(handle);
      }
    }
    overlay.append(el);
  });
  if (pendingBox) {
    const el = document.createElement("div");
    el.className = "rect pending";
    el.style.setProperty("--mark", "#855cff");
    place(el, pendingBox);
    overlay.append(el);
  }
}
function showBoxes(show) {
  annotations = show;
  overlay.classList.toggle("muted", !show);
  $("visibility").setAttribute(
    "aria-label",
    show ? "Hide annotations" : "Show annotations",
  );
  $("visibility").title = show
    ? "Hide annotations (H)"
    : "Show annotations (H)";
  $("visibility").classList.toggle("toolActive", !show);
}
$("visibility").onclick = () => {
  if (!pendingBox) showBoxes(!annotations);
};
function selectBox(i) {
  closePicker();
  selected = i;
  tool = "pointer";
  tab("objects");
  regions();
  if (i >= 0)
    $("regions").querySelector(".chosen")?.scrollIntoView({ block: "nearest" });
}
function setTool(value) {
  if (!current) return;
  cancelDrag();
  closePicker();
  selected = -1;
  tool = value;
  if (value === "box") {
    showBoxes(true);
    tab("objects");
  }
  labels();
  regions();
}
for (const id of ["pointer", "box", "pan"]) $(id).onclick = () => setTool(id);
function closePicker() {
  const redraw = !!pendingBox;
  pendingBox = null;
  $("picker").hidden = true;
  if (redraw) renderCanvas();
}
function pick(x, y) {
  const box = $("picker"),
    bounds = stage.getBoundingClientRect();
  box.hidden = false;
  $("pickSearch").value = "";
  options();
  const left = x - bounds.left,
    top = y - bounds.top;
  box.style.left =
    clamp(left + 12, 4, bounds.width - box.offsetWidth - 6) + "px";
  box.style.top = clamp(top, 4, bounds.height - box.offsetHeight - 6) + "px";
  $("pickSearch").focus({ preventScroll: true });
}
function options() {
  const name = $("pickSearch").value.trim(),
    query = name.toLowerCase();
  const list = $("choices");
  list.replaceChildren();
  dataset.classes.forEach((c, i) => {
    if (!c.name.toLowerCase().includes(query)) return;
    const b = classButton(c, i, () => choose(c));
    b.className = "choice";
    list.append(b);
  });
  if (name && !dataset.classes.some((c) => c.name.toLowerCase() === query)) {
    const b = button("Create “" + name + "”", async () => {
      const key = dataset.id;
      const original = pendingBox,
        target = current.id;
      b.disabled = true;
      try {
        const classes = await api("datasets/" + key + "/classes", "POST", {
          name,
        });
        if (dataset.id !== key) return;
        dataset.classes = classes;
        labels();
        if (
          current.id === target &&
          pendingBox === original &&
          !$("picker").hidden
        )
          choose(classes.at(-1));
      } catch (e) {
        notice(e.message, true);
        b.disabled = false;
      }
    });
    b.className = "choice";
    list.append(b);
  }
}
$("pickSearch").oninput = options;
$("pickSearch").onkeydown = (e) => {
  if (e.key === "Enter") {
    e.preventDefault();
    $("choices").firstElementChild?.click();
    e.stopPropagation();
  }
  if (e.key === "ArrowDown") {
    $("choices").firstElementChild?.focus();
    e.preventDefault();
  }
  if (!e.target.value && /^[1-9]$/.test(e.key) && dataset.classes[+e.key - 1]) {
    e.preventDefault();
    choose(dataset.classes[+e.key - 1]);
    e.stopPropagation();
  }
};
$("cancelPick").onclick = closePicker;
function point(e) {
  const b = paper.getBoundingClientRect();
  return {
    x: clamp(Math.round((e.clientX - b.left) / scale), 0, current.width),
    y: clamp(Math.round((e.clientY - b.top) / scale), 0, current.height),
  };
}
function cancelDrag() {
  hideGuide();
  if (!drag) return;
  drag = null;
  stage.classList.remove("panning");
  renderCanvas();
}
stage.onpointerdown = (e) => {
  if (!current || drag || e.button > 1) return;
  finishZoom();
  hideGuide();
  e.preventDefault();
  document.activeElement.blur();
  if (!$("picker").hidden) {
    closePicker();
    return;
  }
  const hit = e.target.closest(".rect");
  const draw = (tool === "box") !== !!(e.ctrlKey || e.metaKey);
  let type = "pan",
    index = -1,
    origin;
  if (!space && tool !== "pan" && e.button === 0) {
    if (
      hit &&
      (hit.classList.contains("selected") ||
        !draw ||
        e.target.tagName === "SPAN")
    ) {
      index = +hit.dataset.index;
      origin = current.boxes[index];
      type = e.target.dataset.dir || "move";
      selectBox(index);
      if (e.target.tagName === "SPAN") {
        pick(e.clientX, e.clientY);
        return;
      }
    } else if (draw && paper.contains(e.target)) {
      type = "draw";
      if (!annotations) showBoxes(true);
      if (mode !== "objects" || selected >= 0) {
        selected = -1;
        tab("objects");
        regions();
      }
    } else if (selected >= 0) selectBox(-1);
  }
  const geometry = {
    pointer: e.pointerId,
    start: point(e),
    pageX: e.clientX,
    pageY: e.clientY,
    offsetX,
    offsetY,
    type,
    hitIndex: hit ? +hit.dataset.index : -1,
    origin,
    index,
  };
  if (type === "draw") {
    const el = document.createElement("div");
    el.className = "rect pending";
    el.style.setProperty("--mark", findClass(active)?.color || "#855cff");
    overlay.append(el);
    geometry.el = el;
  } else if (index >= 0) geometry.el = overlay.children[index];
  else stage.classList.add("panning");
  drag = geometry;
  stage.setPointerCapture(e.pointerId);
};
// Retain the latest event per frame. Always commit the exact release position.
let pointerFrame = 0,
  lastMove;
const guide = $("guide");
function hideGuide() {
  cancelAnimationFrame(pointerFrame);
  pointerFrame = 0;
  lastMove = null;
  if (!guide.hidden) guide.hidden = true;
}
stage.onpointermove = (e) => {
  if (!current || (drag && drag.pointer !== e.pointerId)) return;
  if (
    !drag &&
    (space || tool !== "box" || pendingBox || !paper.contains(e.target))
  ) {
    hideGuide();
    return;
  }
  lastMove = e;
  pointerFrame ||= requestAnimationFrame(() => {
    pointerFrame = 0;
    move(lastMove);
    lastMove = null;
  });
};
function move(e) {
  if (!current) return;
  if (drag?.type === "pan") {
    offsetX = drag.offsetX + e.clientX - drag.pageX;
    offsetY = drag.offsetY + e.clientY - drag.pageY;
    positionPaper();
    return;
  }
  const p = point(e);
  if (!space && tool === "box" && !pendingBox) {
    if (guide.hidden) guide.hidden = false;
    guide.style.setProperty("--x", Math.round(p.x * scale) + "px");
    guide.style.setProperty("--y", Math.round(p.y * scale) + "px");
  }
  if (!drag) return;
  const { type, origin: b, start } = drag;
  if (type === "draw") {
    drag.box = {
      x: Math.min(p.x, start.x),
      y: Math.min(p.y, start.y),
      width: Math.abs(p.x - start.x),
      height: Math.abs(p.y - start.y),
      class_id: active,
      text: "",
    };
  } else {
    const dx = p.x - start.x,
      dy = p.y - start.y;
    if (type === "move") {
      drag.box = {
        ...b,
        x: clamp(b.x + dx, 0, current.width - b.width),
        y: clamp(b.y + dy, 0, current.height - b.height),
      };
    } else {
      const x = type.includes("w")
        ? clamp(b.x + dx, 0, b.x + b.width - 1)
        : b.x;
      const y = type.includes("n")
        ? clamp(b.y + dy, 0, b.y + b.height - 1)
        : b.y;
      const right = type.includes("e")
        ? clamp(b.x + b.width + dx, b.x + 1, current.width)
        : b.x + b.width;
      const bottom = type.includes("s")
        ? clamp(b.y + b.height + dy, b.y + 1, current.height)
        : b.y + b.height;
      drag.box = { ...b, x, y, width: right - x, height: bottom - y };
    }
  }
  place(drag.el, drag.box);
}
stage.onpointerleave = () => {
  if (!drag) hideGuide();
};
stage.onpointercancel = cancelDrag;
stage.onpointerup = (e) => {
  if (!drag || e.pointerId !== drag.pointer) return;
  hideGuide();
  move(e);
  const { type, origin, box, index, hitIndex } = drag;
  drag = null;
  stage.classList.remove("panning");
  if (type === "pan") return;
  if (type === "draw") {
    if (box.width <= 1 || box.height <= 1) {
      if (hitIndex >= 0) selectBox(hitIndex);
      else renderCanvas();
      return;
    }
    if (active === null) {
      pendingBox = box;
      renderCanvas();
      pick(e.clientX, e.clientY);
      return;
    }
    checkpoint();
    current.boxes.push(box);
    changed();
  } else if (["x", "y", "width", "height"].some((k) => origin[k] !== box[k])) {
    checkpoint();
    current.boxes[index] = box;
    changed();
  }
  regions();
};
window.addEventListener("keydown", (e) => {
  if (loading || document.querySelector("dialog[open]")) return;
  const key = e.key.toLowerCase(),
    mod = e.ctrlKey || e.metaKey;
  if (key === "escape") {
    if (
      !drag &&
      $("picker").hidden &&
      tool === "box" &&
      !e.target.matches("input,textarea,select")
    )
      active = null;
    cancelDrag();
    closePicker();
    selected = -1;
    labels();
    regions();
    document.activeElement.blur();
    return;
  }
  if (drag) return;
  if (mod && key === "s") {
    e.preventDefault();
    $("save").click();
    return;
  }
  if (
    e.target.matches("input:not([type=checkbox]),select,textarea") ||
    !$("picker").hidden ||
    e.altKey
  )
    return;
  if (mod) {
    if (key === "z" || key === "y") {
      e.preventDefault();
      undo(key === "z" && !e.shiftKey);
    }
    if (key === "d" && selected >= 0) {
      e.preventDefault();
      const b = current.boxes[selected];
      checkpoint();
      selected =
        current.boxes.push({
          ...b,
          x: Math.min(b.x + 10, current.width - b.width),
          y: Math.min(b.y + 10, current.height - b.height),
        }) - 1;
      changed();
      regions();
    }
    return;
  }
  if (key === "?") {
    $("keys").click();
    return;
  }
  if (!current) return;
  if (key === " ") {
    if (e.target.matches("input[type=checkbox],button:focus-visible")) return;
    e.preventDefault();
    space = true;
    stage.dataset.tool = "pan";
    hideGuide();
    return;
  }
  if (
    key === "enter" &&
    e.target.tagName === "BUTTON" &&
    e.target.matches(":focus-visible")
  )
    return;
  if (key === "!") {
    zoomTo(1);
    return;
  }
  if (/^[1-9]$/.test(key) && mode !== "ocr") {
    const c = dataset.classes[+key - 1];
    if (c) choose(c);
    return;
  }
  const actions = {
    d: "pointer",
    b: "box",
    h: "visibility",
    o: "scan",
    r: "repeat",
    arrowleft: "prev",
    arrowright: "next",
    enter: "done",
    delete: "remove",
    backspace: "remove",
    0: "fit",
    "+": "plus",
    "=": "plus",
    "-": "minus",
  };
  if (actions[key]) {
    e.preventDefault();
    $(actions[key]).click();
  }
});
function releaseSpace() {
  space = false;
  controls();
}
window.addEventListener("keyup", (e) => {
  if (e.key === " ") releaseSpace();
});
window.addEventListener("blur", () => {
  releaseSpace();
  if (drag) cancelDrag();
});

const params = new URLSearchParams(location.search);
const resume = JSON.parse(sessionStorage.getItem("studioPosition") || "[]");
const initial = params.has("dataset")
  ? [Number(params.get("dataset")), Number(params.get("image"))]
  : resume;
$("back").hidden = location.pathname === "/";
$("back").onclick = () =>
  run(() => {
    location.href = dataset ? "/#/project/" + dataset.id + "/dataset" : "/";
  });
run(() => refresh(...initial));
// A pointer click on a tool should not capture Enter after a number shortcut.
document.addEventListener("click", (event) => {
  if (
    event.detail &&
    document.activeElement === event.target.closest("button")
  ) {
    document.activeElement.blur();
  }
});
