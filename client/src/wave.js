/** The waveform in the composer: the microphone while it listens, the assistant
 * while it speaks. It only reads levels from a track; nothing is sent or kept. */
const BARS = 21;

export function createWave(canvas) {
  const paint = canvas.getContext("2d");
  const still = matchMedia("(prefers-reduced-motion: reduce)");
  let audio = null;
  let source = null;
  let analyser = null;
  let track = null;
  let frame = 0;

  function draw() {
    const { width, height } = canvas;
    paint.clearRect(0, 0, width, height);
    paint.fillStyle = getComputedStyle(canvas).color;
    const samples = new Uint8Array(analyser.frequencyBinCount);
    analyser.getByteFrequencyData(samples);
    const step = width / BARS;
    for (let i = 0; i < BARS; i++) {
      // Speech is mostly in the low bins: those in the middle, fading to dots.
      const away = Math.abs(i - (BARS - 1) / 2);
      const level = still.matches ? 0.4 : samples[2 + Math.round(away) * 3] / 255;
      const size = Math.max(step * 0.45, level * height * (1 - away / BARS));
      paint.beginPath();
      paint.roundRect(i * step + step * 0.27, (height - size) / 2, step * 0.45, size, step);
      paint.fill();
    }
    if (!still.matches) frame = requestAnimationFrame(draw);
  }

  return {
    /** Draw this track, or nothing. */
    show(next) {
      if (next === track) return;
      track = next;
      cancelAnimationFrame(frame);
      source?.disconnect();
      source = null;
      if (!track) return;
      audio ??= new AudioContext();
      analyser = audio.createAnalyser();
      analyser.fftSize = 256;
      source = audio.createMediaStreamSource(new MediaStream([track]));
      source.connect(analyser);
      draw();
    },
    // A browser may hold the analyser back until the page is clicked.
    resume: () => audio?.state === "suspended" && audio.resume(),
  };
}
