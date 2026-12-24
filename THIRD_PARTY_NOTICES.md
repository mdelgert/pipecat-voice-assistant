# Third-party notices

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

The web client bundles `@pipecat-ai/client-js` and
`@pipecat-ai/small-webrtc-transport` (BSD 2-Clause, Daily) and their
dependencies when it is built. The built files are not committed.

`client/src/wave.js` follows the drawing code of `VoiceVisualizer` in
`@pipecat-ai/client-react` 1.13.0, and the transcript and Events panel follow
the layout of the Pipecat Playground (`@pipecat-ai/voice-ui-kit`). Both are
BSD 2-Clause, Copyright (c) Daily, under the license text above.

The button icons are drawn from [Lucide](https://lucide.dev) (ISC License,
Copyright (c) Lucide Contributors), the set T3 Code uses. The colours follow T3
Code's dark theme. T3 Code's icon is copied from the local install when the
client is built, and is not part of this repository.
