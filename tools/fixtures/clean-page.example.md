---
title: Clean fixture page
description: A page that must pass the privacy scan.
---

# Clean fixture

This fixture is the control: ordinary documentation content that must
produce zero scan hits, so the gate cannot pass by flagging everything.

- The bridge listens at `http://<phone-tailnet-ip>:8765` — a placeholder,
  never a real address.
- Downloads are verified against their SHA-256 fingerprint, for example
  `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855`.
- Every caller gets its own named token. Tokens are shown once, stored
  encrypted, and can be revoked at any time. The word token in prose,
  even in a phrase like "your token: keep it safe", is not a leak.
- BunnyBridge is CAD $6.99, once. See https://leverine.com for the
  product site.
