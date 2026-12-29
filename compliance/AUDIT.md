# License and redistribution audit

Date: 2026-12-29. Commit audited: `f22a085`. Published images examined: `2.1.0`
(`sha256:abc11ff5…`) and `2.1.0-rocm` (`sha256:152f283c…`) on ghcr.io.

This is an engineering audit, not legal advice. It records what the files say and where
terms appear to conflict. The items marked **Lawyer** need one before they are settled.

## Summary

| You want to… | Result |
|---|---|
| Use it yourself, or inside a company | Nothing found that prevents it. NVIDIA's agreement applies to the CUDA libraries. |
| Use it commercially | No non-commercial license was found in any dependency or model. GPL duties begin when you give copies away. |
| Publish or fork the source code | Fine under GPL-3.0. The third-party parts are small, and their notices are now complete. |
| Publish the **NVIDIA** Docker image | **Unresolved conflict** (findings 1 and 2). It is being published today. |
| Publish the **AMD** Docker image | **Unresolved conflict** (finding 2). It is being published today. |
| Host it for others | The GPL has no network clause, so hosting alone does not require offering the server's source. The web page's JavaScript is sent to visitors and is GPL, so its source must be available to them. Settings links to this repository; a host that changes the page must link to its own source. |

**Decision needed from the owner:** whether to keep publishing the two images while
findings 1 and 2 are open. Until then, installing natively and building the image on your
own computer avoid the question, because no combined copy is given to anyone.

## Findings

### 1. NVIDIA's libraries in a GPL-3.0 image — high — Lawyer

The NVIDIA image contains `nvidia-cublas-cu12` 12.9.3.13, `nvidia-cuda-nvrtc-cu12` 12.9.86
and `nvidia-cudnn-cu12` 9.29.0.40 (2.1 GB), and CTranslate2 contains the static CUDA
runtime.

- NVIDIA allows redistribution of these files as part of an application with "material
  additional functionality" (CUDA EULA 1.1.2 and Attachment A; cuDNN supplement, section
  2: "the runtime files .so and .dll"). The image appears to meet that part.
- NVIDIA also forbids using the SDK "in any manner that would cause it to become subject
  to an open source software license" (CUDA EULA 1.2, item 5; cuDNN 2.5), and requires
  that the application's terms be consistent with its own.
- GPL-3.0 requires that a combined work be conveyed as a whole under the GPL (section
  5c), without further restrictions (section 10). The program loads this project's GPL
  code, Phonemizer, eSpeak NG, x264 and x265 (all GPL) and the CUDA libraries into one
  process.
- The GPL's System Library exception (section 1) may or may not cover CUDA. The question
  is widely argued and this audit does not answer it.

The owner can grant an additional permission (GPL section 7) for the code they hold the
copyright to. They cannot grant it for eSpeak NG, Phonemizer, x264 or x265.

Ways out, for a decision: leave CUDA out of the published image and have the container
fetch it from PyPI on first start, as it does the models; publish no NVIDIA image and let
users build it; or get counsel's view that the exception applies.

**A smaller first step:** cuDNN looks unused. CTranslate2 4.9.5's build script sets
`WITH_CUDNN=OFF`, and its library contains no reference to `libcudnn`. Removing the
package would drop 1.1 GB and one proprietary agreement. It was not tried: this audit
changes no dependency.

### 2. Intel MKL inside CTranslate2 — high — Lawyer

PyPI says `ctranslate2` 4.9.5 is MIT and the wheel has no license file. Its
`libctranslate2` also contains Intel oneMKL 2025.3, linked statically. The build scripts
say so (`install_mkl.sh 2025.3`), and so do the strings in the library. The same string is
in the ROCm wheel of the published AMD image.

- The Intel Simplified Software License allows commercial use and redistribution in
  binary form, provided its text goes with the copies. **Fixed here:** the text is now in
  the images.
- It also forbids reverse engineering and any modification. That is a further restriction
  in the sense of GPL-3.0 section 10, so the conflict in finding 1 exists here too, in
  **both** images.

Ways out: a CTranslate2 built without MKL (its ARM wheel uses OpenBLAS), or counsel's view.

### 3. PyAV is GPL in practice, not BSD — medium

`av` 19.1.0 (Python 3.12 and later, so both images) and 18.1.1 (Python 3.11, the native
install) are listed as BSD-3-Clause. Their Linux wheels contain x264 and x265, which are
GPL-2.0-or-later. The bundled FFmpeg calls itself "LGPL version 3 or later" only because
`PyAV-Org/pyav-ffmpeg` patches FFmpeg's `configure` to move `libx264` and `libx265` out of
its GPL list (`patches/ffmpeg.patch`, tag `9.1-2`).

