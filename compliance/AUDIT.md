# License and redistribution audit

Date: 2026-12-29. Commit audited: `f22a085`. Published images opened: `2.1.0`
(`sha256:abc11ff5…`) and `2.1.0-rocm` (`sha256:152f283c…`) on ghcr.io.

Revised the same day against the vendors' own documents. The first version called both
images an "unresolved conflict". That was too strong: see "What changed in the revision".

This is an engineering audit, not legal advice. It records what the files and the vendors
say. The items marked **Lawyer** need one before they are settled.

## Summary

| You want to… | Result |
|---|---|
| Use it yourself, or inside a company | Nothing found that prevents it. NVIDIA's agreement applies to the CUDA libraries. |
| Use it commercially | No non-commercial license was found in any dependency or model. GPL duties begin when you give copies away. |
| Publish or fork the source code | Fine under GPL-3.0. The third-party parts are small, and their notices are now complete. |
| Publish the Docker images | **NVIDIA and Intel both permit it**, on conditions (findings 1 and 2). The images published so far lack required notices (finding 5). One GPL question stays open (finding 1). |
| Host it for others | The GPL has no network clause, so hosting alone does not require offering the server's source. The web page's JavaScript is sent to visitors and is GPL, so its source must be available to them. Settings links to this repository; a host that changes the page must link to its own source. |

### How sure each point is

| | What | Findings |
|---|---|---|
| **Confirmed failures** | The published images lack license texts and notices that MIT, BSD, Apache-2.0, ISC and Intel's license require, and do not say where the source of the GPL parts is. | 5 |
| **Duties, met by the next release** | Ship the notices. Say where the source is and keep it available. Ship NVIDIA's and Intel's files unmodified, under their own terms. | 1, 2, 5, 8 |
| **Unresolved** | Whether third-party GPL code and the proprietary libraries, loaded into one process, are one work under the GPL. No confirmed violation, and no clear permission. | 1, 2 |
| **Not a problem** | GPL programs that only sit in the same image: Debian's and Ubuntu's tools, ROCgdb. | 1 |

### The simplest compliant release

1. Publish release 2.2.0 from this change. The build stops if a notice is missing.
2. Remove the older builds from ghcr.io, once 2.2.0 is checked. All of them were built
   without the notices.
3. Optional, the owner's decision: add a GPL section 7 permission to this project's own
   code (finding 1). It costs nothing and settles the question for that code.

Nothing found requires removing CUDA or MKL from the images, or a different way of
distributing them. To remove the unresolved point too, get counsel's view or change the
design (finding 1).

## Findings

### 1. NVIDIA's libraries in the NVIDIA image — medium — Lawyer, for one question

**What is there.** `nvidia-cublas-cu12` 12.9.3.13, `nvidia-cuda-nvrtc-cu12` 12.9.86,
`nvidia-cudnn-cu12` 9.29.0.40, and the CUDA runtime linked statically into CTranslate2.

