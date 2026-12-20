"use strict";
const $ = (id) => document.getElementById(id);
const icons = {
  upload: "M12 16V4M7 9l5-5 5 5M4 16v4h16v-4",
  download: "M12 3v12m-5-5 5 5 5-5M4 16v4h16v-4",
  left: "M15 5l-7 7 7 7",
  right: "M9 5l7 7-7 7",
  plus: "M12 4v16M4 12h16",
  minus: "M4 12h16",
  collapse: "M4 4h16v16H4zM9 4v16m7-11-3 3 3 3",
  expand: "M4 4h16v16H4zM9 4v16m4-11 3 3-3 3",
  search: "M16 16l5 5M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 0 1 15 0",
  eye: "M2 12q10-15 20 0-10 15-20 0M15 12a3 3 0 1 1-6 0 3 3 0 0 1 6 0",
  terminal: "M4 6l6 6-6 6m9 0h7",
  keyboard:
    "M2 5h20v14H2zM6 9h.1M10 9h.1M14 9h.1M18 9h.1M6 12h.1M10 12h.1M14 12h.1M18 12h.1M8 15h8",
  box: "M3 3h4v4H3zM17 3h4v4h-4zM3 17h4v4H3zM17 17h4v4h-4zM7 5h10M5 7v10m2 2h10m2-2V7",
  pointer: "M5 3l15 10-7 1-4 7z",
  hand: "M7 13V6a1.5 1.5 0 0 1 3 0v5-7a1.5 1.5 0 0 1 3 0v7-6a1.5 1.5 0 0 1 3 0v7-4a1.5 1.5 0 0 1 3 0v7q0 6-6 6h-1q-3 0-5-3l-4-6q-1-3 2-1z",
  scan: "M3 8V3h5m8 0h5v5m0 8v5h-5m-8 0H3v-5m4-7h10m-10 5h8",
  undo: "M9 5L3 11l6 6M3 11h11q7 0 7 8",
  redo: "M15 5l6 6-6 6m6-6H10q-7 0-7 8",
  trash: "M3 6h18M9 6V3h6v3M6 6l1 15h10l1-15M10 10v7m4-7v7",
  fit: "M3 8V3h5m8 0h5v5m0 8v5h-5m-8 0H3v-5m5-8h8v8H8z",
  close: "M6 6l12 12M6 18L18 6",
  shield: "M12 2l8 3v6q0 7-8 11-8-4-8-11V5zM8 11l3 3 5-5",
};
function icon(el, id) {
  el.insertAdjacentHTML(
    "afterbegin",
    '<svg aria-hidden="true" viewBox="0 0 24 24"><path d="' +
      icons[id] +
      '"/></svg>',
  );
}
document
  .querySelectorAll("[data-icon]")
  .forEach((el) => icon(el, el.dataset.icon));
let dataset,
  current,
  draft,
  active = null,
  selected = -1,
  mode = "objects",
  tool = "box",
  loading = false,
  timer;
const findClass = (id) => dataset?.classes.find((c) => c.id === id);
const narrow = matchMedia("(max-width:690px)");
function panel(open) {
  document.body.classList.toggle("collapsed", !open);
}
$("collapse").onclick = () => panel(false);
$("expand").onclick = () => panel(true);
narrow.onchange = () => panel(!narrow.matches);
panel(!narrow.matches);
function notice(message, error = false) {
  clearTimeout(timer);
  $("message").textContent = message;
  $("message").classList.toggle("error", error);
  $("message").hidden = false;
  timer = setTimeout(() => ($("message").hidden = true), error ? 8500 : 2600);
}
function button(text, handler) {
  const b = document.createElement("button");
  b.textContent = text;
  b.onclick = handler;
  return b;
}
async function api(path, method = "GET", data) {
  const headers = { "X-Studio": "1" };
  const form = data instanceof FormData;
  if (data && !form) headers["Content-Type"] = "application/json";
  const res = await fetch("/api/" + path, {
    method,
    headers,
    body: form ? data : JSON.stringify(data),
  });
  if (!res.ok) {
    const detail = (await res.json().catch(() => ({}))).detail;
    throw new Error(
      typeof detail === "string"
        ? detail
        : res.status === 413
          ? "Image exceeds 20 MiB."
          : "Request failed (" + res.status + "). Check your input.",
    );
  }
  return res.json();
}
// Only one PUT may be in flight. Changes made during a save use its returned revision.
let pending = false,
  saving = null,
  saveTimer,
  lastEdit = "",
  lastTime = 0;