- That is compatible with this project, which is GPL-3.0. It would not be with a
  proprietary product built on the same packages.
- The wheel has no license text for any of the projects bundled in it. **Fixed here:** the
  texts and source addresses are in `compliance/licenses/` and `components.json`.
- **Patents:** the wheel contains H.264, H.265 and AAC code. The licenses above grant no
  patent rights for those formats, and commercial distribution may need licenses from
  patent pools. **Lawyer**, for commercial distribution. The application itself sends
  only audio, as Opus.

### 4. OpenSSL 1.1.1 inside OpenCV — medium — Lawyer

`opencv-python-headless` 4.14.0.94 contains OpenSSL 1.1.1k. The old OpenSSL license has an
advertising clause that the FSF considers incompatible with the GPL. Pipecat's WebRTC
transport imports `cv2`, so it shares a process with GPL code. Its acknowledgement is now
in the notices. OpenSSL 1.1.1k also no longer gets upstream security fixes. Only an
upstream change, or a build without it, removes this.

### 5. Images published without license texts — high — fixed for the next release

The published images `2.1.0` and `2.1.0-rocm` contain GPL software but no copy of the GPL,
no notices from this project, and no license text for `ctranslate2`, `espeakng-loader`,
`loguru`, `sentencex` and `tokenizers`. GPL-3.0 (sections 4 and 6), MIT, BSD, Apache-2.0
and ISC all require them. The page also sent browsers bundled JavaScript without its
notices, and `swagger-ui-bundle.js` pointed to a file that was not there.

This change adds all of them, and CI now fails if one is missing. **Still to do:** publish
a new release, then remove or replace the older tags on ghcr.io, which stay as they are.

### 6. Where Kokoro's training data came from — medium — Lawyer, for commercial use

The weights are Apache-2.0, for commercial use too. The model card says the training data
included "synthetic audio generated by closed TTS models from large providers". Such
providers often forbid training other models on their output. That would be between them
and the model's author, but it is a provenance risk that the Apache license does not
remove. The card also lists CC BY audio (Koniwa, SIWIS), credited in the notices.

The files used are an ONNX conversion by third parties (taylorchu, then thewh1teagle). Its
release page states no license of its own; Apache-2.0 is taken from the original model.
The download is pinned by SHA-256.

### 7. No license in espeakng-loader 0.2.4 — low

The wheel, released in January 2025, states no license. Its repository gained an MIT
license on 2025-11-01. The library and data inside are eSpeak NG 1.52.0, GPL-3.0-or-later,
which is compatible. Ask the author to confirm that 0.2.4 is covered, or wait for a
release that says so.

### 8. Offering the source of GPL parts — medium — Lawyer

The notices now say where the exact source of each GPL and LGPL part is. GPL-3.0 section
6(d) allows another party's server, with clear directions. GPL-2.0 section 3, which covers
some Debian packages that are GPL-2.0-only, speaks of access "from the same place".
Pointing at Debian's archive is common practice, but it is not certain to be enough. The
stricter options are to mirror the sources or make a written offer. This audit makes no
such offer in the owner's name.

### 9. What an image contains depends on the day it is built — low

The base images use moving tags (`python:3.14-slim-bookworm`), `apt-get` takes current
packages, and `uvx mcp-server-time` takes the newest dependencies, outside `uv.lock`. A
committed list cannot describe that, so each build writes its own SBOM.

### 10. The image label is incomplete — low

`org.opencontainers.image.licenses` says `GPL-3.0-only`. That is true of this project's
code and not of everything in the image. It was left alone, because the right value
depends on findings 1 and 2.

### 11. More in the AMD image than it needs — low

`rocm/dev-ubuntu-24.04` is a development image. It brings ROCgdb (GPL-3.0), compilers,
headers and samples, and so more source to account for. A runtime base would be smaller.

## What was checked

### This project

`LICENSE` is the unmodified GPL version 3, and the README says "version 3" without "or
later", so GPL-3.0-only is used throughout. It was not changed. ScanCode 33.0.0 over all
tracked files found no third-party code beyond the Pipecat quickstart (BSD-2-Clause) and
Lucide's icons (ISC and MIT) already credited. The old notice for Lucide lacked the
license text that ISC requires; that is fixed. No fonts are included: the page uses the
fonts installed on the device.

### Python (`server/uv.lock`)

Every package is listed in [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md). Apart from
the findings above, they are permissive (MIT, BSD, Apache-2.0, ISC, PSF, Unlicense, Zlib)
or weak copyleft: `certifi`, `tqdm` (MPL-2.0), `num2words`, `soundfile`'s libsndfile (LGPL).
`phonemizer` is GPL-3.0-or-later. There is no AGPL, SSPL, or source-available license.