**NVIDIA permits redistributing them.** From the
[CUDA 12.9 EULA](https://docs.nvidia.com/cuda/archive/12.9.1/eula/index.html), whose terms
are also in the wheels, and the cuDNN license in its wheel:

| Clause | What it says | This image |
|---|---|---|
| 1.1.1 | You may distribute the listed parts "as incorporated in object code format into a software application" | They are part of the application |
| 1.1.2 | The application has "material additional functionality" | Yes |
| 1.1.2 | The parts "shall only be accessed by your application" | They are in its private Python environment |
| 1.1.2 | Your terms are "consistent with" NVIDIA's | The notices now say that the GPL does not cover these files and that NVIDIA's terms do |
| 1.2 | Not "as a stand-alone product"; notices kept | Yes |
| 2.3 | Linux files may be redistributed if "not modified in any way" | Installed from NVIDIA's own wheels |
| 2.6, Attachment A | Lists `libcudart_static.a`, `libcublas.so`, `libcublasLt.so`, `libnvblas.so`, `libnvrtc.so`, `libnvrtc-builtins.so`, and variations by version or architecture | All covered. The wheel's two `.alt` copies of NVRTC are not named there |
| cuDNN supplement, 2 | "the runtime files .so and .dll" | Covered |

**What is not a problem.** The GPL allows an
["aggregate"](https://www.gnu.org/licenses/gpl-faq.html#MereAggregation) of separate
programs "even when the licenses of the other software are nonfree or GPL-incompatible"
(GPL-3.0 section 5, last paragraph). `bash`, `coreutils` and the other system programs
are that. NVIDIA does the same: its `nvidia/cuda:12.9.1-base-ubuntu24.04` image holds
`libcudart` beside GPL programs (`bash`, `coreutils`, `grep`, `sed`, `tar`), and the
`runtime` image adds cuBLAS. This shows that sharing an image is normal. It does not
answer the next question, because those programs do not load CUDA.

**What is unresolved.** One Python process loads both kinds of code. Seen in the memory map
of a running copy: `libespeak-ng`, `libx264`, `libx265`, `libctranslate2`, `libcublas` and
`libcublasLt`. cuDNN and NVRTC were not loaded; cuBLAS can load NVRTC when it needs it.

| GPL part | License | Loaded by | Its own link to CUDA or MKL |
|---|---|---|---|
| This project | GPL-3.0-only | Python | Calls Faster-Whisper, which calls CTranslate2 |
| Phonemizer 3.6.0 | GPL-3.0-or-later | `kokoro_onnx` (MIT) imports it | None |
| eSpeak NG 1.52.0 | GPL-3.0-or-later | Phonemizer, through `ctypes` | None: needs only the C and C++ libraries |
| x264, x265 | GPL-2.0-or-later | PyAV's `libavcodec` | None: need only the C and C++ libraries |

- **For a conflict:** the FSF says modules "designed to run linked together in a shared
  address space" are "almost surely" one program, that
  [static or dynamic linking makes no difference](https://www.gnu.org/licenses/gpl-faq.html#GPLStaticVsDynamic),
  and that [containers do not change the answer](https://www.gnu.org/licenses/gpl-faq.html#AggregateContainers).
  One work would have to be under the GPL as a whole (section 5c), without further
  restrictions (section 10). NVIDIA forbids any use that would make its SDK "subject to an
  open source software license" (1.2; cuDNN 2.5).
- **Against:** no third-party GPL part links to, calls or was written for CUDA or MKL.
  They are separate, unmodified files, joined only by this project's code and permissive
  libraries. The FSF itself calls the line "a legal question, which ultimately judges will
  decide".
- **The System Library exception is a weak defense here.** The FSF says that libraries
  [shipped with the program](https://www.gnu.org/licenses/gpl-faq.html#WindowsRuntimeAndGPL)
  "won't be eligible for this exception anymore". It fits the driver's `libcuda` better,
  which comes from the host and is not in the image.
- NVIDIA lets you "develop and test applications released under" open source licenses
  (1.1.6). That sentence does not mention distribution.

**This project's own code is not the obstacle.** A copyright holder
[does not violate their own license](https://www.gnu.org/licenses/gpl-faq.html#DeveloperViolate),
and git shows one human author. People who pass the image on do need permission, which the
owner can give with the FSF's
[section 7 text](https://www.gnu.org/licenses/gpl-faq.html#GPLIncompatibleLibs). The owner
cannot give it for Phonemizer, eSpeak NG, x264 or x265. It is not added here, because it
changes the terms of the project.

**If certainty is wanted later:** run Phonemizer and eSpeak NG as a separate program and use
a PyAV without x264 and x265, or have the container fetch CUDA on first start (the AMD
image would still hold MKL). cuDNN also looks unused: CTranslate2 is built with
`WITH_CUDNN=OFF` and does not mention it. Removing it saves 1.1 GB and one agreement. None
of this was tried. The question stays open and under investigation: the README says so too.

### 2. Intel MKL inside CTranslate2 — medium — same open question as finding 1

PyPI says `ctranslate2` is MIT and the wheel has no license file. Its `libctranslate2` also
contains Intel oneMKL, linked statically: 2025.3 in 4.9.5 (NVIDIA image), according to the
build script and the library's own strings. The AMD image's 4.8.0 contains it too; its
version was not established.

**Intel permits this use.** Its
[oneMKL license FAQ](https://www.intel.com/content/www/us/en/developer/articles/tool/onemkl-license-faq.html)
says so directly:

> Is including this library in a publicly-available container such as Docker\* allowed?
> Yes, you can include oneMKL in a public container.

It also says there are "no royalty fees" and "no redistribution limits". It calls itself
"general guidance", is dated 2019-12-11, and defers to the Intel Simplified Software
License. That license (October 2022, in the `mkl` 2025.3.1 package) allows use and
redistribution in binary form if you:

- reproduce the copyright notice and the terms. The published images do not do this for
  MKL. **Fixed here**;
- do not use Intel's name to endorse a product;
- do not modify, reverse engineer or decompile it.

So nothing is wrong between this project and Intel once the notice is there. The last
condition is not in the GPL. It matters only if MKL and third-party GPL code are one work:
the open question of finding 1, in **both** images. The FAQ does not mention the GPL.

If certainty is wanted: a CTranslate2 built without MKL (its ARM wheel uses OpenBLAS).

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

### 4. OpenSSL 1.1.1 and Intel IPP inside OpenCV — low

`opencv-python-headless` 4.14.0.94 contains OpenSSL 1.1.1k, whose old license the FSF
considers incompatible with the GPL, and Intel's IPP, under the same license as MKL. Both
notices are in the wheel, so also in the published images.

No conflict was found, because the assistant does not load it. Pipecat's WebRTC transport
imports `cv2` only to convert a video frame, and the assistant uses only audio. It was
absent from the running process. It is a separate library in the same image. That would
change if video were added. OpenSSL 1.1.1k no longer gets upstream security fixes.

### 5. Images published without required notices — high — fixed for the next release

**This is the confirmed failure.** The images `2.1.0` and `2.1.0-rocm` lack:

- the license text of `ctranslate2`, `loguru`, `sentencex` and `tokenizers`, and of the
  libraries bundled inside `av`. MIT, BSD, Apache-2.0 and ISC require it;
- Intel's notice for MKL;
- this project's `LICENSE`, copyright notice and third-party notices;
- any directions to the source of the GPL parts (GPL-3.0 section 6).

They do contain the text of the GPL, in `/usr/share/common-licenses` and with Phonemizer,
though nothing connects it to this project or to eSpeak NG. `espeakng-loader` has no
license text either (finding 7). The page also sent browsers bundled JavaScript without its
notices, and `swagger-ui-bundle.js` pointed to a file that was not there.

`publish.yml` pushes on each version tag and on manual runs from `master`. The registry
held four builds for each kind of card when this was checked: `2.1.0`, `latest`, and two
others tagged by commit. No build step in any of the eight copies the notices. A fifth
pair, from `f22a085`, was published later that day with the same fault. There is no
`2.0.0` image. Any build made before this change is merged has the same fault.

This change adds everything above, and an image is no longer pushed if one is missing.
The owner has approved publishing 2.2.0 with the notices and then removing every older
build. GPL-3.0 section 8 restores the rights of someone who stops a violation, subject
to its time limits.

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

### 8. Offering the source of GPL parts — low

The notices now say where the exact source of each GPL and LGPL part is. GPL-3.0 section
6(d) allows another party's server with clear directions, and the FSF
[confirms it](https://www.gnu.org/licenses/gpl-faq.html#SourceAndBinaryOnDifferentSites).
The duty that remains: the source must stay available for as long as the images are.

GPL-2.0 section 3, which covers some Debian packages that are GPL-2.0-only, speaks of access
"from the same place". Pointing at Debian's archive is common practice, but less clearly
enough. The stricter options are to mirror the sources or make a written offer. This audit
makes no such offer in the owner's name.

### 9. What an image contains depends on the day it is built — low

The base images use moving tags (`python:3.14-slim-bookworm`), `apt-get` takes current
packages, and `uvx mcp-server-time` takes the newest dependencies, outside `uv.lock`. A
committed list cannot describe that, so each build writes its own SBOM.

### 10. The image label was incomplete — low — fixed for the next release

`org.opencontainers.image.licenses` said `GPL-3.0-only` for the whole image, which could be
read as putting NVIDIA's and Intel's files under the GPL. It now says
`GPL-3.0-only AND LicenseRef-Third-Party-Notices`.

### 11. More in the AMD image than it needs — low

`rocm/dev-ubuntu-24.04` is a development image. It brings ROCgdb (GPL-3.0), compilers,
headers and samples, and so more source to account for. A runtime base would be smaller.

## What changed in the revision

- "Unresolved conflict" for both images is withdrawn. The first version did not cite
  Intel's FAQ and did not separate programs that share an image from code that shares a
  process.
- "No copy of the GPL" in the published images was wrong. The other missing notices were
  confirmed again.
- OpenCV was said to share a process with GPL code. It is not loaded.
- Added: Intel IPP inside OpenCV, and the registry's contents.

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
- **Faster-Whisper** 1.2.1: MIT. **CTranslate2**: findings 1 and 2. **ONNX Runtime** 1.32.0: MIT,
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
- The published images other than `2.1.0` and `2.1.0-rocm`: only their build history was
  read.

## How it was done

The lockfiles were read with Syft 1.58.0 and judged with Grant 0.8.1. The installed
packages were then opened inside the images, because registry data misses what a wheel
bundles: license files, the wheels' own SBOMs, library names, FFmpeg's `avcodec_license()`
and `avcodec_configuration()`, and strings in `libctranslate2`. Upstream claims were checked
at the matching tag. [README.md](README.md) says how to repeat it.

The vendor and FSF pages were read on 2026-12-29. gnu.org did not answer that day, so its FAQ
was read from the [Internet Archive's copy of 2026-12-24](https://web.archive.org/web/20261224061503/https://www.gnu.org/licenses/gpl-faq.html).
Linking was checked from each library's list of needed libraries, the imports in the
installed packages, and the memory map of one running copy of the NVIDIA image. The AMD
image was not run.