const past = [],
  future = [];
function saveStatus(value, failed = false) {
  $("state").textContent = value;
  $("save").disabled = !pending;
  $("save").classList.toggle("error", failed);
}
function fields() {
  const { boxes, labels, reviewed, transcript } = current;
  return { boxes, labels, reviewed, transcript };
}
function checkpoint(key = "") {
  const now = Date.now();
  if (!key || key !== lastEdit || now - lastTime > 900) {
    past.push(structuredClone(fields()));
    if (past.length > 50) past.shift();
  }
  lastEdit = key;
  lastTime = now;
  future.length = 0;
}
function changed() {
  pending = true;
  saveStatus("Saving…");
  clearTimeout(saveTimer);
  saveTimer = setTimeout(
    () => flush().catch((e) => notice(e.message, true)),
    400,
  );
  controls();
}
async function flush() {
  clearTimeout(saveTimer);
  if (saving) await saving;
  if (!pending) return;
  saving = (async () => {
    while (pending) {
      pending = false;
      saveStatus("Saving…");
      const result = await api("images/" + current.id, "PUT", {
        revision: current.revision,
        ...fields(),
      });
      current.revision = result.revision;
      dataset.images.find((i) => i.id === current.id).reviewed =
        result.reviewed;
      progress();
    }
    saveStatus("Saved");
  })();
  try {
    await saving;
  } catch (e) {
    pending = true;
    saveStatus("Save failed · Retry", true);
    throw e;
  } finally {
    saving = null;
  }
}
window.addEventListener("beforeunload", (e) => {
  if (pending || saving || pendingBox) {
    e.preventDefault();
    e.returnValue = true;
  }
});
async function run(work) {
  if (loading || drag) return;
  if (pendingBox) {
    notice("Choose a class or press Escape to cancel the box.");
    return;
  }
  closePicker();
  loading = true;
  document.body.inert = true;
  return Promise.resolve()
    .then(flush)
    .then(work)
    .catch((e) => notice(e.message, true))
    .finally(() => {
      loading = false;
      document.body.inert = false;
    });
}
function undo(back) {
  if (!current) return;
  const [from, to] = back ? [past, future] : [future, past];
  if (!from.length) return;
  lastEdit = "";
  closePicker();
  to.push(structuredClone(fields()));
  Object.assign(current, from.pop());
  selected = -1;
  $("text").value = current.transcript;
  $("review").checked = current.reviewed;
  showBoxes(true);
  labels();
  regions();
  changed();
}
$("undo").onclick = () => undo(true);
$("redo").onclick = () => undo(false);
$("save").onclick = () => run(() => {});
// Keep a manually reviewed image in its place until the user leaves it.
function visible(keepCurrent = false) {
  const filter = $("filter").value;
  return (dataset?.images || []).filter(
    (i) =>
      filter === "All" ||
      (keepCurrent && i.id === current?.id) ||
      i.reviewed === (filter === "Reviewed"),
  );
}
function progress() {
  const all = dataset?.images || [],
    done = all.filter((i) => i.reviewed).length;
  $("progress").max = all.length || 1;
  $("progress").value = done;
  $("total").textContent = done + " / " + all.length;
  if (current)
    $("images")
      .querySelector(".active")
      ?.classList.toggle("done", current.reviewed);
}
function queue() {
  const items = visible(true),
    pos = items.findIndex((i) => i.id === current?.id);
  $("prev").disabled = pos < 1;
  $("next").disabled = pos < 0 || pos === items.length - 1;
  $("position").textContent = pos + 1 + " / " + items.length;
  const list = $("images");
  // Retain the strip and its decoded thumbnails during normal navigation.
  if (
    list.children.length !== items.length ||
    items.some((i, n) => list.children[n].dataset.id !== String(i.id))
  ) {
    list.replaceChildren(
      ...items.map((i) => {
        const b = button("", () => navigate(i.id));
        b.dataset.id = i.id;
        b.className = "item" + (i.reviewed ? " done" : "");
        b.title = i.name;
        const img = new Image();
        img.alt = i.name;
        img.loading = "lazy";
        img.src = "/api/images/" + i.id + "/file?thumbnail=true";
        b.append(img);
        return b;
      }),
    );
  }
  list.querySelector(".active")?.classList.remove("active");
  const thumb = list.children[pos];
  if (thumb) {
    thumb.classList.add("active");
    thumb.scrollIntoView({ inline: "nearest", block: "nearest" });
  }
  progress();
}
$("images").onwheel = (e) => {
  if (e.deltaY) {
    $("images").scrollLeft += e.deltaY;
    e.preventDefault();
  }
};
async function refresh(id, imageID) {
  const result = await api("datasets");
  $("sets").replaceChildren(
    ...result.datasets.map((d) => new Option(d.name, d.id)),
  );
  $("sets").disabled = !result.datasets.length;
  if (id) $("sets").value = id;
  if (!$("sets").value && result.datasets.length) $("sets").selectedIndex = 0;
  const lang = $("lang").value || "eng";
  $("lang").replaceChildren(...result.languages.map((l) => new Option(l, l)));
  if (result.languages.includes(lang)) $("lang").value = lang;
  if (!result.languages.length) {
    $("lang").hidden = true;
    $("read").textContent = "Tesseract unavailable";
  }
  const data = $("sets").value
    ? await api("datasets/" + $("sets").value)
    : null;
  // Fetch both records before replacing the current editor and its save target.
  const nextID =
    data?.images.find((i) => i.id === imageID)?.id || data?.images[0]?.id;
  const next = nextID ? await api("images/" + nextID) : null;
  if (data?.id !== dataset?.id) {
    active = null;
    mode = "objects";
    tool = "box";
    $("search").value = "";
  }
  dataset = data;
  $("import").disabled = $("newClass").disabled = !data;
  $("filter").value = "All";
  $("export").disabled = !data?.images.length;
  await displayImage(next);
}
function navigate(id) {
  if (id !== current?.id) run(() => openImage(id));
}
function step(delta) {
  const items = visible(true),
    pos = items.findIndex((i) => i.id === current?.id);
  if (items[pos + delta]) navigate(items[pos + delta].id);
}
async function openImage(id) {
  const next = id ? await api("images/" + id) : null;
  await displayImage(next);
}
async function displayImage(next) {
  current = next;
  selected = -1;
  draft = null;
  past.length = future.length = 0;
  lastEdit = "";
  const has = Boolean(current);
  $("paper").hidden = true;
  $("empty").hidden = has;
  const filtered = !has && !!dataset?.images.length;
  $("emptyTitle").textContent = filtered
    ? "No matching images"
    : dataset
      ? "Drop images here"
      : "Create a dataset";
  $("emptyInfo").textContent = filtered
    ? "Change the filter to see more images."
    : dataset
      ? "PNG, JPEG or WebP up to 20 MiB"
      : "Start with your own images and classes.";
  $("start").textContent = filtered
    ? "Show all"
    : dataset
      ? "Choose images"
      : "New dataset";

  $("dimensions").textContent = has
    ? current.width + " × " + current.height
    : "";
  $("text").value = current?.transcript || "";
  $("review").checked = current?.reviewed || false;
  for (const id of [
    "text",
    "pointer",
    "pan",
    "box",
    "fit",
    "actual",
    "minus",
    "plus",
    "review",
    "done",
    "visibility",
  ])
    $(id).disabled = !has;
  $("read").disabled = !has || !$("lang").value;
  $("scan").disabled = !has;
  if (has) {
    $("photo").src = "/api/images/" + current.id + "/file";
    $("photo").alt = current.name;
    try {
      await $("photo").decode();
      $("paper").hidden = false;
    } catch {
      notice(
        "Image unavailable. Use the arrows to choose another image.",
        true,
      );
    }
    sessionStorage.setItem(
      "studioPosition",
      JSON.stringify([dataset.id, current.id]),
    );
  }
  if (location.pathname === "/index.html" && dataset) {
    history.replaceState(
      null,
      "",
      "?dataset=" + dataset.id + "&image=" + (current?.id || ""),
    );
  }
  $("filename").textContent = current?.name || "";
  saveStatus(has ? "Saved" : "");
  queue();
  tab(mode);
  suggestion();
  resetView();
  showBoxes(true);
  regions();
}
$("repeat").onclick = () => {
  if ($("repeat").hidden) return;
  run(async () => {
    const items = visible(true);
    const previous = items[items.findIndex((i) => i.id === current.id) - 1];
    if (
      !previous ||
      previous.width !== current.width ||
      previous.height !== current.height
    ) {
      notice("Repeat needs a previous image with matching dimensions.");
      return;
    }
    const source = await api("images/" + previous.id);
    if (!source.boxes.length) {
      notice("No boxes on the previous image.");
      return;
    }
    checkpoint();
    current.boxes = source.boxes.map((box) => ({ ...box, text: "" }));
    changed();
    showBoxes(true);
    selectBox(-1);
    notice("Copied boxes. Check the positions before marking done.");
  });
};
$("prev").onclick = () => step(-1);
$("next").onclick = () => step(1);
$("filter").onchange = () =>
  run(() => openImage(visible()[0]?.id)).finally(() => {
    if (current && !visible().some((i) => i.id === current.id)) {
      $("filter").value = "All";
      queue();
    }
  });
