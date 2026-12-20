# Changelog

## 0.1.0-beta.1 (2026-12-20)

First public beta of Vsion Lab Studio.

- Manage local projects, image review queues, annotation classes and versioned datasets.
- Draw and edit bounding boxes, tag whole images, review Tesseract text and resolve conflicting edits.
- Export native annotations, YOLO, COCO and classifier folders.
- Train Tiny CNN classifiers or Faster R-CNN detectors on a selected local device or paired LAN worker.
- Accumulate gradients, pause and resume training, keep partial models and test saved checkpoints.
- Connect agents through a local MCP server with optional write access.
- Run synthetic hardware checks and export a portable reference calculation.

### Beta limits

Studio serves one local user and runs one training job at a time. Prediction uses CPU. Abrupt shutdowns can lose unsaved progress. Keep a backup of the whole data directory. See the [hardware matrix](README.md#hardware-support) for tested devices.
