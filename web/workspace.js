"use strict";
const $ = (id) => document.getElementById(id);
const main = $("content");
const esc = (value) =>
  String(value ?? "").replace(
    /[&<>"']/g,
    (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        c
      ],
  );
const icons = {
  projects: "M3 4h7l2 3h9v13H3z",
  overview: "M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z",
  dataset: "M3 4h18v16H3zM3 17l6-6 4 4 3-3 5 5M15 8h.1",
  upload: "M12 16V3m-5 5 5-5 5 5M3 15v6h18v-6",
  annotate:
    "M3 3h4v4H3zM17 3h4v4h-4zM3 17h4v4H3zM17 17h4v4h-4zM7 5h10M5 7v10m2 2h10m2-2V7",
  classes: "M3 3h9l9 9-9 9-9-9zM8 8h.1",
  versions: "M2 7l10-5 10 5-10 5zM2 12l10 5 10-5M2 17l10 5 10-5",
  models: "M12 2l9 5v10l-9 5-9-5V7zM3 7l9 5 9-5M12 12v10",
  test: "M8 3h8M10 3v7l-7 10q0 1 2 1h14q2 0 2-1l-7-10V3M7 15h10",
  settings:
    "M3 6h4m4 0h10M3 12h10m4 0h4M3 18h4m4 0h10M7 4h4v4H7zM13 10h4v4h-4zM7 16h4v4H7z",
  agents: "M3 4h18v16H3zM7 9l3 3-3 3M13 15h4",
  search: "M17 10a7 7 0 1 1-14 0 7 7 0 0 1 14 0Zm-2 5 6 6",
  plus: "M12 4v16M4 12h16",
};
const icon = (name) =>
  `<svg class="icon" aria-hidden="true" viewBox="0 0 24 24"><path d="${icons[name]}"/></svg>`;
$("connect").insertAdjacentHTML("afterbegin", icon("agents"));
const projectLink = (key, view = "overview") => `#/project/${key}/${view}`;
const editor = (key, id = "") => `/index.html?dataset=${key}&amp;image=${id}`;
const thumb = (id) => `/api/images/${id}/file?thumbnail=true`;
const btn = (href, name, primary = false) =>
  `<a class="btn ${primary ? "primary" : ""}" href="${href}">${name}</a>`;
const title = (heading, description, buttons = "") =>
  `<div class="row title"><div><h1>${esc(heading)}</h1><p>${esc(description)}</p></div><div class="actions">${buttons}</div></div>`;
const empty = (symbol, label, detail, action) =>
  `<div class="card empty">${icon(symbol)}<h2>${label}</h2><p>${detail}</p><div class="actions">${action}</div></div>`;
const stats = (items) =>
  `<div class="metrics">${items.map(([name, n]) => `<div class="card"><span class="muted">${name}</span><strong>${n}</strong></div>`).join("")}</div>`;
const progress = (value, max) =>
  `<progress value="${value}" max="${max || 1}" aria-label="Progress"></progress>`;
const percent = (n) => (n == null ? "N/A" : (100 * n).toFixed(1) + "%");
let timer,
  poll,
  generation = 0,
  busy = false;
function toast(message) {
  clearTimeout(timer);
  $("toast").textContent = message;
  $("toast").hidden = false;
  timer = setTimeout(() => ($("toast").hidden = true), 5000);
}
async function api(path, body, method = "POST") {
  const options = { headers: { "X-Studio": "1" } };
  if (body !== undefined) {
    options.method = method;
    options.body = body instanceof FormData ? body : JSON.stringify(body);
    if (!(body instanceof FormData))
      options.headers["Content-Type"] = "application/json";
  }
  const response = await fetch("/api/" + path, options);
  if (!response.ok) {
    const detail = (await response.json().catch(() => ({}))).detail;
    throw new Error(
      typeof detail === "string"
        ? detail
        : response.status === 413
          ? "Image exceeds 20 MiB."
          : "Check the supplied values and try again.",
    );
  }
  return response.json();
}
function dialog(heading, fields, submit, save) {
  const form = $("dialogForm");
  form.className = "stack";
  form.innerHTML = `<h2>${heading}</h2>${fields}<div role="alert" class="error" id="error"></div><div class="actions"><button type="button" id="cancel">Cancel</button><button class="primary">${submit}</button></div>`;
  $("cancel").onclick = () => $("modal").close();
  form.onsubmit = async (e) => {
    e.preventDefault();
    if (busy) return;
    busy = true;
    e.submitter.disabled = true;
    $("modal").oncancel = (ev) => ev.preventDefault();
    $("cancel").disabled = true;
    try {
      const redirect = await save(Object.fromEntries(new FormData(form)));
      $("modal").close();
      if (redirect) location.hash = redirect;
      else await render();
    } catch (err) {
      $("error").textContent = err.message;
    } finally {
      busy = false;
      e.submitter.disabled = false;
      $("cancel").disabled = false;
      $("modal").oncancel = null;
    }
  };
  $("modal").showModal();
}
function menu(project, view) {
  const link = (key, name, url = projectLink(project?.id, key)) =>
    `<a href="${url}" ${key === view ? 'aria-current="page"' : ""}>${icon(key)}${name}</a>`;
  document.querySelector("nav").innerHTML =
    link("projects", "Projects", "#/projects") +
    (project
      ? `<small>Project</small>${link("overview", "Overview")}${link("upload", "Upload")}${link("dataset", "Dataset")}${link("annotate", "Annotate", editor(project.id, project.images.find((i) => !i.reviewed)?.id))}${link("classes", "Classes")}
<small>Build</small>${link("versions", "Versions")}${link("models", "Train & models")}${link("test", "Test & deploy")}
<small>Manage</small>${link("settings", "Project settings")}`
      : "") +
    link("agents", "Agents & API", "#/agents");
  document.querySelector("nav [aria-current]")?.scrollIntoView({
    block: "nearest",
    inline: "center",
  });
  const heading =
    { test: "Test & deploy", agents: "Agents & API", models: "Train & models" }[
      view
    ] || view[0].toUpperCase() + view.slice(1);
  $("crumb").innerHTML =
    `<a href="#/projects">Workspace</a> / ${project ? `<a href="${projectLink(project.id)}">${esc(project.name)}</a> / ` : ""}<b>${heading}</b>`;
  document.title = heading + " · Vsion Lab";
}
function dashboard(state) {
  const items = state.projects;
  const count = (field) => items.reduce((n, p) => n + (p[field] || 0), 0);
  const total = count("images"),
    done = count("reviewed");
  const runs = items
    .flatMap((p) => (p.recent || []).map((run) => ({ ...run, p })))
    .sort((a, b) => b.id - a.id)
    .slice(0, 4);
  return `<div class="dash">
   <section class="card"><div class="row"><h2>Dataset health</h2><span class="badge">${items.length} project${items.length === 1 ? "" : "s"}</span></div>
   <div class="health"><div class="ring" style="--done:${total ? (360 * done) / total : 0}deg"><b>${total ? Math.round((100 * done) / total) + "%" : "0%"}</b></div>
   <div><h2>${total.toLocaleString()} images</h2><p>${done.toLocaleString()} reviewed</p>${total && done === total ? '<span class="badge good">All reviewed</span>' : total ? `<span class="badge warn">${(total - done).toLocaleString()} pending</span>` : ""}</div></div>
   <div class="row totals"><span><b>${count("boxes")}</b> Boxes</span><span><b>${count("versions")}</b> Versions</span><span><b>${count("models")}</b> Runs</span></div></section>
   <section class="card"><div class="row"><h2>Local resources</h2></div><div id="hardware">Reading…</div></section>
   <section class="card"><div class="row"><h2>Training activity</h2><span id="activeJob" class="badge">Checking</span></div>
   ${runs.length ? runs.map((r) => `<a class="row jobLink" href="${projectLink(r.p.id, "models")}"><span><b>${esc(r.p.name)}</b><small>#${r.id} · ${esc(r.metrics.task)} · v${r.metrics.version}</small></span><span class="badge">${esc(r.status)}</span></a>`).join("") : `<div class="noJobs">${icon("models")}<h3>No training runs yet</h3><p>Create a dataset version to start training.</p></div>`}</section>
  </div>`;
}
function monitor() {
  const el = $("hardware"),
    badge = $("activeJob");
  let active = undefined;
  const gib = (value) => (value / 1073741824).toFixed(1) + " GiB";
  const meter = (name, value, percent) =>
    `<div class="row"><b>${name}</b><span>${value}</span></div><progress aria-label="${name}" value="${Math.min(100, percent)}" max="100"></progress>`;
  async function update() {
    if (!el.isConnected) return;
    try {
      const data = await api("system");
      el.innerHTML =
        meter("CPU · " + data.cores + " threads", data.cpu + "%", data.cpu) +
        meter(
          "Memory",
          gib(data.available) + " available",
          100 - (100 * data.available) / data.memory,
        ) +
        meter(
          "Data drive",
          gib(data.free) + " free",
          100 - (100 * data.free) / data.disk,
        ) +
        `<small>${data.paired} paired LAN workers · Updated ${new Date().toLocaleTimeString()}</small>`;
      if (
        active !== undefined &&
        active !== data.active &&
        el.isConnected &&
        !$("modal").open &&
        !$("search").value
      ) {
        await render();
        return;
      }
      active = data.active;
      badge.textContent = data.active ? "Running #" + data.active : "Idle";
      badge.classList.toggle("good", !!data.active);
    } catch {
      el.textContent = "Host metrics unavailable";
      badge.textContent = "Unknown";
    }
    if (el.isConnected) setTimeout(update, 5000);
  }
  setTimeout(update, 120);
}

function projects(state) {
  const items = state.projects;
  main.innerHTML =
    `<div class="projectTitle"><h1>Projects</h1><button id="new" class="primary">${icon("plus")}New project</button></div>` +
    dashboard(state) +
    `<div class="row"><h2>All projects</h2><label class="projectSearch">${icon("search")}<input type="search" id="search" aria-label="Search projects" placeholder="Search projects"></label></div><div id="projects"></div>`;
  monitor();
  $("new").onclick = () =>
    dialog(
      "New project",
      `<label>Project name<input name="name" required maxlength="90" placeholder="Warehouse inspection" autofocus></label><label>Classes, separated by commas<input name="classes" placeholder="Package, Pallet"></label><small>You can add classes later. Each project starts with a local dataset for boxes, image tags and text.</small>`,
      "Create project",
      async (data) => {
        const project = await api("datasets", {
          name: data.name,
          classes: data.classes
            .split(",")
            .map((c) => c.trim())
            .filter(Boolean),
        });
        return projectLink(project.id, "upload");
      },
    );
  function filter() {
    const visible = items.filter((i) =>
      i.name.toLowerCase().includes($("search").value.trim().toLowerCase()),
    );
    $("projects").innerHTML = visible.length
      ? `<div class="grid">${visible.map((i) => `<div class="card"><a href="${projectLink(i.id)}" class="openProject"><div class="cover">${i.cover ? `<img src="${thumb(i.cover)}" alt="" loading="lazy">` : icon("dataset")}</div><h2>${esc(i.name)}</h2><p>${i.images} images · ${i.classes} classes · ${i.models} run${i.models === 1 ? "" : "s"}</p>${progress(i.reviewed, i.images)}<small>${i.reviewed} of ${i.images} reviewed</small></a><div class="shortcuts"><a href="${projectLink(i.id, "dataset")}">Dataset</a><a href="${i.images ? editor(i.id) : projectLink(i.id, "upload")}">${i.images ? "Annotate" : "Upload"}</a><a href="${projectLink(i.id, "models")}">Models</a></div></div>`).join("")}</div>`
      : empty(
          "projects",
          items.length ? "No matching projects" : "Create your first project",
          items.length
            ? "Try another project name."
            : "Choose New project, then drop in your images.",
          "",
        );
  }
  $("search").oninput = filter;
  filter();
}
const browseButton = (p) => btn(projectLink(p.id, "dataset"), "View dataset");
const uploadButton = (p) =>
  btn(projectLink(p.id, "upload"), icon("upload") + "Upload images");
function tiles(p, items) {
  return `<div class="gallery">${items.map((i) => `<a class="card thumb" href="${editor(p.id, i.id)}"><img alt="" loading="lazy" src="${thumb(i.id)}"><div class="caption"><b>${esc(i.name)}</b><small>${i.width} × ${i.height} · ${i.objects.length} box${i.objects.length === 1 ? "" : "es"}</small><div><span class="badge ${i.reviewed ? "good" : "warn"}">${i.reviewed ? "Reviewed" : "Pending"}</span></div></div></a>`).join("")}</div>`;
}
function distribution(p) {
  const counts = new Map();
  for (const image of p.images)
    for (const id of [...image.labels, ...image.objects])
      counts.set(id, (counts.get(id) || 0) + 1);
  const max = Math.max(1, ...counts.values());
  const unused = p.classes.filter((c) => !counts.has(c.id)).length;
  return (
    (unused
      ? `<p class="badge warn">${unused} unused class${unused === 1 ? "" : "es"}</p>`
      : "") +
    (p.classes
      .map(
        (c) =>
          `<div class="line"><div class="row"><b><i class="dot" style="background:${esc(c.color)}"></i> ${esc(c.name)}</b><span>${counts.get(c.id) || 0}</span></div>${progress(counts.get(c.id) || 0, max)}</div>`,
      )
      .join("") || "<p>Add your first class to start labeling.</p>")
  );
}
function overview(p) {
  const pending = p.images.find((i) => !i.reviewed),
    reviewed = p.images.filter((i) => i.reviewed).length;
  main.innerHTML =
    title(
      p.name,
      p.description || "Project overview",
      uploadButton(p) +
        (p.images.length
          ? btn(
              editor(p.id, pending?.id),
              pending ? "Continue annotating" : "Open editor",
              true,
            )
          : ""),
    ) +
    stats([
      ["Images", p.images.length],
      ["Reviewed", reviewed],
      [
        "Bounding boxes",
        p.images.reduce((sum, i) => sum + i.objects.length, 0),
      ],
      ["With transcript", p.images.filter((i) => i.has_text).length],
    ]) +
    `<div class="split"><div><div class="card"><div class="row"><h2>Review progress</h2><b>${reviewed} / ${p.images.length}</b></div>${progress(reviewed, p.images.length)}<div class="row"><small>${p.images.length - reviewed} awaiting review</small><a href="${projectLink(p.id, "versions")}">Dataset versions →</a></div></div>
<div class="row line"><h2>Recent images</h2>${browseButton(p)}</div>${p.images.length ? tiles(p, p.images.slice(-6).reverse()) : empty("upload", "Add your first images", "Import photos or scans to start labeling.", uploadButton(p))}</div>
<div><div class="card"><div class="row"><h2>Class distribution</h2><a href="${projectLink(p.id, "classes")}">Manage</a></div><small>Boxes and image tags</small>${distribution(p)}</div>
<div class="card stack"><h2>Model development</h2>${btn(projectLink(p.id, "versions"), "Generate a version")}${btn(projectLink(p.id, "models"), "Train a local model")}${btn(projectLink(p.id, "test"), "Test predictions")}</div></div></div>`;
}
function dataset(p) {
  main.innerHTML =
    title(
      "Dataset",
      "Select any image to open it in the editor.",
      uploadButton(p) + btn(projectLink(p.id, "versions"), "Versions", true),
    ) +
    `<div class="row"><div class="actions"><input type="search" id="query" placeholder="Search filenames" aria-label="Search filenames"><select id="status" aria-label="Review state"><option>All images</option><option>Pending</option><option>Reviewed</option><option>With text</option><option>Without labels</option></select><select id="classFilter" aria-label="Filter by class"><option value="">All classes</option>${p.classes.map((c) => `<option value="${c.id}">${esc(c.name)}</option>`).join("")}</select></div><a href="/api/datasets/${p.id}/export">Export all</a></div><div id="results"></div>`;
  let limit = 60;
  function filter() {
    const cid = Number($("classFilter").value),
      q = $("query").value.toLowerCase();
    const items = p.images.filter(
      (i) =>
        i.name.toLowerCase().includes(q) &&
        (!cid || i.labels.includes(cid) || i.objects.includes(cid)) &&
        [
          true,
          !i.reviewed,
          i.reviewed,
          i.has_text,
          !i.labels.length && !i.objects.length,
        ][$("status").selectedIndex],
    );
    $("results").innerHTML =
      `<p>${items.length} images</p>` +
      tiles(p, items.slice(0, limit)) +
      (items.length > limit ? '<button id="more">Load more</button>' : "") +
      (!items.length
        ? empty(
            "dataset",
            "No images here",
            p.images.length
              ? "Try another filter."
              : "Upload images to populate this dataset.",
            uploadButton(p),
          )
        : "");
    if ($("more"))
      $("more").onclick = () => {
        limit += 60;
        filter();
      };
  }
  for (const id of ["query", "status", "classFilter"]) $(id).oninput = filter;
  filter();
}
function upload(p) {
  main.innerHTML =
    title(
      "Upload images",
      "Import local PNG, JPEG or WebP files up to 20 MiB and 25 megapixels each.",
      browseButton(p),
    ) +
    `<div class="card"><div class="drop" id="drop">${icon("upload")}<h2>Drop images here</h2><p>Files stay on this computer. Originals are left untouched.</p><div class="actions"><button id="choose" class="primary">Choose images</button><input type="file" multiple accept="image/jpeg,image/png,image/webp" id="files" hidden></div></div><div id="importState" role="status"></div></div>`;
  const drop = $("drop"),
    state = $("importState"),
    choose = $("choose");
  async function send(files) {
    if (!files.length || choose.disabled) return;
    choose.disabled = true;
    const failures = [];
    let first;
    for (const [n, file] of files.entries()) {
      state.innerHTML = `<p>Importing ${n + 1} of ${files.length}</p>${progress(n, files.length)}`;
      const data = new FormData();
      data.append("file", file);
      try {
        const image = await api("datasets/" + p.id + "/images", data);
        first ??= image.id;
      } catch (err) {
        failures.push(esc(file.name) + " · " + esc(err.message));
      }
    }
    state.innerHTML = `<div class="line row"><b>${files.length - failures.length} imported · ${failures.length} failed</b><div class="actions">${browseButton(p)}${first ? btn(editor(p.id, first), "Start annotating", true) : ""}</div></div><p class="error">${failures.join("<br>")}</p>`;
    choose.disabled = false;
  }
  choose.onclick = () => $("files").click();
  $("files").onchange = (e) => {
    send([...e.target.files]);
    e.target.value = "";
  };
  drop.ondragover = (e) => {
    e.preventDefault();
    drop.classList.add("over");
  };
  drop.ondragleave = () => drop.classList.remove("over");
  drop.ondrop = (e) => {
    e.preventDefault();
    drop.classList.remove("over");
    send([...e.dataTransfer.files]);
  };
}
function classes(p) {
  main.innerHTML =
    title(
      "Classes",
      "Count of saved boxes and image tags per class.",
      '<button class="primary" id="add">+ Add class</button>',
    ) + `<div class="card">${distribution(p)}</div>`;
  $("add").onclick = () =>
    dialog(
      "Add class",
      '<label>Class name<input name="name" required maxlength="60" autofocus></label>',
      "Add class",
      async (data) => {
        await api("datasets/" + p.id + "/classes", data);
      },
    );
}
function settings(p) {
  main.innerHTML =
    title(
      "Project settings",
      "Changes apply to the local project and its dataset.",
    ) +
    `<form id="settings" class="stack card"><label>Project name<input name="name" value="${esc(p.name)}" required maxlength="90"></label><label>Description<textarea name="description" rows="4" maxlength="800">${esc(p.description)}</textarea></label><div class="actions"><button class="primary">Save changes</button></div></form>`;
  $("settings").onsubmit = async (e) => {
    e.preventDefault();
    try {
      await api(
        "datasets/" + p.id,
        Object.fromEntries(new FormData(e.target)),
        "PUT",
      );
      toast("Project saved");
      await render();
    } catch (err) {
      toast(err.message);
    }
  };
}
function versions(p, items) {
  const reviewed = p.images.filter((i) => i.reviewed).length;
  main.innerHTML =
    title(
      "Dataset versions",
      reviewed +
        " reviewed images available. Saved versions keep their original labels.",
      reviewed
        ? '<button id="generate" class="primary">+ Generate version</button>'
        : btn(editor(p.id), "Review images", true),
    ) +
    (items
      .map((v) => {
        const { train = 0, val = 0, test = 0 } = v.counts;
        const exp = "/api/versions/" + v.id + "/export?fmt=";
        return `<div class="card"><div class="row"><div><h2>v${v.id} · ${esc(v.name)}</h2><small>${new Date(v.created).toLocaleString()} · ${v.images} images · ${v.boxes} boxes · Seed ${v.seed}</small></div>${v.tasks.length ? btn(projectLink(p.id, "models") + "/" + v.id, "Train model", true) : ""}</div>
<div class="bar">${[train, val, test].map((n) => `<i style="width:${(100 * n) / v.images}%"></i>`).join("")}</div>
<div class="row"><span>Train ${train}${v.mirror ? " + " + train + " mirrored" : ""} · Validation ${val} · Test ${test}</span><div class="actions">${btn(exp + "native", "Full archive")}${v.boxes ? btn(exp + "yolo", "YOLO") + btn(exp + "coco", "COCO") : ""}</div></div>
${v.tasks.length ? "" : "<p>For training, add boxes or assign one tag per image across at least two classes and generate a new version.</p>"}</div>`;
      })
      .join("") ||
      empty(
        "versions",
        "No versions yet",
        "Versions capture reviewed annotations and split images for reproducible training.",
        browseButton(p),
      ));
  if ($("generate"))
    $("generate").onclick = () =>
      dialog(
        "Generate version",
        `<label>Version name<input name="name" required value="Revision ${items.length + 1}" maxlength="80"></label>
<div class="row"><label>Validation %<input name="validation" type="number" min="0" max="80" required value="20"></label><label>Test %<input name="test" type="number" min="0" max="80" required value="0"></label></div>
<small>The remainder goes to training. Small groups keep at least one training image per tag combination.</small>
<label>Split seed<input name="seed" required type="number" min="0" max="2147483647" value="42"></label>
<label class="check"><input type="checkbox" name="mirror">Add horizontal flips to training only</label>
<small>Avoid mirroring text and directional labels. The export includes all reviewed images, even those with no objects.</small>`,
        "Generate version",
        async (data) => {
          await api("datasets/" + p.id + "/versions", {
            ...data,
            mirror: !!data.mirror,
          });
        },
      );
}
function runs(p, items) {
  return (
    items
      .map((m) => {
        const t = m.metrics,
          ready = ["completed", "stopped"].includes(m.status);
        const status = m.status === "stopped" ? "stopped early" : m.status;
        const action = (id, text) =>
          `<button data-action="${id}" data-id="${m.id}">${text}</button>`;
        return `<div class="card" data-run="${m.id}"><div class="row"><div><h3>#${m.id} · ${esc(m.name)}</h3><small>${new Date(m.created).toLocaleString()} · ${esc(t.target || "cpu")} ${t.target?.startsWith("lan:") ? esc(t.device) : ""}</small></div><span class="badge ${ready ? "good" : "warn"}">${esc(status)}</span></div>
${m.batch_size ? `<small>Batch ${m.batch_size}${t.physical_batch ? " · " + t.physical_batch + " per pass" : ""}</small>` : ""}
${progress(t.epoch, m.epochs)}<p>Epoch ${t.epoch} / ${m.epochs} ${t.loss != null ? " · Loss " + t.loss.toFixed(4) : ""} ${t.steps && m.status !== "training" ? " · " + t.steps + " updates" : ""}</p>
${["accuracy", "precision", "recall"]
  .filter((k) => k in t)
  .map((k) => `<p>Validation ${k} <b>${percent(t[k])}</b></p>`)
  .join("")}
${t.error ? `<p class="error">Training failed (${esc(t.error)}). Check your target, packages, files and free space.</p>` : ""}
${m.status === "paused" && !t.steps ? "<p>Paused before the first update. Resume to start training.</p>" : ""}
<div class="actions">${ready ? btn(projectLink(p.id, "test") + "/" + m.id, "Test model", true) + btn("/api/models/" + m.id + "/weights", "Download weights") : ""}
${["paused", "stopped"].includes(m.status) ? action("resume", "Resume") : ""}
${m.status === "training" ? action("pause", "Pause") + action("stop", "Stop & keep model") : m.status !== "interrupted" ? action("delete", "Delete") : ""}</div></div>`;
      })
      .join("") || "<p>No runs yet.</p>"
  );
}
function models(p, versions, items, selected, targets, gen) {
  const eligible = versions.filter((v) => v.tasks.length);
  const setup = !targets.length
    ? "<p>Install the Studio ML packages or pair a LAN worker.</p>"
    : !eligible.length
      ? `<p>Generate a version with boxes for detection or one tag per image across at least two classes for classification.</p>${btn(projectLink(p.id, "versions"), "View versions")}`
      : `<form id="training" class="stack"><label>Dataset version<select id="version">${eligible.map((v) => `<option value="${v.id}" ${v.id === selected ? "selected" : ""}>v${v.id} · ${esc(v.name)}</option>`).join("")}</select></label>
 <label>Architecture<select id="task"></select></label>
 <label>Epochs<input type="number" id="epochs" value="10" min="1" max="500" required></label>
 <label id="batchLabel" hidden>Images per update<input type="number" id="batchSize" value="1" min="1" max="64" required></label>
 <label id="limitLabel" hidden>Images per pass<select id="microBatch"></select></label>
 <small id="batchHint"></small>
 <small>Random initialization. No pretrained downloads.</small>
 <button class="primary" id="train">Start training</button></form>`;
  const options = targets
    .map((t) => `<option value="${esc(t.id)}">${esc(t.name)}</option>`)
    .join("");
  main.innerHTML =
    title(
      "Train & models",
      "Choose a device, start a run or continue from a checkpoint.",
      btn(projectLink(p.id, "versions"), "Dataset versions"),
    ) +
    `<div class="split trainingLayout"><div><h2>Training history</h2><div id="runs"></div></div>
 <div class="stack" style="align-self:start"><div class="card stack"><h2>Training target</h2>
 <label>Machine & device<select id="target">${options}</select></label>
 <small id="boundary">Training stays on this computer.</small>
 <details><summary>Pair a LAN worker</summary><p>Run the worker from the repo on a trusted machine with the ML packages installed. Replace the IP with its private address. Use a device ID listed by python -m backend.studio_hardware --list.</p>
 <pre>python -m backend.studio_worker --host 192.168.1.20 --device cpu --pair-file worker.vsion-pair</pre>
 <p>Transfer the private pairing file securely. Pairing lasts for this Studio session.</p><label>Import pairing file<input type="file" id="pair" accept=".vsion-pair"></label></details>
 <button id="forget" hidden>Forget selected worker</button></div>
 <div class="card stack"><h2>New training run</h2>${setup}</div></div></div>`;
  const target = $("target");
  if (!targets.some((t) => t.device !== "cpu" && !t.id.startsWith("lan:"))) {
    const help = document.createElement("small");
    help.textContent =
      "No local accelerator detected. Use a compatible PyTorch runtime or pair a LAN worker.";
    $("boundary").after(help);
  }
  const isLan = () => target.value.startsWith("lan:");
  const details = () => targets.find((t) => t.id === target.value);
  const disclosure =
    "Sends training and validation images, class names, task labels and any resume checkpoint to the selected worker. Test images and transcripts stay here.";
  function batchOptions() {
    if (!$("training")) return;
    const max = details()?.max_batch || 1;
    const batch = $("batchSize");
    batch.max = max;
    $("batchLabel").hidden = max === 1;
    if (max === 1) batch.value = 1;
    const size = Math.min(max, Number(batch.value));
    const detection = $("task").value === "detection";
    const limit = $("microBatch");
    const previous = Number(limit.value);
    limit.replaceChildren(
      new Option("Automatic", "0"),
      ...[1, 2, 4, 8, 16, 32].filter((n) => n < size).map((n) => new Option(n, n)),
    );
    if (previous < size && !detection) limit.value = previous;
    $("limitLabel").hidden = size <= 1 || detection;
    $("batchHint").textContent =
      detection && details()?.detection === false
        ? "Detection needs Torchvision on a CPU or CUDA target."
        : size <= 1
          ? "One image per update. Larger batches make fewer updates per epoch."
          : detection
            ? "Detection accumulates gradients one image at a time."
            : "Lower the per-pass limit to save memory without changing the update size. Studio retries smaller passes on a PyTorch memory error.";
  }
  target.onchange = () => {
    batchOptions();
    $("forget").hidden = !isLan();
    $("boundary").textContent = !target.value
      ? "No device available."
      : isLan()
        ? disclosure
        : "Training stays on this computer.";
  };
  target.onchange();
  $("pair").onchange = async (e) => {
    const file = e.target.files[0];
    if (!file) return;
    const data = new FormData();
    data.append("file", file);
    try {
      const result = await api("targets/pair", data);
      if (gen !== generation) return;
      await render();
      if ($("target")) {
        $("target").value = result.target;
        $("target").onchange();
      }
      toast("Worker paired");
    } catch (err) {
      toast(err.message);
      e.target.value = "";
    }
  };
  $("forget").onclick = async () => {
    try {
      await api("targets/" + encodeURIComponent(target.value), {}, "DELETE");
      await render();
    } catch (err) {
      toast(err.message);
    }
  };
  function check(task) {
    if (!details()) throw Error("Select a training target.");
    if ((details().device === "mps" || details().detection === false) && task === "detection")
      throw Error("Detection needs Torchvision on a CPU or CUDA target.");
    return (
      !isLan() || confirm("Train on " + details().name + "? " + disclosure)
    );
  }
  function update(list) {
    if (gen !== generation) return;
    $("runs").innerHTML = runs(p, list);
    const active = list.some((i) => i.status === "training");
    if ($("train")) $("train").disabled = active;
    $("runs").onclick = async (e) => {
      const b = e.target.closest("button[data-action]");
      if (!b) return;
      const { action, id } = b.dataset,
        path = "models/" + id;
      const run = list.find((m) => String(m.id) === id);
      b.disabled = true;
      try {
        if (action === "delete") {
          if (
            !confirm(
              "Delete run #" +
                id +
                ", its weights and resume checkpoint? The dataset and its versions will remain.",
            )
          )
            return;
          await api(path, {}, "DELETE");
        } else if (action === "resume") {
          if (!check(run.metrics.task)) return;
          await api(path + "/resume", { target: target.value });
        } else {
          await api(path + "/stop?keep=" + (action === "stop"), {});
          toast(
            action === "stop"
              ? "Stopping and saving trained weights…"
              : "Saving checkpoint…",
          );
        }
        if (gen === generation) {
          clearTimeout(poll);
          update(await api("datasets/" + p.id + "/models"));
        }
      } catch (err) {
        toast(err.message);
      } finally {
        b.disabled = false;
      }
    };
    if (active)
      poll = setTimeout(async () => {
        try {
          update(await api("datasets/" + p.id + "/models"));
        } catch (e) {
          toast(e.message);
        }
      }, 1000);
  }
  update(items);
  if (!$("training")) return;
  $("batchSize").oninput = batchOptions;
  $("task").onchange = batchOptions;
  $("version").onchange = () => {
    const version = eligible.find((v) => v.id === Number($("version").value));
    $("task").replaceChildren(
      ...version.tasks.map(
        (t) =>
          new Option(
            t === "detection"
              ? "Detection · Faster R-CNN MobileNet V3"
              : "Classification · Tiny CNN",
            t,
          ),
      ),
    );
    batchOptions();
  };
  $("version").onchange();
  $("training").onsubmit = async (e) => {
    e.preventDefault();
    try {
      if (!check($("task").value)) return;
      $("train").disabled = true;
      await api("versions/" + $("version").value + "/train", {
        task: $("task").value,
        epochs: Number($("epochs").value),
        ...(details().max_batch > 1 ? {
          batch_size: Number($("batchSize").value),
          micro_batch: Number($("microBatch").value),
        } : {}),
        target: target.value,
      });
      if (gen === generation) update(await api("datasets/" + p.id + "/models"));
    } catch (err) {
      toast(err.message);
      if ($("train")) $("train").disabled = false;
    }
  };
}
function testModel(p, items, selected) {
  const done = items.filter((m) => ["completed", "stopped"].includes(m.status));
  main.innerHTML = title(
    "Test & deploy",
    "Try a new image or call the local prediction endpoint.",
    btn(projectLink(p.id, "models"), "Train & models"),
  );
  if (!done.length) {
    main.innerHTML += empty(
      "test",
      "No trained models",
      "Finish a training run to test predictions here.",
      btn(projectLink(p.id, "models"), "Start training", true),
    );
    return;
  }
  main.insertAdjacentHTML(
    "beforeend",
    `<div class="split"><div class="card"><div id="output"><p>Choose a file to preview predictions. Test images are processed in memory and stay out of your dataset.</p></div></div><form id="testForm" class="card stack"><label>Model<select id="model">${done.map((m) => `<option value="${m.id}" ${m.id === selected ? "selected" : ""}>#${m.id} · ${esc(m.name)}</option>`).join("")}</select></label><label>Test image<input required type="file" id="sample" name="file" accept="image/png,image/jpeg,image/webp"></label>
<label id="thresholdLabel">Detection threshold<input type="number" id="threshold" min="0.05" max="1" step="0.05" value="0.5"></label>
<button class="primary" id="predict">Run prediction</button></form></div><div class="card"><h2>Local HTTP inference</h2><p>Use the running Studio service from local apps. Replace sample.png with your file.</p><pre id="example"></pre></div>`,
  );
  const endpoint = () =>
    "models/" + $("model").value + "/predict?threshold=" + $("threshold").value;
  function example() {
    $("thresholdLabel").hidden =
      done.find((m) => m.id === Number($("model").value)).metrics.task !==
      "detection";
    $("threshold").disabled = $("thresholdLabel").hidden;
    if ($("threshold").disabled) $("threshold").value = "0.5";
    $("example").textContent =
      `curl -H "X-Studio: 1" -F "file=@sample.png" "${location.origin}/api/${endpoint()}"`;
    $("output").textContent =
      "Select an image and run prediction to see results here.";
  }
  $("model").onchange = example;
  $("threshold").oninput = example;
  $("sample").onchange = example;
  example();
  $("testForm").onsubmit = async (e) => {
    e.preventDefault();
    const form = e.target,
      out = $("output"),
      data = new FormData(form),
      file = data.get("file"),
      path = endpoint();
    for (const el of form.elements) el.disabled = true;
    out.textContent = "Running on CPU…";
    try {
      const result = await api(path, data);
      const bitmap = await createImageBitmap(file);
      const canvas = document.createElement("canvas");
      const ratio = Math.min(1, 1100 / bitmap.width);
      canvas.width = Math.round(bitmap.width * ratio);
      canvas.height = Math.round(bitmap.height * ratio);
      const ctx = canvas.getContext("2d");
      ctx.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
      bitmap.close();
      ctx.lineWidth = 3;
      ctx.font = "bold 15px system-ui";
      for (const b of result.boxes || []) {
        const [x, y, right, bottom] = b.xyxy.map((n) => n * ratio);
        ctx.strokeStyle = "#6937db";
        ctx.strokeRect(x, y, right - x, bottom - y);
        ctx.fillStyle = "#6937db";
        ctx.fillRect(
          x,
          Math.max(0, y - 22),
          ctx.measureText(b.name).width + 12,
          22,
        );
        ctx.fillStyle = "white";
        ctx.fillText(b.name, x + 6, Math.max(0, y - 22) + 16);
      }
      out.replaceChildren(canvas);
      const rows = result.boxes || result.scores;
      out.insertAdjacentHTML(
        "beforeend",
        rows.length
          ? rows
              .map(
                (r) =>
                  `<div class="line row"><b>${esc(r.name)}</b><span>${percent(r.score)}</span></div>`,
              )
              .join("")
          : "<p>No detections above this threshold.</p>",
      );
    } catch (err) {
      out.textContent = err.message;
    } finally {
      for (const el of form.elements) el.disabled = false;
    }
  };
}
function agents(state) {
  main.innerHTML =
    title("Agents & API", "Connect tools to the same local projects.") +
    `<div class="card"><h2>Model Context Protocol</h2><p>Run this stdio bridge from the repository root. Replace the example paths with your local paths.</p><pre id="config"></pre>
<p>Read-only by default. Append <code>--allow-write</code> to allow review edits. An external agent may send images and transcripts to its provider. Use a fully local agent for sensitive work.</p></div>
<div class="card"><h2>Local services</h2><div class="line row"><b>HTTP API</b><a href="/openapi.json">Open API schema</a></div><div class="line row"><b>Tesseract OCR</b><span>${esc(state.languages.join(", ") || "No languages installed")}</span></div><div class="line row"><b>Local training</b><span>${state.ml ? "Packages installed" : "Optional packages missing"}</span></div>
<p>Keep the service on loopback. Other processes on this machine can access the API. Send X-Studio: 1 on writes.</p></div>`;
  $("config").textContent = JSON.stringify(
    {
      mcpServers: {
        "vsion-lab": {
          command: "/path/to/VsionLab/.venv/bin/python",
          cwd: "/path/to/VsionLab",
          args: ["-m", "backend.studio_mcp", "--port", location.port || "80"],
        },
      },
    },
    null,
    2,
  );
}
async function render() {
  const gen = ++generation;
  clearTimeout(poll);
  const [, area, id, page, sub] = location.hash.split("/");
  const key = Number(id);
  const view =
    area === "project" && key
      ? page || "overview"
      : area === "agents"
        ? "agents"
        : "projects";
  const path = "datasets/" + key;
  try {
    const [state, p, vs, ms, targets] = await Promise.all([
      api("workspace"),
      key ? api(path + "/library") : null,
      ["versions", "models"].includes(view) ? api(path + "/versions") : [],
      ["models", "test"].includes(view) ? api(path + "/models") : [],
      view === "models" ? api("targets") : [],
    ]);
    if (gen !== generation) return;
    menu(p, view);
    if (view === "projects") projects(state);
    else if (view === "agents") agents(state);
    else if (view === "versions") versions(p, vs);
    else if (view === "models") models(p, vs, ms, Number(sub), targets, gen);
    else if (view === "test") testModel(p, ms, Number(sub));
    else
      (({ overview, dataset, upload, classes, settings })[view] || overview)(p);
    window.scrollTo(0, 0);
  } catch (e) {
    if (gen !== generation) return;
    main.innerHTML = empty(
      "projects",
      "Unable to open workspace",
      esc(e.message),
      btn("#/projects", "Back to projects"),
    );
    console.error(e);
  }
}
window.addEventListener("hashchange", () => {
  clearTimeout(timer);
  $("toast").hidden = true;
  if ($("modal").open) $("modal").close();
  render();
});
window.addEventListener("pageshow", (e) => {
  if (e.persisted) render();
});
render();