$("sets").onchange = () =>
  run(() => refresh($("sets").value)).finally(() => {
    $("sets").value = dataset?.id || "";
  });
$("review").onchange = () => {
  checkpoint();
  current.reviewed = $("review").checked;
  changed();
};
$("done").onclick = () =>
  run(async () => {
    const items = visible(true),
      index = items.findIndex((i) => i.id === current.id);
    if (!current.reviewed) {
      checkpoint();
      current.reviewed = true;
      $("review").checked = true;
      changed();
      await flush();
    }
    const next = items[index + 1] || visible().find((i) => !i.reviewed);
    if (next) await openImage(next.id);
    else {
      if (!visible().length) await openImage();
      notice("Review complete");
    }
  });
$("text").oninput = () => {
  checkpoint("text");
  current.transcript = $("text").value;
  changed();
};
function tab(value) {
  mode = value;
  for (const id of ["objects", "tags", "ocr"])
    $(id).setAttribute("aria-pressed", String(mode === id));
  $("classPanel").hidden = mode === "ocr";
  $("objectPanel").hidden = mode !== "objects";
  $("ocrPanel").hidden = mode !== "ocr";
  $("trace").hidden = true;
  if (mode !== "objects") {
    selected = -1;
    tool = "pointer";
  }
  labels();
  controls();
  renderCanvas();
}
for (const id of ["objects", "tags", "ocr"])
  $(id).onclick = () => {
    closePicker();
    if (id === "objects" && mode !== "objects") tool = "box";
    tab(id);
    regions();
  };
