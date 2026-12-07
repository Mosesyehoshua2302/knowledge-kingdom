// The API takes audio/webm or audio/wav. Chrome and Firefox record webm. Safari records mp4, so
// its recording is decoded and written as a 16 kHz mono WAV: about 5.8 MB for 3 minutes,
// under the 10 MB limit.

export const WAV_RATE = 16000;

/** 16-bit PCM mono WAV file from float samples in [-1, 1]. */
export function encodeWav(samples: Float32Array, sampleRate: number = WAV_RATE): Blob {
  const buffer = new ArrayBuffer(44 + samples.length * 2);
  const view = new DataView(buffer);
  const text = (offset: number, value: string) => {
    for (let i = 0; i < value.length; i++) view.setUint8(offset + i, value.charCodeAt(i));
  };
  text(0, "RIFF");
  view.setUint32(4, 36 + samples.length * 2, true);
  text(8, "WAVE");
  text(12, "fmt ");
  view.setUint32(16, 16, true); // PCM header size
  view.setUint16(20, 1, true); // PCM
  view.setUint16(22, 1, true); // mono
  view.setUint32(24, sampleRate, true);
  view.setUint32(28, sampleRate * 2, true); // byte rate
  view.setUint16(32, 2, true); // block align
  view.setUint16(34, 16, true); // bits per sample
  text(36, "data");
  view.setUint32(40, samples.length * 2, true);
  for (let i = 0; i < samples.length; i++) {
    const clamped = Math.max(-1, Math.min(1, samples[i] ?? 0));
    view.setInt16(44 + i * 2, clamped < 0 ? clamped * 0x8000 : clamped * 0x7fff, true);
  }
  return new Blob([buffer], { type: "audio/wav" });
}

export interface Uploadable {
  blob: Blob;
  contentType: "audio/webm" | "audio/wav";
}

/** Turn what MediaRecorder produced into something the answer route accepts. */
export async function toUploadable(blob: Blob): Promise<Uploadable> {
  const type = blob.type.toLowerCase();
  if (type.startsWith("audio/webm")) return { blob: new Blob([blob], { type: "audio/webm" }), contentType: "audio/webm" };
  if (type.startsWith("audio/wav") || type.startsWith("audio/x-wav")) return { blob: new Blob([blob], { type: "audio/wav" }), contentType: "audio/wav" };
  const Ctx = window.AudioContext ?? (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
  if (!Ctx) throw new Error("This browser cannot prepare the recording. Try Chrome, Firefox or Safari 14.1 or newer.");
  const context = new Ctx();
  try {
    const decoded = await context.decodeAudioData(await blob.arrayBuffer());
    const frames = Math.max(1, Math.ceil(decoded.duration * WAV_RATE));
    const offline = new OfflineAudioContext(1, frames, WAV_RATE);
    const source = offline.createBufferSource();
    source.buffer = decoded;
    source.connect(offline.destination);
    source.start();
    const rendered = await offline.startRendering();
    return { blob: encodeWav(rendered.getChannelData(0), WAV_RATE), contentType: "audio/wav" };
  } finally {
    void context.close();
  }
}