- **Pipecat** 1.19.0: BSD-2-Clause, © Daily. Its `pipecat-ai-prebuilt` 1.7.0 contains
  another web client with the Geist font (OFL-1.1) and Daily's library, with its own notices.
- **Faster-Whisper** 1.2.1: MIT. **CTranslate2**: finding 2. **ONNX Runtime** 1.32.0: MIT,
  with its third-party notices.

### JavaScript (`client/package-lock.json`)

All MIT, BSD, ISC, 0BSD or Apache-2.0. Only `@pipecat-ai/client-js`,
`@pipecat-ai/small-webrtc-transport`, `bowser`, `events`, `lodash` and `uuid` end up in
`app.js`, according to esbuild's own record. Daily's library and Sentry are installed for
the build but not shipped. Swagger UI is copied whole.

### Models

| Model | License | Commercial use | In the images | Evidence |
|---|---|---|---|---|
| Kokoro v1.0 and voices | Apache-2.0 | Yes; finding 6 | No | [model card](https://huggingface.co/hexgrad/Kokoro-82M), [release](https://github.com/thewh1teagle/kokoro-onnx/releases/tag/model-files-v1.0) |
| Whisper large-v3-turbo | MIT | Yes | No | [OpenAI](https://huggingface.co/openai/whisper-large-v3-turbo), [conversion](https://huggingface.co/dropbox-dash/faster-whisper-large-v3-turbo) at `0a363e9` |
| Silero VAD | MIT | Yes | Yes, in two packages | [repository](https://github.com/snakers4/silero-vad) |
| Smart Turn v3.2 | BSD-2-Clause | Yes | Yes, in Pipecat | [model card](https://huggingface.co/pipecat-ai/smart-turn-v3) |
| Qwen3.5 4B | Apache-2.0 | Yes | No | [model card](https://huggingface.co/Qwen/Qwen3.5-4B) |

`mobiuslabsgmbh/faster-whisper-large-v3-turbo` now redirects to `dropbox-dash`. The pinned
revision is still served. Another `WHISPER_MODEL` or language model has its own terms.

### Docker

- **NVIDIA image:** `python:3.14-slim-bookworm`, Debian 12, 155 Debian packages, CPython
  3.14.11 (PSF). Each Debian package has its copyright file.
- **AMD image:** `rocm/dev-ubuntu-24.04:7.2.4`, 330 packages. ROCm is MIT, NCSA, BSD and
  Apache-2.0, and ROCgdb is GPL-3.0. `hsa-amd-aqlprofile` (MIT) has
  no license file in its package, so the text is added here.
  The separately licensed Trace Decoder and AOCC parts are not in the image.
- **Both** include the `uv` program (MIT or Apache-2.0). `node:26` is used only to build.
- `ollama/ollama` (MIT) is started by Compose from Ollama's own image, not redistributed.

### Services the user can choose

Nothing here redistributes these. The person who enters the key accepts the terms.

- **OpenAI:** [Services Agreement](https://openai.com/policies/services-agreement/). No
  reselling of account access; no use of output to develop competing models.
- **Anthropic:** [Commercial Terms](https://www.anthropic.com/legal/commercial-terms)
  (2025-06-17): no competing products and no reselling without approval.
  [Usage Policy](https://www.anthropic.com/legal/aup) (2026-12-08): "All consumer-facing
  chatbots or AI agents that communicate directly with external users must disclose to
  users that they are interacting with AI rather than a human." Someone who hosts this for
  the public with Claude must do that.
- **LiteLLM:** MIT, except its `enterprise/` folder. **Ollama:** [terms](https://ollama.com/terms)
  for its site and cloud. **MCP servers:** each has its own.

The terms were read on the audit date. They change, and nothing here watches them.

## Not verified

- The versions of LAME, mpg123, FLAC, Ogg, Vorbis and Opus inside `soundfile`: the builder
  does not record them.
- License texts of the Rust libraries compiled into `tokenizers`, `hf-xet`, `pydantic-core`,
  `uv` and others. Most of those wheels name the licenses (nearly all MIT or Apache-2.0;
  `colored` in `hf-xet` is MPL-2.0) but leave the texts out. Only their authors can fix that.
- Which Lucide release the icons were drawn from.
- Wheels for Windows, macOS and ARM. Only Linux x86-64 was opened.
- Debian and Ubuntu packages one by one. Their own copyright files are relied on.
- Trademarks and export rules.

## How it was done

The lockfiles were read with Syft 1.58.0 and judged with Grant 0.8.1. The installed
packages were then opened inside the images, because registry data misses what a wheel
bundles: license files, the wheels' own SBOMs, library names, FFmpeg's `avcodec_license()`
and `avcodec_configuration()`, and strings in `libctranslate2`. Upstream claims were checked
at the matching tag. [README.md](README.md) says how to repeat it.