function classButton(c, i, action) {
  const b = button("", action);
  const dot = document.createElement("i");
  dot.className = "swatch";
  dot.style.setProperty("--mark", c.color);
  const name = document.createElement("span");
  name.textContent = c.name;
  b.append(dot, name);
  b.title = c.name;
  if (i < 9) {
    const k = document.createElement("kbd");
    k.textContent = i + 1;
    b.append(k);
  }
  return b;
}
function choose(c) {
  if (!current) return;
  if (mode === "tags") {
    checkpoint();
    current.labels = current.labels.includes(c.id)
      ? current.labels.filter((i) => i !== c.id)
      : [...current.labels, c.id];
    changed();
    labels();
  } else {
    active = c.id;
    showBoxes(true);
    if (pendingBox) {
      checkpoint();
      current.boxes.push({ ...pendingBox, class_id: c.id });
      pendingBox = null;
      selected = -1;
      changed();
    } else if (selected >= 0) {
      if (current.boxes[selected].class_id !== c.id) {
        checkpoint();
        current.boxes[selected].class_id = c.id;
        changed();
      }
    } else tool = "box";
    closePicker();
    tab("objects");
    regions();
  }
  if (narrow.matches && mode !== "tags") panel(false);
}
function labels() {
  const list = dataset?.classes || [],
    search = $("search").value.trim().toLowerCase();
  $("labels").replaceChildren();
  for (const [i, c] of list.entries()) {
    if (!c.name.toLowerCase().includes(search)) continue;
    const b = classButton(c, i, () => choose(c));
    b.className = "classRow";
    b.setAttribute(
      "aria-pressed",
      String(
        !!(mode === "tags"
          ? current?.labels.includes(c.id)
          : (current?.boxes[selected]?.class_id ?? active) === c.id),
      ),
    );
    b.disabled = !current;
    $("labels").append(b);
  }
  $("labelHint").textContent = !list.length
    ? "Add a class or draw your first box."
    : !$("labels").children.length
      ? "No matching classes."
      : mode === "tags"
        ? "Applies to this entire image."
        : selected >= 0
          ? "Choose a class to relabel the selection."
          : active !== null && tool === "box"
            ? "Press Esc to choose after drawing."
            : "Pick a class to draw repeated boxes.";
  const previous = $("brush").value;
  $("brush").replaceChildren(...list.map((c) => new Option(c.name, c.id)));
  if (list.some((c) => String(c.id) === previous)) $("brush").value = previous;
  proposalActions();
}
$("search").oninput = labels;
$("search").onkeydown = (e) => {
  if (e.key === "Enter") {
    $("labels").firstElementChild?.click();
    $("search").blur();
  }
};
function removeBox(i) {
  if (i < 0) return;
  checkpoint();
  current.boxes.splice(i, 1);
  selected = -1;
  changed();
  labels();
  regions();
}
$("remove").onclick = () => removeBox(selected);
function regions() {
  const list = $("regions"),
    boxes = current?.boxes || [];
  list.replaceChildren();
  $("boxCount").textContent = boxes.length;
  $("repeat").hidden = !!boxes.length || !current || $("prev").disabled;
  if (!boxes.length) {
    const p = document.createElement("p");
    p.className = "hint";
    p.textContent = current
      ? "Draw a box to add an annotation."
      : "No annotations";
    list.append(p);
  }
  boxes.forEach((b, i) => {
    const row = document.createElement("div");
    row.className = "region row" + (i === selected ? " chosen" : "");
    const c = findClass(b.class_id);
    const focus = classButton(c, 10, () => selectBox(selected === i ? -1 : i));
    focus.querySelector("span").textContent =
      c.name + (b.text ? " · " + b.text : "");
    const remove = button("", () => removeBox(i));
    icon(remove, "trash");
    remove.setAttribute("aria-label", "Delete region " + (i + 1));
    row.onmouseenter = () =>
      $("overlay").children[i]?.classList.add("highlight");
    row.onmouseleave = () =>
      $("overlay").children[i]?.classList.remove("highlight");
    row.append(focus, remove);
    list.append(row);
    if (selected === i) {
      const edit = document.createElement("div");
      edit.className = "editBox";
      const field = document.createElement("input");
      field.value = b.text || "";
      field.maxLength = 2000;
      field.placeholder = "Region text";
      field.setAttribute("aria-label", "Region text");
      field.oninput = () => {
        checkpoint("box" + i);
        b.text = field.value;
        changed();
        focus.querySelector("span").textContent =
          c.name + (b.text ? " · " + b.text : "");
      };
      const dims = document.createElement("small");
      dims.textContent = b.width + " × " + b.height + " px";
      edit.append(field, dims);
      list.append(edit);
    }
  });
  controls();
  renderCanvas();
}
function controls() {
  $("undo").disabled = !past.length;
  $("redo").disabled = !future.length;
  $("remove").disabled = selected < 0;
  for (const id of ["pointer", "box", "pan"])
    $(id).setAttribute("aria-pressed", String(tool === id));
  $("stage").dataset.tool = tool;
  $("toolHint").textContent = !current
    ? ""
    : mode === "tags"
      ? "1–9   Toggle image tags"
      : tool === "box"
        ? (findClass(active)?.name || "Draw, then choose a class") +
          "   ·   B  Box    D  Select"
        : tool === "pan"
          ? "Drag to pan   ·   Scroll to zoom"
          : selected >= 0
            ? "Drag to move   ·   Pull a handle to resize"
            : "Drag to pan   ·   B  Draw a box";
}
function chosenLines() {
  return draft?.lines.filter((line) => !line.excluded) || [];
}
function proposalActions() {
  const count = chosenLines().length;
  const cls = $("brush").selectedOptions[0]?.textContent;
  $("useText").disabled = !count;
  $("useBoxes").disabled = !count || !cls;
  $("useBoxes").textContent = cls
    ? "Add " + count + " " + (count === 1 ? "box" : "boxes") + " as " + cls
    : "Add a class to use boxes";
}
function suggestion() {
  $("suggest").hidden = !draft;
  $("proposal").replaceChildren();
  $("trace").hidden = true;
  for (const line of draft?.lines || []) {
    const row = document.createElement("label"),
      check = document.createElement("input"),
      score = document.createElement("small");
    check.type = "checkbox";
    check.checked = !line.excluded;
    check.onchange = () => {
      line.excluded = !check.checked;
      proposalActions();
    };
    score.textContent = Math.round(line.confidence) + "%";
    if (line.confidence < 65) score.className = "low";
    row.className = "row";
    row.onmouseenter = () => {
      place($("trace"), line);
      $("trace").hidden = false;
    };
    row.onmouseleave = () => ($("trace").hidden = true);
    row.append(check, line.text, score);
    $("proposal").append(row);
  }
  proposalActions();
}
$("brush").onchange = proposalActions;
$("read").onclick = () =>
  run(async () => {
    $("read").disabled = true;
    notice("Reading text locally…");
    try {
      draft = await api(
        "images/" +
          current.id +
          "/ocr?language=" +
          encodeURIComponent($("lang").value),
        "POST",
      );
      if (!draft.lines.length) {
        draft = null;
        notice("No text found.");
      } else notice("Review the suggested text before saving.");
      suggestion();
    } finally {
      $("read").disabled = false;
    }
  });
