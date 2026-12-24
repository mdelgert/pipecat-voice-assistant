// The bot audio waveform of the Pipecat Playground: dots when idle, bars while
// speaking. The drawing follows VoiceVisualizer in @pipecat-ai/client-react
// 1.13.0 (BSD 2-Clause, Daily; see THIRD_PARTY_NOTICES.md), without React.

const BARS = 3;
const WIDTH = 14; // of a bar, and of the gap between bars
const HEIGHT = 96;
const SCALE = 2;

// Frequency bands on the mel scale, 80 Hz to 10 kHz.
const mel = (hz) => 2595 * Math.log10(1 + hz / 700);
const hertz = (m) => 700 * (10 ** (m / 2595) - 1);
const step = (mel(10000) - mel(80)) / BARS;
const BANDS = Array.from({ length: BARS }, (_, i) => [
  hertz(mel(80) + i * step),
  hertz(mel(80) + (i + 1) * step),
]);

export function createWave(canvas) {
  const width = (BARS * 2 - 1) * WIDTH;
  canvas.width = width * SCALE;
  canvas.height = HEIGHT * SCALE;
  canvas.style.width = `${width}px`;
  canvas.style.height = `${HEIGHT}px`;
  const paint = canvas.getContext("2d");
  paint.scale(SCALE, SCALE);

  const levels = BANDS.map(() => 0);
  let audio = null;
  let analyser = null;
  let samples = null;
  let frame = 0;

  function draw() {
    paint.clearRect(0, 0, width, HEIGHT);
    paint.fillStyle = paint.strokeStyle = getComputedStyle(canvas).color;
    paint.lineCap = "round";
    paint.lineWidth = WIDTH;
    analyser?.getByteFrequencyData(samples);
    BANDS.forEach(([low, high], i) => {
      let value = 0;
      if (analyser) {
        const bin = (hz) => Math.round((hz / (audio.sampleRate / 2)) * (samples.length - 1));
        const band = samples.subarray(bin(low), bin(high));
        value = band.reduce((sum, v) => sum + v, 0) / band.length;
      }
      levels[i] = value < 1 ? Math.max(levels[i] - 1, 0) : levels[i] + (value - levels[i]) * 0.2;
      const x = i * WIDTH * 2 + WIDTH / 2;
      const length = Math.min((levels[i] / 255) * HEIGHT, HEIGHT - WIDTH);
      paint.beginPath();
      if (length > 0) {
        paint.moveTo(x, HEIGHT / 2 - length / 2);
        paint.lineTo(x, HEIGHT / 2 + length / 2);
        paint.stroke();
      } else {
        paint.arc(x, HEIGHT / 2, WIDTH / 2, 0, 2 * Math.PI);
        paint.fill();
      }
    });
    if (analyser) frame = requestAnimationFrame(draw);
  }

  function stop() {
    cancelAnimationFrame(frame);
    audio?.close();
    audio = analyser = null;
    levels.fill(0);
    draw();
  }

  draw();
  return {
    start(track) {
      stop();
      audio = new AudioContext();
      analyser = audio.createAnalyser();
      analyser.fftSize = 1024;
      samples = new Uint8Array(analyser.frequencyBinCount);
      audio.createMediaStreamSource(new MediaStream([track])).connect(analyser);
      draw();
    },
    stop,
    // A browser may hold the analyser back until the page is clicked.
    resume: () => audio?.state === "suspended" && audio.resume(),
    redraw: () => analyser || draw(),
  };
}
