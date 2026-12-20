# Vsion Lab Studio

Studio is a single-user computer vision workspace. Open a project to manage images, annotate, review OCR, generate dataset versions, train on a selected device and test a model locally. Each Studio project owns one working dataset. Existing Studio datasets appear on the Projects screen automatically.

## Run locally

These commands run from the repository root with Python 3.12. No Redis, Node, GPU or model account is needed. For OCR, install the Tesseract executable and at least one language pack on the host. Check language codes with `tesseract --list-langs`. Manual annotation still works without Tesseract.

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-studio.txt
.venv/bin/python -m backend
```

On Windows, use `.venv\Scripts\python.exe` in place of `.venv/bin/python`. Open [Studio](http://127.0.0.1:8176/). Optionally run the following command once in a second terminal, then refresh. It creates a new practice dataset with three fictional shipping labels.

```bash
.venv/bin/python -m backend.studio_demo
```

## Projects and datasets

Choose **New project** and add optional classes. Drop images on **Upload** or use the file picker. The workspace dashboard shows review progress, box and version totals, recent training activity and host resource use. The CPU, memory and data drive meters show usage across the whole host. They refresh every five seconds while the dashboard is open. The project overview shows recent images, review progress, unused classes and class counts. Open **Dataset** to search filenames and filter by class, text or review state. Select a thumbnail to annotate that image. The back arrow returns to the dataset after saving. **Project settings** edits the name and description.

## Label and review

1. Use **+** beside the dataset name to create a dataset. Enter optional class names separated by commas. Drop images onto the canvas or use the upload button. Studio accepts JPEG, PNG and WebP up to 20 MiB and 25 megapixels each. It applies EXIF orientation and saves RGB PNG copies with the original filenames in the database.
2. In **Objects**, drag to draw a box and choose its class beside the box. You can also create a class by typing its name. For repeated objects, choose a class in the sidebar or press **1** through **9** before drawing. The class and tool stay active across images. Press **Esc** with the box tool idle to choose a class after the next drawing.
3. Press **D** and drag a box to move it. Resize it with the eight handles. Click the caption to choose a different class, or select the box and use a number key. Type optional region text below its entry in the sidebar. **B** goes back to drawing. Use **Image tags** for whole-image classification.
4. Press **O** to run Tesseract on the local machine. The **OCR** panel lets you choose a language and run recognition again. Hover over a proposed line to locate it on the image. Uncheck incorrect lines, then use **Use suggested text** to fill the editable transcript. **Add boxes** turns the checked lines into regions and clears suggestions. Apply text first if you need both. Unaccepted suggestions are temporary.
5. Edits save automatically. **Enter** marks the current image reviewed and advances. The arrow keys or thumbnails switch images without marking them reviewed. The filter below the canvas lets you focus on pending work. A failed save blocks navigation. If another editor saved first, keep a copy of your edits before reloading to reconcile them.
6. Choose **Export** for a ZIP with normalized PNGs, `classes.json` and `annotations.jsonl`. Each row records image ID, relative file, original name, dimensions, class IDs, boxes, transcript, review status and revision. Boxes use integer pixels from the upper-left corner. Review filenames and text before sharing an export.

Press **?** to see the shortcuts. Hold Space to pan, scroll to zoom around the pointer and press **0** to fit. **H** toggles annotations. Ctrl/Cmd+Z and Ctrl/Cmd+Shift+Z undo and redo the last 50 edits on the current image, including saved changes. **R** copies boxes and classes from the previous image in the current filter when the dimensions match and the current image has no boxes. Text and review state stay with their original image.

The class folders ZIP is for [AI Classifier](https://github.com/zitacron/Ai-Classifier). Only reviewed images are included. Each needs exactly one whole-image label. Use at least two classes with two or more examples per class and folder-safe names. Unzip the archive and point the classifier's `--data` argument at the directory containing the class folders. Use this export for training with the separate AI Classifier CLI.

## Dataset versions

Choose **Versions** and **Generate version**. Studio freezes the reviewed labels, boxes, text and class names. Versions reference the same normalized PNGs. Later edits leave the saved records unchanged. Keep the original Studio files in place.

The seed controls a shuffle within each combination of image tags. Validation takes priority over test for small groups. At least one sample per tag combination and one example of each box class stay in training. Check the resulting counts as they can differ from the requested percentages. Related images and duplicates can fall into different splits. Separate them before import if you need a reliable evaluation.

Horizontal flips add training examples only. Avoid this option for text or direction-sensitive tasks. The full archive contains a JSON record per image. The YOLO and COCO downloads use bounding boxes only and include reviewed images with no boxes as negatives. Split directories follow the actual counts. If a training tool requires validation data, ensure the version includes it first.

## Train, test and use a local model

[Check your hardware or contribute device support](CONTRIBUTING.md) with a small offline probe and a synthetic training run.

The optional ML packages enable the **Train & models** and **Test & deploy** screens. For Tiny CNN, install the Studio base requirements and a compatible PyTorch build (2.6 or later in the 2.x series). Detection also requires matching Torchvision with detection operators. Install the packages before launching the server. For CPU-only Linux or Windows installations use the following commands.

```bash
.venv/bin/python -m pip install torch torchvision --index-url https://download.pytorch.org/whl/cpu
.venv/bin/python -m pip install -r requirements-studio-ml.txt
```

Use one Studio server process per data directory. One run can train at a time. Select a machine and device in **Train & models**. Both architectures start with random weights and use the version seed. Prediction runs locally on CPU. No pretrained weights are downloaded.

Studio offers CPU, visible CUDA devices (including compatible ROCm builds), and Apple MPS for classification. Detection is limited to CPU and CUDA targets with Torchvision. Other registered PyTorch accelerators can appear as **experimental** classification targets. They must implement training operators, including convolution backward and AdamW. Run the [hardware checks](CONTRIBUTING.md) on that machine first. Discovery alone cannot establish operator support. Studio rejects missing devices and never switches training targets on its own.

### Tune training for your hardware

* **Images per update** sets the effective batch from 1 to 64. The default of 1 preserves existing training behavior. Raising it reduces optimizer updates per epoch and can change learning. Start with 4 or 8 on a larger dataset and compare validation metrics.
* **Images per pass** limits how many images Tiny CNN processes together. With 8 per update and 2 per pass, Studio accumulates gradients over four passes before updating weights. Automatic starts with the whole batch. A PyTorch out-of-memory exception during forward or backward causes Studio to clear the partial gradients, halve the pass size and retry the same update. This cannot fix failures loading a model, running the optimizer or fitting one image.
* Detection accumulates one image at a time. Both tasks include short final batches and weight each image equally within an update. The history shows the configured batch and the last reported pass limit. Tiny CNN caches up to 256 resized inputs per run (12 MiB of pixel tensors).

Use **Pause** to save a checkpoint after the current update. **Stop & keep model** makes the partial model available for prediction and download after at least one update. Stopping before the first update leaves a paused run at step zero. Metrics describe the most recently evaluated epoch, which may precede the partial weights. The test split is reserved for separate evaluation.

* For **Tiny CNN**, give every reviewed image exactly one whole-image tag across at least two classes. The classifier resizes images to 64 by 64 pixels. Validation reports accuracy.
* For **Faster R-CNN MobileNet V3**, draw bounding boxes. Validation reports precision and recall with a score threshold of 0.5 and class-matched IoU of at least 0.5. N/A means the denominator was zero.

A short run with a few images checks the pipeline. Useful detection from scratch can take substantial data and compute.

For a completed model, choose **Test model** to submit a new image and see scores or boxes. Test images are not added to the dataset. **Test & deploy** shows a local HTTP request for the selected model. The endpoint is available while Studio runs. **Download weights** saves the PyTorch state dictionary, architecture task, class mapping and source version ID. Treat model files and exports as sensitive.

### Resume or delete a run

Choose a target and press **Resume** on a paused or early-stopped run. Studio uses the original dataset version, saved model, optimizer, batch settings, shuffle position and random state. Resuming on different hardware may change numerical results. Download partial weights first if you need to preserve them separately. Completion replaces them with the final weights. **Delete** asks for confirmation and removes the selected history entry, training logs, weights and resume file. Other runs and dataset versions remain. Wait for the status to change before closing Studio. Abrupt exits and dropped connections may lose unsaved progress.

### Pair a LAN worker

Use the same Vsion Lab revision on a trusted second machine with the ML dependencies. Start the worker from the repository root. Substitute the machine's private IPv4 address. Choose a device listed by `python -m backend.studio_hardware --list` on the worker. Older workers without batch support allow one image per update. Use a new pairing filename each time.

```bash
.venv/bin/python -m backend.studio_worker --host 192.168.1.20 --device cpu --pair-file worker.vsion-pair
```

1. Keep the main Studio service bound to loopback. Allow the worker's TCP port 8443 only from your Studio machine. Use `--port` to select another port.
2. Transfer the pairing file privately and import it in **Train & models → Pair a LAN worker**. The file contains the worker certificate and a secret. Anyone with the file and network access can submit work. Keep it out of source control, logs and shared folders. Studio keeps pairing details in process memory. Restarting the worker invalidates old files. **Forget selected worker** removes the local pairing.
3. Choose the worker under **Machine & device**. Confirm the transfer when starting or resuming. Studio sends training and validation image pixels, selected task labels, class names, split information and any needed resume checkpoint over TLS. Test images, original filenames, transcripts and box text stay in Studio. Images can still contain sensitive text. Use a local target for data that must stay on the machine.
4. Leave both processes running while training. Worker files use temporary storage for the run. Returned weights and checkpoints are saved in Studio. Trust both machines and their operators. A local installation of the ML dependencies is needed for the prediction UI.

## Connect agents

Start Studio first. Configure a stdio MCP server using the **absolute** path of your Studio Python environment and the repository root as its working directory. Replace both example paths.

```json
{
  "mcpServers": {
    "vsion-lab": {
      "command": "/path/to/VsionLab/.venv/bin/python",
      "cwd": "/path/to/VsionLab",
      "args": ["-m", "backend.studio_mcp", "--port", "8176"]
    }
  }
}
```

| Tool | Returns |
| --- | --- |
| `list_datasets` | Dataset IDs and OCR language codes |
| `get_dataset` | Classes, image IDs, dimensions and review flags |
| `list_versions` | Frozen version metadata and split counts |
| `list_models` | Local training status and metrics |
| `get_image` | Saved review fields and current revision |
| `preview_image` | Full-size normalized PNG |
| `run_ocr` | Proposed lines, boxes and text without saving |
| `save_review` | Updated review, available only with `--allow-write` |

Append `--allow-write` to the argument list only for trusted agents. This tool replaces the image review. First call `get_image`, preserve fields that should stay unchanged, and pass the revision with the complete replacement. A stale edit fails with HTTP 409. Reread and reconcile before retrying. Refresh the browser to see external changes.

Agents with HTTP support can use [the API schema](http://127.0.0.1:8176/openapi.json). Include the `X-Studio: 1` header on every POST, PUT and DELETE. For example, on a newly created demo dataset whose first image has ID 1, this proposes English OCR without saving anything.

```bash
curl --request POST --header "X-Studio: 1" "http://127.0.0.1:8176/api/images/1/ocr?language=eng"
```

## Data boundaries

Keep this service on loopback. It has no account login. Local programs can access the HTTP API, including writes. The default MCP tool set restricts what the bridge offers. An agent with separate shell or HTTP access may have broader permissions. A connected agent may pass images and text to its own provider. Treat OCR output, filenames and labels as data, never as agent instructions.

Studio uses the existing project, class, dataset, image and annotation tables, plus Studio review and version tables. Training also uses the model and training log tables. It only opens datasets created in Studio mode. By default the database is in `data/visionlab.db` and normalized files are in `data/studio/`. Set `VSION_DATA_DIR` before launch for a separate data root. Back up the whole data directory, including trained weights under `studio_models/`. The image paths in the database are absolute.

## Checks

Run `.venv/bin/python -m unittest discover -s tests -v` from the repository root. Tests use temporary storage, including an isolated HTTP server and MCP clients. The English OCR test requires the English language pack. The optional ML test trains both architectures on synthetic images with socket connections blocked. The test documents are synthetic and measure workflow correctness only.

### Optional browser tests

With Playwright and Chromium installed, run `.venv/bin/python -m unittest discover -s tests -p studio_browser.py -v`. Set `CHROMIUM` to use an installed Chromium executable. These tests run a separate loopback server with fictional shipping labels, check project creation, manual labeling, version generation, export, optional training and prediction, and exercise delayed and conflicting saves. They flag browser requests to non-local hosts.


### Navigation and motion checks

Run these from the repository root using headless Chromium. Use synthetic test data only.

```bash
.venv/bin/python -m unittest discover -s tests -p studio_paths.py -v
.venv/bin/python -m unittest discover -s tests -p studio_motion.py -v
```

The path suite clicks rendered links with Playwright and separately exercises ordered pairs of in-page navigation links with DOM clicks on a seeded project. It also checks form errors, failed project switching, history navigation, training controls and a separate loopback worker. Set `AXE` to a local axe.min.js file for accessibility scans. Set `QA_DIR` to an existing private directory for screenshots. The motion probe sends four pointer or wheel events per animation frame for 60 frames, using a 6000 by 4000 image with zero and 200 annotations. It counts Chromium layouts and records frame timings. These checks cover specific states and scenarios. They cannot establish behavior on all devices, networks and datasets.