$("useText").onclick = () => {
  if (
    current.transcript &&
    !confirm("Replace your transcript with the OCR draft?")
  )
    return;
  checkpoint();
  current.transcript = $("text").value = chosenLines()
    .map((line) => line.text)
    .join("\n");
  changed();
};
$("useBoxes").onclick = () => {
  checkpoint();
  current.boxes.push(
    ...chosenLines().map(({ x, y, width, height, text }) => ({
      class_id: +$("brush").value,
      x,
      y,
      width,
      height,
      text,
    })),
  );
  changed();
  regions();
  draft = null;
  suggestion();
  tab("objects");
  showBoxes(true);
  notice("Line boxes added. Select a region to edit it.");
};
$("dismiss").onclick = () => {
  draft = null;
  suggestion();
};
function form(create) {
  if (pendingBox) return;
  closePicker();
  $("form").dataset.mode = create ? "create" : "class";
  $("formTitle").textContent = create ? "New dataset" : "Add class";
  $("classField").hidden = !create;
  $("formError").textContent = "";
  $("name").value = "";
  $("classNames").value = "";
  $("submit").textContent = create ? "Create dataset" : "Add class";
  $("form").showModal();
  $("name").focus();
}
$("create").onclick = () => form(true);
$("newClass").onclick = () => form(false);
$("cancel").onclick = () => $("form").close();
$("form").querySelector("form").onsubmit = async (e) => {
  e.preventDefault();
  const name = $("name").value.trim();
  $("submit").disabled = true;
  $("cancel").disabled = true;
  $("form").oncancel = (e) => e.preventDefault();
  try {
    await flush();
    if ($("form").dataset.mode === "create") {
      const classes = $("classNames")
        .value.split(",")
        .map((s) => s.trim())
        .filter(Boolean);
      const item = await api("datasets", "POST", { name, classes });
      await refresh(item.id);
      if (narrow.matches) panel(false);
    } else {
      dataset.classes = await api(
        "datasets/" + dataset.id + "/classes",
        "POST",
        { name },
      );
      $("search").value = "";
      labels();
      if (current && mode === "objects") choose(dataset.classes.at(-1));
      $("brush").value = dataset.classes.at(-1).id;
      suggestion();
    }
    $("form").close();
  } catch (err) {
    $("formError").textContent = err.message;
  } finally {
    $("submit").disabled = false;
    $("cancel").disabled = false;
    $("form").oncancel = null;
  }
};
function upload(files) {
  if (!dataset || !files.length || $("form").open) return;
  run(async () => {
    let first,
      failed = 0,
      error;
    for (const [i, file] of files.entries()) {
      notice("Importing " + (i + 1) + " / " + files.length);
      const body = new FormData();
      body.append("file", file);
      try {
        const item = await api(
          "datasets/" + dataset.id + "/images",
          "POST",
          body,
        );
        first ??= item.id;
      } catch (err) {
        failed++;
        error = err.message;
      }
    }
    if (first) await refresh(dataset.id, first);
    notice(
      failed
        ? failed + " failed. " + error
        : "Imported " + files.length + " images",
      !!failed,
    );
  });
}
$("import").onclick = () => $("files").click();
$("start").onclick = () => {
  if (dataset?.images.length) {
    $("filter").value = "All";
    $("filter").onchange();
  } else if (dataset) $("files").click();
  else form(true);
};
$("files").onchange = (e) => {
  upload([...e.target.files]);
  e.target.value = "";
};
$("stage").ondragover = (e) => {
  e.preventDefault();
  $("stage").classList.add("drag");
};
$("stage").ondragleave = () => $("stage").classList.remove("drag");
$("stage").ondrop = (e) => {
  e.preventDefault();
  $("stage").classList.remove("drag");
  if (dataset) upload([...e.dataTransfer.files]);
  else notice("Create a dataset first.");
};
$("agents").onclick = () => {
  $("config").textContent = JSON.stringify(
    {
      command: ".venv/bin/python",
      args: ["-m", "backend.studio_mcp", "--port", location.port || "80"],
    },
    null,
    2,
  );
  $("connect").showModal();
};
$("close").onclick = () => $("connect").close();
$("export").onclick = async () => {
  if (loading || pendingBox) return;
  try {
    await flush();
  } catch (e) {
    notice(e.message, true);
    return;
  }
  const path = "datasets/" + dataset.id;
  $("fullExport").href = "/api/" + path + "/export";
  const zipped = $("classifierExport");
  zipped.removeAttribute("href");
  zipped.setAttribute("aria-disabled", "true");
  $("eligibility").textContent = "Checking reviewed images…";
  $("formats").showModal();
  try {
    const result = await api(path + "/classifier");
    if (path !== "datasets/" + dataset.id) return;
    if (result.reason) {
      $("eligibility").textContent = result.reason;
      return;
    }
    zipped.href = "/api/" + path + "/export?folders=true";
    zipped.setAttribute("aria-disabled", "false");
    $("eligibility").textContent = result.count + " reviewed images ready.";
  } catch (error) {
    $("eligibility").textContent = error.message;
  }
};
for (const id of ["fullExport", "classifierExport", "closeFormats"])
  $(id).onclick = () => $("formats").close();
$("keys").onclick = () => $("shortcuts").showModal();
$("closeKeys").onclick = () => $("shortcuts").close();
$("scan").onclick = () => {
  if (!current || pendingBox) return;
  panel(true);
  tab("ocr");
  if (!draft) $("read").click();
};
