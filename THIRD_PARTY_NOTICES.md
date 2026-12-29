# Third-party notices

pipecat-voice-assistant is licensed under the [GNU General Public License, version
3](LICENSE). It uses the software and models below, each under its own license. The
license of this project does not replace theirs.

- **This repository** holds only a little third-party work: the parts named under
  "In this repository".
- **The Docker images** hold most of the rest. In an image, this file, the license texts
  that packages leave out (`compliance/licenses/`) and the SBOM are in `/app`. The other
  texts are beside each package: `/app/server/.venv/lib/python3.*/site-packages/*.dist-info/`,
  `/usr/share/doc/*/copyright` for Debian and Ubuntu packages, and
  `/opt/rocm/share/doc/` for ROCm.
- **The web page** comes with `client/dist/THIRD_PARTY_LICENSES.txt` and the
  `swagger-ui` license files, which the build writes beside it.
- **The speech and language models** are not in the repository or the images. Your
  computer downloads them from their publishers.

What was checked, what is still open and what needs a lawyer is in
[compliance/AUDIT.md](compliance/AUDIT.md). The machine-readable list is
[compliance/sbom.cdx.json](compliance/sbom.cdx.json) (CycloneDX).

## Source code

The images contain programs under the GPL and LGPL. Their source is public:

- **This project:** <https://github.com/mdelgert/pipecat-voice-assistant>, at the commit
  in the image's `org.opencontainers.image.revision` label.
- **FFmpeg, x264, x265, LAME, GnuTLS, GMP, Nettle and others inside `av`:** the "Included in
  other packages" table gives each version. [compliance/components.json](compliance/components.json)
  has the address of each source archive, and
  <https://github.com/PyAV-Org/pyav-ffmpeg/tree/9.1-2> has the build scripts and patches.
- **eSpeak NG** (inside `espeakng-loader`): <https://github.com/espeak-ng/espeak-ng/tree/1.52.0>.
- **libsndfile** (inside `soundfile`): <https://github.com/bastibe/libsndfile-binaries>.
- **Phonemizer, num2words** and the other Python packages: the source archives on
  <https://pypi.org>, at the versions below.
- **Debian packages:** <https://snapshot.debian.org>, or `apt-get source PACKAGE=VERSION`.
  **Ubuntu packages** (AMD image): <https://launchpad.net/ubuntu/+source>.
  `dpkg-query -W` in the image lists them with their versions.
- **ROCm, ROCgdb among it** (AMD image): <https://github.com/ROCm>, tag `rocm-7.2.4`.

## Notices that must be shown

- This software contains NVIDIA libraries (cuBLAS, cuDNN, NVRTC and the CUDA runtime),
  © NVIDIA Corporation, under NVIDIA's own license agreements. They are not open source.
  The agreements are in the `nvidia_*.dist-info/licenses` folders. The GPL does not cover
  these files. NVIDIA lets them be passed on unmodified, as part of this application and
  not on their own.
- This software contains the Intel® oneAPI Math Kernel Library, © Intel Corporation, under
  the [Intel Simplified Software License](compliance/licenses/intel-mkl.txt). It is not
  open source, and the GPL does not cover it. It may be passed on unmodified, with that
  license. OpenCV contains Intel® Integrated Performance Primitives under the same license.
