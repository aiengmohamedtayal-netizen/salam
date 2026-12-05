/**
 * Client-side 16-bit PCM RIFF/WAV encoder for browser microphone recordings.
 *
 * Preserves the decoded sample rate and channel layout without extra normalization,
 * denoising, or silence trimming so server-side inference preprocessing stays
 * identical to training.
 */

function writeAscii(view, offset, text) {
  for (let i = 0; i < text.length; i++) {
    view.setUint8(offset + i, text.charCodeAt(i));
  }
}

function createEncoderError(code, message) {
  const err = new Error(message);
  err.code = code;
  return err;
}

/**
 * Check whether an ArrayBuffer begins with a RIFF/WAVE header.
 * @param {ArrayBuffer} buffer
 * @returns {boolean}
 */
export function hasWavSignature(buffer) {
  if (!buffer || buffer.byteLength < 12) return false;
  const view = new DataView(buffer);
  const riff =
    String.fromCharCode(view.getUint8(0), view.getUint8(1), view.getUint8(2), view.getUint8(3));
  const wave =
    String.fromCharCode(view.getUint8(8), view.getUint8(9), view.getUint8(10), view.getUint8(11));
  return (riff === 'RIFF' || riff === 'RF64') && wave === 'WAVE';
}

/**
 * Encode an AudioBuffer (mono, stereo, or multi-channel) into a standard
 * 16-bit signed PCM RIFF/WAV Blob, preserving original sample rate and channels.
 *
 * @param {AudioBuffer} audioBuffer
 * @returns {Blob}
 */
export function encodeAudioBufferToWav(audioBuffer) {
  if (!audioBuffer || typeof audioBuffer.getChannelData !== 'function') {
    throw createEncoderError('AUDIO_DECODE_FAILED', 'Invalid audio buffer provided.');
  }

  const numChannels = Math.max(1, Number(audioBuffer.numberOfChannels) || 1);
  const sampleRate = Math.round(Number(audioBuffer.sampleRate) || 0);
  const numFrames = Number(audioBuffer.length) || 0;

  if (sampleRate <= 0 || numFrames <= 0) {
    throw createEncoderError('AUDIO_DECODE_FAILED', 'Decoded audio contains no samples.');
  }

  const channelData = [];
  for (let ch = 0; ch < numChannels; ch++) {
    channelData.push(audioBuffer.getChannelData(ch));
  }

  const bytesPerSample = 2; // 16-bit signed PCM
  const blockAlign = numChannels * bytesPerSample;
  const byteRate = sampleRate * blockAlign;
  const dataSize = numFrames * blockAlign;
  const buffer = new ArrayBuffer(44 + dataSize);
  const view = new DataView(buffer);

  // RIFF chunk descriptor
  writeAscii(view, 0, 'RIFF');
  view.setUint32(4, 36 + dataSize, true);
  writeAscii(view, 8, 'WAVE');

  // fmt sub-chunk
  writeAscii(view, 12, 'fmt ');
  view.setUint32(16, 16, true); // PCM subchunk size
  view.setUint16(20, 1, true); // AudioFormat = 1 (PCM)
  view.setUint16(22, numChannels, true);
  view.setUint32(24, sampleRate, true);
  view.setUint32(28, byteRate, true);
  view.setUint16(32, blockAlign, true);
  view.setUint16(34, 16, true); // BitsPerSample

  // data sub-chunk
  writeAscii(view, 36, 'data');
  view.setUint32(40, dataSize, true);

  // Interleave float32 [-1, 1] channels into signed 16-bit little-endian PCM
  let offset = 44;
  for (let i = 0; i < numFrames; i++) {
    for (let ch = 0; ch < numChannels; ch++) {
      const sample = channelData[ch][i];
      const clamped = Number.isFinite(sample) ? Math.max(-1, Math.min(1, sample)) : 0;
      const pcm = clamped < 0 ? Math.round(clamped * 0x8000) : Math.round(clamped * 0x7fff);
      view.setInt16(offset, pcm, true);
      offset += 2;
    }
  }

  return new Blob([buffer], { type: 'audio/wav' });
}

/**
 * Decode a MediaRecorder Blob using Web Audio API and return a 16-bit PCM WAV Blob.
 * Always releases and closes the AudioContext in finally.
 *
 * @param {Blob} blob
 * @param {typeof AudioContext} [AudioContextCtor] Optional constructor override for testing
 * @returns {Promise<{ wavBlob: Blob, durationSec: number, sampleRate: number, channels: number }>}
 */
export async function convertBlobToWav(blob, AudioContextCtor) {
  if (!blob || !(blob instanceof Blob) || blob.size === 0) {
    throw createEncoderError('EMPTY_AUDIO', 'Recorded audio is empty.');
  }

  const rawBuffer = await blob.arrayBuffer();
  if (!rawBuffer || rawBuffer.byteLength === 0) {
    throw createEncoderError('EMPTY_AUDIO', 'Recorded audio is empty.');
  }

  // If the browser already produced a genuine RIFF/WAVE recording, keep it intact
  if (hasWavSignature(rawBuffer)) {
    const wavBlob = blob.type === 'audio/wav' ? blob : new Blob([rawBuffer], { type: 'audio/wav' });
    return { wavBlob, durationSec: null, sampleRate: null, channels: null };
  }

  const Ctor =
    AudioContextCtor ||
    (typeof window !== 'undefined' && (window.AudioContext || window.webkitAudioContext));
  if (!Ctor) {
    throw createEncoderError('AUDIO_DECODE_UNSUPPORTED', 'Browser Web Audio API is not available.');
  }

  let audioCtx = null;
  try {
    audioCtx = new Ctor();
    const decoded = await audioCtx.decodeAudioData(rawBuffer.slice(0));
    if (!decoded || decoded.length === 0) {
      throw createEncoderError('AUDIO_DECODE_FAILED', 'Decoded audio contains no samples.');
    }
    const wavBlob = encodeAudioBufferToWav(decoded);
    return {
      wavBlob,
      durationSec: decoded.duration,
      sampleRate: decoded.sampleRate,
      channels: decoded.numberOfChannels,
    };
  } catch (err) {
    if (err && err.code) {
      throw err;
    }
    throw createEncoderError('AUDIO_DECODE_FAILED', 'Unable to decode recorded audio to WAV.');
  } finally {
    if (audioCtx && audioCtx.state !== 'closed' && typeof audioCtx.close === 'function') {
      try {
        await audioCtx.close();
      } catch {
        // Ignore AudioContext close failures during cleanup
      }
    }
  }
}
