# Vsion Lab

**Label images, review OCR and train computer vision models on your own hardware.** Vsion Lab is a single-user workspace that runs in your browser and stores projects on disk. You can start with a CPU and add a training worker on your local network later.

[Get started](#get-started) · [Studio guide](STUDIO.md) · [Hardware support](#hardware-support) · [Contribute](CONTRIBUTING.md) · [Release notes](CHANGELOG.md)

![Vsion Lab annotating the destination, tracking number, zone and barcode on a fictional dispatch label](docs/annotation.png)

## Get started

Use **Python 3.12**. Clone the repository or extract the [beta source archive](https://github.com/zitacron/VsionLab/releases/tag/v0.1.0-beta.1). Open a terminal in the repository root.

### Linux and macOS

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-studio.txt
.venv/bin/python -m backend
```

### Windows PowerShell

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-studio.txt
.\.venv\Scripts\python.exe -m backend
```

Open [http://127.0.0.1:8176](http://127.0.0.1:8176). Use **New project** to import PNG, JPEG or WebP images. The base installation includes annotation, review, versioning and exports. OCR and training are optional.

### Try the sample project

Leave the server running. In a second terminal at the repository root, run `.venv/bin/python -m backend.studio_demo` or `.\.venv\Scripts\python.exe -m backend.studio_demo` on Windows. Refresh the Projects screen and open **Dispatch labels**.

1. Open an image, press **B** and draw a box over the destination. Press **1** to choose the first class.
2. Add another box or switch to **Image tags** to classify the whole image. Press **Enter** to finish the review and move on.
3. Open **Versions** to freeze a reviewed dataset. Export annotations in native, COCO or YOLO format. Classifier folders are available from the editor.

## Choose a workflow

| Goal | Where to start |
| --- | --- |
| Correct text and bounding boxes from OCR | Install Tesseract and a language pack, then [review proposals](STUDIO.md#label-and-review). |
| Train a classifier or detector | [Install the optional ML packages](STUDIO.md#train-test-and-use-a-local-model) and choose a dataset version. |
| Fit training into limited memory | [Tune images per update and per pass](STUDIO.md#tune-training-for-your-hardware). |
| Use another computer | [Pair a trusted LAN worker](STUDIO.md#pair-a-lan-worker) and confirm the data transfer. |
| Pause training or keep an early model | [Resume a run](STUDIO.md#resume-or-delete-a-run) or test the saved weights locally. |
| Connect an agent | [Configure the MCP bridge](STUDIO.md#connect-agents). Saving reviews requires an explicit opt-in. |

## Hardware support

The beta was tested on Linux with Python 3.12. These results describe specific checks, not a guarantee for every driver, operating system or workload.

| Target | Scope | Evidence |
| --- | --- | --- |
| CPU | Tiny CNN and Faster R-CNN | Both trained on synthetic data and returned predictions in the release tests. |
| NVIDIA CUDA | Classification and detection targets | An earlier Tiny CNN build trained on an RTX 5070 Ti. The beta's batching changes and CUDA detection still need hardware verification. |
| AMD ROCm | Devices exposed by PyTorch through its CUDA interface | Physical verification needed. |
| Apple MPS | Classification | Physical verification needed. |
| XPU, NPU, HPU and other registered PyTorch accelerators | Experimental classification | Discovery tested with a simulated backend. Actual operation support varies. |
| Inference-only accelerators and FPGA toolchains | Portable reference calculation | No native training integration. [Compare your SDK output](CONTRIBUTING.md#portable-fixture-without-pytorch). |

Have a device to test? [Run the two hardware checks](CONTRIBUTING.md#two-checks-on-your-hardware) and share a reviewed report. No private images are needed.

## Your data

The server listens on loopback and has no account login. Keep it local. Studio stores the database, normalized images and models under `data/` by default. Back up the full directory before moving or upgrading a workspace. Image paths are absolute.

Pairing a LAN worker and connecting an agent change where data can travel. Review [data boundaries](STUDIO.md#data-boundaries) before using either with sensitive images. Use [private reporting](SECURITY.md) for security concerns.

## Development

Run `python -m unittest discover -s tests -v` with the environment activated. See the [contribution guide](CONTRIBUTING.md) for browser tests, hardware reports and pull requests.

Released under the [MIT License](LICENSE) by Zitacron.
