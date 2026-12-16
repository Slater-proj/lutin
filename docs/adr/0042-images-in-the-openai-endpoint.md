# ADR 0042: images in the OpenAI-compatible endpoint

Status: **accepted** by the maintainer on 2026-12-16 (2.2, step 7 of `docs/v2/PLAN_2_2.md` §3.9), who chose, after
multiple-choice questions: only images carried in the request (`data:` URLs); a model that does not see images is
refused, never replaced; at most 8 images and 20 MB per request.

## Context

The endpoint `/v1/chat/completions` (ADR 0035) is off by default and is a plain door to the engine's models: no tool, no
memory, no file, no conversation. It refused every part of a message that was not text. A project gave that as its first
reason for not choosing Lutin: it classifies photos through a vision model, with a script that already speaks OpenAI's
API.

## Decision

- **What is read.** A `user` message may hold parts `{"type": "image_url", "image_url": {"url": "data:<type>;base64,<data>"}}`
  (the `url` may also be given as the part's `image_url` string; `detail` is accepted and ignored). The image goes to the
  engine in Lutin's own form (`images` of the message, base64), as the chat already does; each engine translates it at its
  border (`openai_engine` sends a data URL again).
- **Nothing is fetched.** An `http(s)` URL, a `file:` URL or any other address is refused (`400 image_url_not_supported`)
  with a message that says to send the image itself. The endpoint still reaches no network and no file of its own accord.
- **What an image is.** Its base64 must decode strictly; its first bytes must be PNG, JPEG, GIF or WebP, whatever type
  the URL declares (`400 invalid_image`). At most **8 images** and **20 MB** of images (decoded) per request
  (`400 too_many_images`, `400 images_too_large`). An image in a `system` or `assistant` message is refused
  (`400 unsupported_content`): only the person's turn shows something.
- **A model that does not see.** The engine is asked the model's capabilities (`model_capabilities`). When it says the
  model has no `vision`, the request is refused (`400 model_not_vision`) with the installed models that do, so a script
  can choose; the model called is always the one asked for. When the engine cannot say (`None`), the request goes
  through, as in the chat: the engine answers or fails in OpenAI's shape.
- **The body.** A request with images is larger than the 2 MB of `/api/v1`. The endpoint's bound becomes 28 MB (20 MB of
  images in base64 and the text), but a body over 2 MB is read only once the endpoint is on and the caller is known (a
  token made for it, or a session with the page token). Before that, it is read and thrown away (`discard_body`, itself
  bounded) and the refusal is the usual one: a caller without credentials cannot make Lutin keep 28 MB in memory. Two
  answers at most run at once (unchanged), so two such bodies at most are held.

## Consequences

- `GET /v1/models` is unchanged: it does not say which model sees; the refusal does.
- The size counted against `MAX_CHARS` is still the text alone; an image's tokens are counted by the engine.
- Not done: images by URL, audio, files. Each would open the endpoint to more than the model.