- This product includes software developed by the OpenSSL Project for use in the OpenSSL
  Toolkit (<http://www.openssl.org/>), and cryptographic software written by Eric Young
  (eay@cryptsoft.com).
- Portions of this software are copyright © The FreeType Project (<https://freetype.org>).
  All rights reserved.
- This software is based in part on the work of the Independent JPEG Group.
- FFmpeg is a trademark of Fabrice Bellard. x264 is © the x264 project, x265 © MulticoreWare, Inc.

## Models

- **Kokoro-82M** and its voices, by hexgrad: Apache License 2.0. ONNX conversion by
  taylorchu and thewh1teagle. Its CC BY training audio:
  [Koniwa](https://github.com/koniwa/koniwa) `tnc` ([CC BY 3.0](https://creativecommons.org/licenses/by/3.0/))
  and [SIWIS](https://datashare.ed.ac.uk/handle/10283/2353) ([CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)).
- **Whisper large-v3-turbo**, © OpenAI: MIT. CTranslate2 conversion by Mobius Labs: MIT.
- **Silero VAD**, © Silero Team: MIT. Included in `pipecat-ai` and `faster-whisper`.
- **Smart Turn v3.2**, © Daily: BSD 2-Clause. Included in `pipecat-ai`.
- **Qwen3.5 4B**, by Alibaba Cloud: Apache License 2.0. Ollama downloads it.

## In this repository

`server/bot.py` started from the Pipecat CLI quickstart template
(https://github.com/pipecat-ai/pipecat), used under this license:

```
BSD 2-Clause License

Copyright (c) 2024–2026, Daily

Redistribution and use in source and binary forms, with or without
modification, are permitted provided that the following conditions are met:

1. Redistributions of source code must retain the above copyright notice, this
   list of conditions and the following disclaimer.

2. Redistributions in binary form must reproduce the above copyright notice,
   this list of conditions and the following disclaimer in the documentation
   and/or other materials provided with the distribution.

THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS"
AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE
DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR CONTRIBUTORS BE LIABLE
FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL
DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR
SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER
CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY,
OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE
OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.
```


The button icons in `client/src` and the icons in `docs/images` are drawn from
[Lucide](https://lucide.dev): ISC License, with some icons from Feather under the MIT
License. The full text is in [client/licenses/lucide.txt](client/licenses/lucide.txt).

The files in `compliance/licenses/` and `client/licenses/` are other projects' license
texts, copied unchanged.

## Included in other packages

Written by `scripts/licenses.sh update` from `compliance/components.json`. Do not edit the
tables by hand.

| Component | Version | License | Included in | Where it ships | License text |
|---|---|---|---|---|---|
<!-- begin: extras -->
| SVT-AV1 | 4.3.0 | BSD-3-Clause-Clear | av@19.1.0 | images | compliance/licenses/svt-av1.txt, compliance/licenses/svt-av1-PATENTS.txt |
| alsa-lib | 1.2.16.1 | LGPL-2.1-or-later | av@19.1.0 | images | compliance/licenses/LGPL-2.1.txt |
| cpu_features | bundled | Apache-2.0 | ctranslate2@4.9.5 | images | compliance/licenses/cpu_features.txt |
| cuda-cudart-static | 12.8.90 | LicenseRef-NVIDIA-Proprietary | ctranslate2@4.9.5 | docker-cuda | license files of the nvidia-* wheels |
| dav1d | 1.6.0 | BSD-2-Clause | av@19.1.0 | images | compliance/licenses/dav1d.txt |
| espeak-ng | 1.52.0 | GPL-3.0-or-later | espeakng-loader@0.2.4 | images | LICENSE |
| faster-whisper-large-v3-turbo | 0a363e9161cbc7ed1431 | MIT |  | not shipped; downloaded by the user | compliance/licenses/whisper.txt |
| ffmpeg | 9.1 | GPL-3.0-or-later | av@19.1.0 | images | compliance/licenses/ffmpeg-LICENSE.md, LICENSE |
| freetype | 2.15.0 | FTL | av@19.1.0 | images | compliance/licenses/freetype.txt |
| fribidi | 1.0.18 | LGPL-2.1-or-later | av@19.1.0 | images | compliance/licenses/LGPL-2.1.txt |
| gmp | 6.3.0 | LGPL-3.0-or-later OR GPL-2.0-or-later | av@19.1.0 | images | compliance/licenses/LGPL-3.0.txt |
| gnutls | 3.8.14 | LGPL-2.1-or-later | av@19.1.0 | images | compliance/licenses/LGPL-2.1.txt |
| harfbuzz | 15.2.0 | MIT-Modern-Variant | av@19.1.0 | images | compliance/licenses/harfbuzz.txt |
| hsa-amd-aqlprofile | 1.0.0.70204 | MIT |  | docker-rocm | compliance/licenses/hsa-amd-aqlprofile.txt |
| intel-mkl | 2025.3 | LicenseRef-Intel-Simplified | ctranslate2@4.9.5 | images | compliance/licenses/intel-mkl.txt |
| kokoro-v1.0.onnx | v1.0 | Apache-2.0 |  | not shipped; downloaded by the user | compliance/licenses/Apache-2.0.txt |
| lame (flame) | 7f495df1fab3872e51bd | LGPL-2.0-or-later | av@19.1.0 | images | compliance/licenses/lame.txt |
| libass | 0.17.5 | ISC | av@19.1.0 | images | compliance/licenses/libass.txt |
| libgomp | 8.5.0-28.el8_10 | GPL-3.0-or-later WITH GCC-exception-3.1 | ctranslate2@4.9.5 | images | LICENSE, compliance/licenses/GCC-exception-3.1.txt |
| libsndfile | 1.2.2 | LGPL-2.1-or-later | soundfile@0.13.1 | images | compliance/licenses/LGPL-2.1.txt |
| libsndfile codecs: FLAC, Ogg, Vorbis, Opus | unverified | BSD-3-Clause | soundfile@0.13.1 | images | compliance/licenses/flac.txt, compliance/licenses/ogg.txt, compliance/licenses/vorbis.txt, compliance/licenses/opus.txt |
| libsndfile codecs: LAME, mpg123 | unverified | LGPL-2.0-or-later AND LGPL-2.1-only | soundfile@0.13.1 | images | compliance/licenses/lame.txt, compliance/licenses/LGPL-2.1.txt |
| libtasn1 | 4.21.0 | LGPL-2.1-or-later | av@19.1.0 | images | compliance/licenses/LGPL-2.1.txt |
| libunibreak | 8.0.1 | Zlib | av@19.1.0 | images | compliance/licenses/libunibreak.txt |
| libunistring | 1.5 | LGPL-3.0-or-later OR GPL-2.0-or-later | av@19.1.0 | images | compliance/licenses/LGPL-3.0.txt |
| libvmaf | 3.2.1 | BSD-2-Clause-Patent | av@19.1.0 | images | compliance/licenses/libvmaf.txt |
| libvpl | 2.18.0 | MIT | av@19.1.0 | images | compliance/licenses/libvpl.txt |
| libvpx | 1.17.0 | BSD-3-Clause | av@19.1.0 | images | compliance/licenses/libvpx.txt, compliance/licenses/libvpx-PATENTS.txt |
| libwebp | 1.6.0 | BSD-3-Clause | av@19.1.0 | images | compliance/licenses/libwebp.txt, compliance/licenses/libwebp-PATENTS.txt |
| lucide | unverified | ISC AND MIT |  | client (icons drawn into index.html and docs/images) | client/licenses/lucide.txt |
| mcp-server-time | 2026.12.25 | MIT |  | images | in its wheel |
| nettle | 4.0 | LGPL-3.0-or-later OR GPL-2.0-or-later | av@19.1.0 | images | compliance/licenses/LGPL-3.0.txt |
| oneDNN | 3.5.3 | Apache-2.0 | ctranslate2@4.9.5 | images | compliance/licenses/onednn.txt, compliance/licenses/onednn-THIRD-PARTY-PROGRAMS.txt |
| opus | 1.6.1 | BSD-3-Clause | av@19.1.0 | images | compliance/licenses/opus.txt |
| qwen3.5:4b | e0b8c85c75aa | Apache-2.0 |  | not shipped; downloaded by the user | compliance/licenses/Apache-2.0.txt |
| silero_vad.onnx | pipecat-ai 1.19.0 | MIT | pipecat-ai@1.19.0 | images | compliance/licenses/silero-vad.txt |
| silero_vad_v6.onnx | 6 | MIT | faster-whisper@1.2.1 | images | compliance/licenses/silero-vad.txt |
| smart-turn-v3.2-cpu.onnx | 3.2 | BSD-2-Clause | pipecat-ai@1.19.0 | images | compliance/licenses/smart-turn.txt |
| spdlog | bundled | MIT | ctranslate2@4.9.5 | images | compliance/licenses/spdlog.txt |
| uv | 0.13.12 | MIT OR Apache-2.0 |  | images | compliance/licenses/uv-MIT.txt, compliance/licenses/Apache-2.0.txt |
| voices-v1.0.bin | v1.0 | Apache-2.0 |  | not shipped; downloaded by the user | compliance/licenses/Apache-2.0.txt |
| whisper-large-v3-turbo | 41f01f3fe87f28c78e2f | MIT |  | not shipped; downloaded by the user | compliance/licenses/whisper.txt |
| x264 | 0480cb05fa188d37ae87 | GPL-2.0-or-later | av@19.1.0 | images | compliance/licenses/GPL-2.0.txt |
| x265 | 4.4 | GPL-2.0-or-later | av@19.1.0 | images | compliance/licenses/GPL-2.0.txt |
<!-- end -->

## Python and JavaScript packages

Every package in `server/uv.lock` and `client/package-lock.json`, for every platform.
Some are for development or for Windows only, and are not in the images.

| Package | Version | Source | License |
|---|---|---|---|
<!-- begin: packages -->
| @babel/runtime | 7.29.20 | npm | MIT |
| @daily-co/daily-js | 0.96.0 | npm | BSD-2-Clause |
| @pipecat-ai/client-js | 1.20.0 | npm | BSD-2-Clause |
| @pipecat-ai/small-webrtc-transport | 1.12.1 | npm | BSD-2-Clause |
| @scarf/scarf | 1.4.0 | npm | Apache-2.0 |
| @sentry-internal/browser-utils | 8.55.2 | npm | MIT |
| @sentry-internal/feedback | 8.55.2 | npm | MIT |
| @sentry-internal/replay | 8.55.2 | npm | MIT |
| @sentry-internal/replay-canvas | 8.55.2 | npm | MIT |
| @sentry/browser | 8.55.2 | npm | MIT |
| @sentry/core | 8.55.2 | npm | MIT |
| @types/events | 3.0.3 | npm | MIT |
| agent-detector | 2.0.0 | pypi | MIT |
| aiofiles | 25.1.0 | pypi | Apache-2.0 |
| aiohappyeyeballs | 2.7.1 | pypi | PSF-2.0 |
| aiohttp | 3.14.5 | pypi | Apache-2.0 AND MIT |
| aioice | 0.15.1 | pypi | BSD-3-Clause |
| aiortc | 1.18.0 | pypi | BSD-3-Clause |
| aiosignal | 1.4.0 | pypi | Apache-2.0 |
| annotated-doc | 0.0.7 | pypi | MIT |
| annotated-types | 0.8.0 | pypi | MIT |
| anthropic | 1.17.0 | pypi | MIT |
| anyio | 4.16.0 | pypi | MIT |
| argon2-cffi | 25.1.0 | pypi | MIT |
| argon2-cffi-bindings | 26.2.0 | pypi | MIT |
| attrs | 26.1.0 | pypi | MIT |
| av | 18.1.1 | pypi | BSD-3-Clause AND GPL-3.0-or-later |
| av | 19.1.0 | pypi | BSD-3-Clause AND GPL-3.0-or-later |
| bowser | 2.15.1 | npm | MIT |
| certifi | 2026.11.20 | pypi | MPL-2.0 |
| cffi | 2.1.1 | pypi | MIT-0 |
| charset-normalizer | 3.5.3 | pypi | MIT |
| click | 8.5.1 | pypi | BSD-3-Clause |
| clone-deep | 4.0.1 | npm | MIT |
| cloudpickle | 3.1.3 | pypi | BSD-3-Clause |
| colorama | 0.4.6 | pypi | BSD-3-Clause |
| cryptography | 51.0.1 | pypi | Apache-2.0 OR BSD-3-Clause |
| ctranslate2 | 4.9.5 | pypi | MIT AND Apache-2.0 AND LicenseRef-Intel-Simplified AND LicenseRef-NVIDIA-Proprietary |
| dequal | 2.0.3 | npm | MIT |
| detect-installer | 0.2.1 | pypi | 0BSD |
| dlinfo | 2.0.0 | pypi | MIT |
| dnspython | 2.9.2 | pypi | ISC |
| docopt | 0.6.2 | pypi | MIT |
| docstring-parser | 0.18.0 | pypi | MIT |
| email-validator | 2.4.0 | pypi | Unlicense |
| espeakng-loader | 0.2.4 | pypi | MIT AND GPL-3.0-or-later |
| events | 3.3.0 | npm | MIT |
| fastapi | 0.168.5 | pypi | MIT |
| fastapi-cli | 0.0.35 | pypi | MIT |
| fastapi-cloud-cli | 0.29.3 | pypi | MIT |
| fastar | 0.12.0 | pypi | MIT |
| faster-whisper | 1.2.1 | pypi | MIT |
| filelock | 4.7.0 | pypi | MIT |
| flatbuffers | 26.12.11 | pypi | Apache-2.0 |
| frozenlist | 1.8.0 | pypi | Apache-2.0 |
| fsspec | 2026.9.0 | pypi | BSD-3-Clause |
| google-crc32c | 1.9.1 | pypi | Apache-2.0 |
| googleapis-common-protos | 1.76.0 | pypi | Apache-2.0 |
| h11 | 0.16.0 | pypi | MIT |
| h2 | 4.4.1 | pypi | MIT |
| hf-xet | 1.8.2 | pypi | Apache-2.0 |
| hpack | 4.2.0 | pypi | MIT |
| httpcore | 1.0.9 | pypi | BSD-3-Clause |
| httpcore2 | 2.18.2 | pypi | BSD-3-Clause |
| httptools | 0.9.0 | pypi | MIT |
| httpx | 0.29.0 | pypi | BSD-3-Clause |
| httpx2 | 2.18.2 | pypi | BSD-3-Clause |
| httpx2-jsfetch | 1.0 | pypi | BSD-3-Clause |
| huggingface-hub | 2.8.0 | pypi | Apache-2.0 |
| hyperframe | 6.2.1 | pypi | MIT |
| idna | 3.22 | pypi | BSD-3-Clause |
| ifaddr | 0.2.0 | pypi | MIT |
| is-plain-object | 2.0.4 | npm | MIT |
| isobject | 3.0.1 | npm | MIT |
| itsdangerous | 2.2.0 | pypi | BSD-3-Clause |
| jinja2 | 3.1.6 | pypi | BSD-3-Clause |
| jiter | 0.21.0 | pypi | MIT |
| joblib | 1.6.0 | pypi | BSD-3-Clause |
| jsonschema | 4.26.0 | pypi | MIT |
| jsonschema-specifications | 2025.9.1 | pypi | MIT |
| kind-of | 6.0.3 | npm | MIT |
| kokoro-onnx | 0.6.1 | pypi | MIT |
| lodash | 4.18.1 | npm | MIT |
| loguru | 0.7.3 | pypi | MIT |
| loudness | 0.2.0 | pypi | MIT |
| markdown | 3.11.5 | pypi | BSD-3-Clause |
| markdown-it-py | 4.4.0 | pypi | MIT |
| markupsafe | 3.0.4 | pypi | BSD-3-Clause |
| mcp | 2.4.1 | pypi | MIT |
| mcp-types | 2.4.1 | pypi | MIT |
| mdurl | 0.1.2 | pypi | MIT |
| multidict | 7.3.0 | pypi | Apache-2.0 |
| nodeenv | 1.12.0 | pypi | BSD-3-Clause |
| num2words | 0.5.14 | pypi | LGPL-2.1-or-later |
| numpy | 2.4.6 | pypi | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0 |
| numpy | 2.5.5 | pypi | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0 |
| nvidia-cublas-cu12 | 12.9.3.13 | pypi | LicenseRef-NVIDIA-Proprietary |
| nvidia-cuda-nvrtc-cu12 | 12.9.86 | pypi | LicenseRef-NVIDIA-Proprietary |
| nvidia-cudnn-cu12 | 9.29.0.40 | pypi | LicenseRef-NVIDIA-Proprietary |
| onnxruntime | 1.32.0 | pypi | MIT |
| openai | 3.76.1 | pypi | Apache-2.0 |
| opencv-python-headless | 4.14.0.94 | pypi | Apache-2.0 AND MIT AND LGPL-2.1-or-later AND OpenSSL AND LicenseRef-Intel-Simplified |
| opentelemetry-api | 1.46.2 | pypi | Apache-2.0 |
| opentelemetry-exporter-http-transport | 0.67b2 | pypi | Apache-2.0 |
| opentelemetry-exporter-otlp-common | 0.67b2 | pypi | Apache-2.0 |
| opentelemetry-exporter-otlp-proto-common | 1.46.2 | pypi | Apache-2.0 |
| opentelemetry-exporter-otlp-proto-http | 1.46.2 | pypi | Apache-2.0 |
| opentelemetry-proto | 1.46.2 | pypi | Apache-2.0 |
| opentelemetry-sdk | 1.46.2 | pypi | Apache-2.0 |
| opentelemetry-semantic-conventions | 0.67b2 | pypi | Apache-2.0 |
| packaging | 26.4 | pypi | Apache-2.0 OR BSD-2-Clause |
| phonemizer | 3.6.0 | pypi | GPL-3.0-only OR GPL-3.0-or-later |
| pillow | 13.0.0 | pypi | MIT-CMU |
| pipecat-ai | 1.19.0 | pypi | BSD-2-Clause |
| pipecat-ai-prebuilt | 1.7.0 | pypi | BSD-2-Clause |
| pipecat-resampler | 0.4.0 | pypi | BSD-2-Clause |
| propcache | 0.5.4 | pypi | Apache-2.0 |
| protobuf | 6.33.6 | pypi | BSD-3-Clause |
| pycparser | 3.12 | pypi | BSD-3-Clause |
| pydantic | 2.14.4 | pypi | MIT |
| pydantic-core | 2.50.5 | pypi | MIT |
| pydantic-extra-types | 2.11.1 | pypi | MIT |
| pydantic-settings | 2.16.4 | pypi | MIT |
| pyee | 13.0.1 | pypi | MIT |
| pyee | 16.1.2 | pypi | MIT |
| pygments | 2.21.1 | pypi | BSD-2-Clause |
| pyjwt | 2.15.1 | pypi | MIT |
| pylibsrtp | 1.2.0 | pypi | BSD-3-Clause |
| pyopenssl | 26.5.1 | pypi | Apache-2.0 |
| pyright | 1.1.414 | pypi | MIT |
| python-dotenv | 1.2.4 | pypi | BSD-3-Clause |
| python-multipart | 0.0.37 | pypi | Apache-2.0 |
| pywin32 | 312 | pypi | PSF-2.0 |
| pyyaml | 6.0.5 | pypi | MIT |
| referencing | 0.37.0 | pypi | MIT |
| requests | 2.34.2 | pypi | Apache-2.0 |
| rich | 15.0.0 | pypi | MIT |
| rich-toolkit | 0.20.6 | pypi | MIT |
| rignore | 0.8.1 | pypi | MIT |
| rpds-py | 2026.9.1 | pypi | MIT |
| ruff | 0.17.8 | pypi | MIT |
| rxjs | 7.8.2 | npm | Apache-2.0 |
| segno | 1.6.6 | pypi | BSD-3-Clause |
| sentencex | 1.0.38 | pypi | MIT |
| sentry-sdk | 3.1.0 | pypi | MIT |
| shallow-clone | 3.0.1 | npm | MIT |
| shellingham | 1.5.4 | pypi | ISC |
| sniffio | 1.3.1 | pypi | MIT OR Apache-2.0 |
| soundfile | 0.13.1 | pypi | BSD-3-Clause AND LGPL-2.1-or-later |
| sse-starlette | 4.0.2 | pypi | BSD-3-Clause |
| starlette | 1.11.2 | pypi | BSD-3-Clause |
| swagger-ui-dist | 5.36.0 | npm | Apache-2.0 |
| tokenizers | 0.23.3 | pypi | Apache-2.0 |
| tqdm | 4.70.2 | pypi | MPL-2.0 AND MIT |
| truststore | 0.10.5 | pypi | MIT |
| tslib | 2.9.1 | npm | 0BSD |
| typed-emitter | 2.1.0 | npm | MIT |
| typer | 0.29.5 | pypi | MIT |
| typing-extensions | 4.16.0 | pypi | PSF-2.0 |
| typing-inspection | 0.4.5 | pypi | MIT |
| urllib3 | 2.8.1 | pypi | MIT |
| uuid | 11.1.1 | npm | MIT |
| uvicorn | 0.58.0 | pypi | BSD-3-Clause |
| uvloop | 0.24.0 | pypi | MIT |
| wait-for2 | 0.4.1 | pypi | Apache-2.0 |
| watchfiles | 1.3.0 | pypi | MIT |
| websockets | 17.4 | pypi | BSD-3-Clause |
| win32-setctime | 1.2.1 | pypi | MIT |
| yarl | 1.25.1 | pypi | Apache-2.0 |
<!-- end -->
