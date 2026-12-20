# Security policy

## Reporting a problem

Use [GitHub private vulnerability reporting](https://github.com/zitacron/VsionLab/security/advisories/new) for suspected security issues in the latest beta. Keep details out of public issues and pull requests. If private reporting is unavailable, request a private contact channel in a public issue without describing the problem.

Include the version, affected workflow, expected behavior and a minimal reproduction using synthetic data. Remove credentials, pairing files, names, host addresses, private paths, images, weights and access logs. If a credential has been disclosed, revoke it at its source.

## Operating boundaries

- Keep Studio on loopback. Local programs can use the HTTP API. The browser checks do not authenticate users.
- Pair only machines and operators you trust. Pairing files grant access to a worker. Store them outside the repository. Restarting a worker invalidates its old pairing file.
- Review what a connected agent can read or send to its provider. Grant write access only when the agent needs to save reviews.
- Treat uploaded images, OCR output, labels and filenames as untrusted data. Keep runtime libraries and Tesseract up to date.
- Use trusted training outputs. Protect database copies, exported datasets and model checkpoints like the original images.
