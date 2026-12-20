# Contributing to Vsion Lab Studio

Bug reports, documentation fixes, interface improvements and hardware test results are welcome. Start with the [setup guide](README.md#get-started) and the [community guidelines](CODE_OF_CONDUCT.md). Use [private reporting](SECURITY.md) for security problems.

## Make a change

1. Search [existing issues](https://github.com/zitacron/VsionLab/issues) for the workflow or device. For a large feature, describe the user problem and expected behavior before writing code.
2. Fork the repository and work on a branch from `main`. Run the app against an empty data directory or the synthetic sample project.
3. Keep the change focused. Add regression coverage, update the relevant guide and explain how to reproduce your result. For interface changes, include a screenshot with fictional data.
4. Run `python -m unittest discover -s tests -v`. For browser changes, follow the [headless browser instructions](STUDIO.md#optional-browser-tests). Use the ML environment for changes to training or inference.
5. Open a pull request with test results, limitations and any compatibility changes. Review the diff for private data. Contributions are submitted under the [MIT License](LICENSE).

The Python service lives in `backend/`. The browser UI is plain JavaScript, HTML and CSS in `web/` and has no build step. The automated repository check validates source syntax and packaging. Run the functional suite locally before submitting a change.

## Hardware reports

Have a device we haven't tested? A report from your machine is useful even if only the first operation works. The checks use generated images or numbers, run locally and leave your Studio projects alone. No server, account or private dataset is needed.

## Two checks on your hardware

From the repository root, use the Python environment that contains your hardware runtime. Run the inventory first. Replace `cuda:0` below with the device you intend to test. An index is relative to the devices visible to that process.

```sh
python -m backend.studio_hardware --list
python -m backend.studio_hardware --device cuda:0 --probe > probe.json
python -m backend.studio_hardware --device cuda:0 > training.json
```

1. **Probe** runs a tiny convolution, ReLU, mean, backward pass and one weight update. Each stage checks the result against fixed values. This takes PyTorch alone.
2. **Training** runs Studio's Tiny CNN on four synthetic training images and two validation images for two epochs. It checks parameter and gradient placement, finite losses, eight updates at the default batch size, a changed weight and a CPU prediction from the saved checkpoint. Temporary images and weights are removed on exit.

Read the JSON before sharing it. Exit code 0 means the requested check passed, 1 means it failed or the target was rejected, and 2 indicates incorrect arguments. Inventory only lists the targets Studio offers. A device can appear there and still fail a convolution. The checks request the named device explicitly. A vendor runtime may still run individual operators on CPU, so include any fallback warnings or profiler evidence.

For a CPU baseline, substitute `cpu`. To check object detection separately, run the following command on a listed device with enough memory for Faster R-CNN. This is a larger test. Studio limits Apple MPS to classification.

```sh
python -m backend.studio_hardware --device cpu --task detection > detection.json
```

`fit_seconds` measures one training call including setup, validation and checkpoint writing. CUDA timing includes synchronization. `peak_tensor_bytes` measures peak allocation by PyTorch on that CUDA device. Use these as rough diagnostics. For comparisons, use the same task, fixture, software and device settings, run three times and report the median and range. Synthetic losses do not measure real-world accuracy.

### Compare memory and speed

Keep the number of images per update fixed and vary how many are processed at once. This follows the [effective batch principle in Unsloth's training guide](https://unsloth.ai/docs/get-started/fine-tuning-llms-guide/lora-hyperparameters-guide). The Tiny CNN checks below both make two optimizer updates across eight training examples. The fixture has only four training images per epoch.

```sh
python -m backend.studio_hardware --device cpu --batch-size 4 --micro-batch 1
python -m backend.studio_hardware --device cpu --batch-size 4 --micro-batch 4
```

Replace `cpu` with the accelerator ID for a matched comparison on your hardware. Report the actual `physical_batch` limit, losses and update counts alongside timing. A lower limit after an allocation failure means the trainer reduced its memory use. The default `micro_batch` value of 0 means automatic. Numerical differences across pass sizes are possible. Detection always uses one image per pass.

## Set up an environment

If you already run Studio with training enabled, use that same interpreter. Otherwise create an isolated environment with Python 3.12.

```sh
python -m venv .venv
source .venv/bin/activate
```

In Windows PowerShell use `.\.venv\Scripts\Activate.ps1` for activation. Install a matching Torch and Torchvision pair from the [PyTorch installer](https://pytorch.org/get-started/locally/) or your hardware vendor, then run the following from the repository root.

```sh
python -m pip install -r requirements-studio-ml.txt
python -m pip check
```

For classification with a vendor Torch build, install `requirements-studio.txt` alongside Torch. Tiny CNN does not import Torchvision. For CPU-only installation see [Studio setup](STUDIO.md#train-test-and-use-a-local-model). If a vendor requires a different Torch version, try the probe in its own environment and report the version conflict. Keep the vendor environment separate from your working Studio installation.

## Testing additional hardware

| Hardware or runtime | What to try |
| --- | --- |
| NVIDIA CUDA or AMD ROCm | Use the listed `cuda:N` ID. [PyTorch's HIP interface](https://docs.pytorch.org/docs/stable/notes/hip.html) also uses CUDA device names. Include the reported HIP or CUDA build. |
| APU or integrated GPU | Test `cpu` and the graphics device separately. Include the exact chip and graphics runtime. Shared memory alone doesn't demonstrate GPU execution. |
| Apple GPU | Use `mps` for the probe and Tiny CNN. |
| Intel XPU, NPU or another registered PyTorch backend | Follow the vendor's registration steps, then try its device ID, for example `xpu:0` or `npu:0`, with `--probe`. |
| FPGA, inference-only NPU or standalone SDK | Use the portable fixture below. Include which operations the board executed and which ran on the host. |

Studio checks common runtime modules and the [current PyTorch accelerator](https://docs.pytorch.org/docs/stable/accelerator.html). Registered runtimes exposing `is_available()` and `device_count()` can appear as experimental classification targets. Run the probe first. If listed, use the normal training command. If unlisted, opt into a **local experimental run** with the same device ID.

```sh
python -m backend.studio_hardware --device xpu:0 --probe
python -m backend.studio_hardware --device xpu:0 --experimental
```

This calls the same trainer without adding a device to the app or LAN worker. A result with `studio_target: false` helps us evaluate a new backend. It leaves checkpoint resume, device discovery and other tasks unverified. If a trusted vendor extension requires an explicit import, import it before calling `backend.studio_hardware.main(["--device", "npu:0", "--probe"])` in that Python process. Record the required import in your report.

### Portable fixture without PyTorch

```sh
python -m backend.studio_hardware --fixture > conv-relu.json
```

Python's standard library is enough. Load the JSON in your SDK or simulator. The input shape uses batch, channels, height and width. The kernel shape uses output channels, input channels, height and width. Run a 1×1 convolution with the supplied weight and no bias, then ReLU. Compare the output with `expected.output_nchw`. If only inference is available, report that output and stop there.

For training, average all four outputs, backpropagate that scalar and subtract the learning rate times the gradient from the weight. Compare each value with `expected`. For quantized or fixed-point implementations include the precision, scale, zero point, observed values and maximum absolute error after conversion. Identify simulators explicitly. A passing fixture establishes only these operations.

## What to send

Open an issue or attach a short report to a pull request. A failed stage is useful on its own. Copy this template and fill in what you know.

```text
Commit and exact command
Chip or board, memory, OS and architecture
Driver, runtime or SDK, Torch and Torchvision versions
Device ID and task, including whether this used a simulator
Reviewed JSON or fixture results and any CPU fallback
First failing stage, shortest sanitized error and workaround if any
Optional timing, run count and power mode
```

If a native library aborts before Python writes JSON, include the last sanitized error line and which command failed. Check for mixed driver and runtime libraries when discovery works but a convolution fails. Keep raw logs, usernames, private paths, hostnames, device UUIDs, pairing files, credentials, images and weights out of reports. The tool doesn't upload results.

## Contributing code

Keep device packages optional. The editor must start without Torch. Handle discovery in `backend/studio_devices.py`, job validation in `backend/studio_jobs.py`, training and checkpoint state in `backend/studio_ml.py`, and worker validation in `backend/studio_worker.py`. Keep local and LAN task restrictions consistent. Reject unavailable targets explicitly. Document any required runtime and task limits in [STUDIO.md](STUDIO.md).

Add a regression test under `tests/` and run the focused checks followed by the suite in the ML environment.

```sh
python -m unittest discover -s tests -p test_studio_hardware.py -v
python -m unittest discover -s tests -v
```

For new training targets, include the real device results and exercise pause, resume, stop and CPU checkpoint loading. Label mocked checks and any untested paths, including LAN operation. Do not commit generated reports or vendor binaries.
