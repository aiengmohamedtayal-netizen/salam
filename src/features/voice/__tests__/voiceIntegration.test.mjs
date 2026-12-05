import { describe, it, before, after } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { createServer } from 'vite';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const APP_ROOT = path.resolve(__dirname, '../../../..');

let vite;
let wavEncoder;
let audioValidation;
let VoiceResultMod;
let VoiceAnalysisCardMod;
let amalApi;
let LanguageContextMod;

function renderWithLanguage(element, lang = 'en') {
  globalThis.window = {
    location: { pathname: lang === 'en' ? '/en/voice' : '/ar/voice' },
    localStorage: {
      getItem: (key) => (key === 'amal_lang' ? lang : null),
      setItem: () => {},
    },
    matchMedia: () => ({ matches: false, addEventListener: () => {}, removeEventListener: () => {} }),
    addEventListener: () => {},
    removeEventListener: () => {},
  };
  globalThis.localStorage = {
    getItem: (key) => (key === 'amal_lang' ? lang : null),
    setItem: () => {},
  };
  globalThis.document = {
    cookie: 'amal_csrf=test-csrf-token-123',
    documentElement: { dir: lang === 'en' ? 'ltr' : 'rtl', lang },
  };
  return renderToStaticMarkup(
    React.createElement(LanguageContextMod.LanguageProvider, null, element)
  );
}

before(async () => {
  globalThis.window = {
    location: { pathname: '/en/voice' },
    matchMedia: () => ({ matches: false, addEventListener: () => {}, removeEventListener: () => {} }),
  };
  globalThis.document = {
    cookie: 'amal_csrf=test-csrf-token-123',
    documentElement: { dir: 'ltr', lang: 'en' },
  };
  globalThis.localStorage = {
    getItem: () => 'en',
    setItem: () => {},
  };

  vite = await createServer({
    root: APP_ROOT,
    logLevel: 'silent',
    server: { middlewareMode: true },
    appType: 'custom',
  });

  wavEncoder = await vite.ssrLoadModule('/src/features/voice/utils/wavEncoder.js');
  audioValidation = await vite.ssrLoadModule('/src/features/voice/utils/audioValidation.js');
  VoiceResultMod = await vite.ssrLoadModule('/src/features/voice/components/VoiceResult.jsx');
  VoiceAnalysisCardMod = await vite.ssrLoadModule('/src/features/voice/components/VoiceAnalysisCard.jsx');
  amalApi = await vite.ssrLoadModule('/src/services/amalApi.js');
  LanguageContextMod = await vite.ssrLoadModule('/src/context/LanguageContext.jsx');
});

after(async () => {
  if (vite) {
    await vite.close();
  }
});

describe('wavEncoder', () => {
  it('encodes mono and stereo AudioBuffers into valid 16-bit PCM RIFF/WAVE Blobs', async () => {
    const sampleRate = 48000;
    const length = 480;
    const ch0 = new Float32Array(length);
    const ch1 = new Float32Array(length);
    for (let i = 0; i < length; i++) {
      ch0[i] = Math.sin((2 * Math.PI * 440 * i) / sampleRate);
      ch1[i] = i === 0 ? 1.5 : -0.5; // includes out-of-range float to verify clamping
    }

    const fakeStereoBuffer = {
      numberOfChannels: 2,
      sampleRate,
      length,
      duration: length / sampleRate,
      getChannelData: (c) => (c === 0 ? ch0 : ch1),
    };

    const blob = wavEncoder.encodeAudioBufferToWav(fakeStereoBuffer);
    assert.equal(blob.type, 'audio/wav');
    const ab = await blob.arrayBuffer();
    assert.equal(ab.byteLength, 44 + length * 2 * 2);
    assert.equal(wavEncoder.hasWavSignature(ab), true);

    const view = new DataView(ab);
    assert.equal(view.getUint16(20, true), 1); // PCM
    assert.equal(view.getUint16(22, true), 2); // Stereo preserved
    assert.equal(view.getUint32(24, true), sampleRate); // Original sample rate preserved
    assert.equal(view.getUint16(34, true), 16); // 16-bit
    // First stereo frame ch1 clamped from 1.5 -> 1.0 -> 32767
    assert.equal(view.getInt16(46, true), 32767);
  });

  it('decodes compressed blob via AudioContext and always closes AudioContext', async () => {
    let closed = false;
    class FakeAudioContext {
      constructor() {
        this.state = 'running';
      }
      async decodeAudioData() {
        return {
          numberOfChannels: 1,
          sampleRate: 16000,
          length: 160,
          duration: 0.01,
          getChannelData: () => new Float32Array(160).fill(0.25),
        };
      }
      async close() {
        closed = true;
        this.state = 'closed';
      }
    }

    const webmLike = new Blob([new Uint8Array([0x1a, 0x45, 0xdf, 0xa3, 0x01, 0x02])], {
      type: 'audio/webm;codecs=opus',
    });
    const out = await wavEncoder.convertBlobToWav(webmLike, FakeAudioContext);
    assert.equal(closed, true);
    assert.equal(out.wavBlob.type, 'audio/wav');
    assert.equal(out.sampleRate, 16000);
    assert.equal(out.channels, 1);
    assert.equal(wavEncoder.hasWavSignature(await out.wavBlob.arrayBuffer()), true);
  });

  it('handles empty, unsupported, and undecodable recordings cleanly and closes AudioContext', async () => {
    await assert.rejects(
      () => wavEncoder.convertBlobToWav(new Blob([], { type: 'audio/webm' })),
      (err) => err.code === 'EMPTY_AUDIO'
    );

    let closedOnError = false;
    class FailingAudioContext {
      constructor() {
        this.state = 'running';
      }
      async decodeAudioData() {
        throw new Error('corrupt stream');
      }
      async close() {
        closedOnError = true;
        this.state = 'closed';
      }
    }

    const badBlob = new Blob([new Uint8Array([0x01, 0x02, 0x03, 0x04])], { type: 'audio/webm' });
    await assert.rejects(
      () => wavEncoder.convertBlobToWav(badBlob, FailingAudioContext),
      (err) => err.code === 'AUDIO_DECODE_FAILED'
    );
    assert.equal(closedOnError, true);
  });
});

describe('AudioUploader validation', () => {
  it('enforces 15 MB size limit and rejects empty or unsupported file types', () => {
    const { validateUploadedAudioFile, MAX_AUDIO_FILE_SIZE_BYTES } = audioValidation;
    assert.equal(MAX_AUDIO_FILE_SIZE_BYTES, 15 * 1024 * 1024);

    assert.deepEqual(validateUploadedAudioFile({ name: 'empty.wav', size: 0, type: 'audio/wav' }), {
      valid: false,
      errorCode: 'EMPTY_FILE',
    });

    assert.deepEqual(
      validateUploadedAudioFile({
        name: 'huge.wav',
        size: MAX_AUDIO_FILE_SIZE_BYTES + 1,
        type: 'audio/wav',
      }),
      { valid: false, errorCode: 'FILE_TOO_LARGE' }
    );

    assert.deepEqual(
      validateUploadedAudioFile({ name: 'notes.txt', size: 120, type: 'text/plain' }),
      { valid: false, errorCode: 'UNSUPPORTED_TYPE' }
    );

    for (const [name, type] of [
      ['clip.wav', 'audio/wav'],
      ['clip.mp3', 'audio/mpeg'],
      ['clip.m4a', 'audio/mp4'],
      ['clip.ogg', 'audio/ogg'],
      ['clip.flac', 'audio/flac'],
      ['clip.webm', 'audio/webm;codecs=opus'],
    ]) {
      assert.deepEqual(validateUploadedAudioFile({ name, size: 4096, type }), { valid: true });
    }
  });
});

describe('VoiceAnalysisCard modes, disabled, and loading states', () => {
  it('renders record and upload modes with correct disabled and loading states', () => {
    const { VoiceAnalysisCard } = VoiceAnalysisCardMod;

    // Record mode without recording -> Analyze button disabled
    const recordHtml = renderWithLanguage(
      React.createElement(VoiceAnalysisCard, {
        mode: 'record',
        audioBlob: null,
        audioUrl: null,
        duration: 0,
        onModeChange: () => {},
        onAudioChange: () => {},
        onAnalyze: () => {},
        isLoading: false,
      }),
      'en'
    );
    assert.match(recordHtml, /role="tab"[^>]*aria-selected="true"[^>]*>.*Record Audio/s);
    assert.match(recordHtml, /disabled=""[^>]*>.*Analyze Voice/s);

    // Upload mode with valid file -> Analyze button enabled
    const fakeFile = new Blob([new Uint8Array([1, 2, 3])], { type: 'audio/mp3' });
    fakeFile.name = 'voice-sample.mp3';
    const uploadHtml = renderWithLanguage(
      React.createElement(VoiceAnalysisCard, {
        mode: 'upload',
        audioBlob: fakeFile,
        audioUrl: 'blob:http://localhost:5173/123',
        duration: 0,
        onModeChange: () => {},
        onAudioChange: () => {},
        onAnalyze: () => {},
        isLoading: false,
      }),
      'en'
    );
    assert.match(uploadHtml, /voice-sample\.mp3/);
    assert.match(uploadHtml, /Upload Audio File/);
    assert.doesNotMatch(uploadHtml, /disabled=""[^>]*>.*Analyze Voice/s);

    // Loading state -> aria-busy and disabled
    const loadingHtml = renderWithLanguage(
      React.createElement(VoiceAnalysisCard, {
        mode: 'upload',
        audioBlob: fakeFile,
        audioUrl: 'blob:http://localhost:5173/123',
        duration: 5,
        onModeChange: () => {},
        onAudioChange: () => {},
        onAnalyze: () => {},
        isLoading: true,
      }),
      'en'
    );
    assert.match(loadingHtml, /aria-busy="true"/);
    assert.match(loadingHtml, /Analyzing vocal tone/);
  });
});

describe('VoiceResult rendering across all backend statuses', () => {
  it('renders ok response with probabilities, warnings, descriptors, disclaimer, and never stress_experimental', () => {
    const { VoiceResult } = VoiceResultMod;
    const html = renderWithLanguage(
      React.createElement(VoiceResult, {
        result: {
          status: 'ok',
          label: 'calm',
          confidence: 0.8421,
          margin: 0.721,
          probabilities: { calm: 0.8421, happy: 0.1211, anger_fear: 0.0368 },
          input_info: { orig_sr: 16000, channels: 1, duration_sec: 4.5 },
          quality: {
            duration_sec: 4.5,
            rms_db: -21.3,
            peak: 0.45,
            clip_ratio: 0.0,
            dyn_range_db: 18.0,
            silence_ratio: 0.2,
            warnings: ['very_low_amplitude'],
          },
          features: { f0_median_hz: 155.2, voiced_ratio: 0.72 },
          stress_experimental: { score_0_100: 99, experimental: true, validated: false },
          disclaimer: {
            research_prototype: true,
            label_source: 'HuBERT pseudo-labels',
            note: 'HuBERT note',
            framing: 'Non-diagnostic framing',
          },
        },
        onReset: () => {},
      }),
      'en'
    );

    assert.match(html, /data-status="ok"/);
    assert.match(html, /Calm \/ Neutral/);
    assert.match(html, /84%/);
    assert.match(html, /84\.2%/);
    assert.match(html, /12\.1%/);
    assert.match(html, /3\.7%/);
    assert.match(html, /155\.2 Hz/);
    assert.match(html, /HuBERT-generated pseudo-labels/);
    assert.match(html, /NOT a medical or psychological diagnosis/);
    assert.doesNotMatch(html, /stress_experimental/i);
    assert.doesNotMatch(html, /99/);
  });

  it('renders AI-enhanced guidance in active UI language when provided', () => {
    const { VoiceResult } = VoiceResultMod;
    const html = renderWithLanguage(
      React.createElement(VoiceResult, {
        result: {
          status: 'ok',
          label: 'calm',
          confidence: 0.88,
          probabilities: { calm: 0.88, happy: 0.08, anger_fear: 0.04 },
          ai_enhanced: true,
          guidance: {
            summary: 'Calm vocal tone observed.',
            summaryAr: 'لوحظت نبرة صوتية هادئة ومستقرة.',
            summaryEn: 'Calm vocal tone observed.',
            recommendations: [
              {
                titleAr: 'الحفاظ على التوازن',
                titleEn: 'Keep Balance',
                textAr: 'استمر في روتين الراحة اليومي.',
                textEn: 'Continue your daily rest routine.',
              },
            ],
          },
          disclaimer: { research_prototype: true, note: '', framing: '' },
        },
        onReset: () => {},
      }),
      'ar'
    );
    assert.match(html, /تحسين الاستجابة بالذكاء الاصطناعي/);
    assert.match(html, /لوحظت نبرة صوتية هادئة ومستقرة/);
    assert.match(html, /استمر في روتين الراحة اليومي/);
  });

  it('renders Arabic localized ok response with dir=ltr on numeric units', () => {
    const { VoiceResult } = VoiceResultMod;
    const html = renderWithLanguage(
      React.createElement(VoiceResult, {
        result: {
          status: 'ok',
          label: 'happy',
          confidence: 0.78,
          margin: 0.65,
          probabilities: { calm: 0.12, happy: 0.78, anger_fear: 0.1 },
          input_info: { orig_sr: 48000, channels: 1, duration_sec: 6.3 },
          quality: {
            duration_sec: 6.3,
            rms_db: -26.2,
            peak: 0.4,
            clip_ratio: 0.0,
            dyn_range_db: 12.0,
            silence_ratio: 0.24,
            warnings: [],
          },
          features: {
            f0_median_hz: 101.9,
            energy_db_mean: -28.6,
            onset_rate_per_sec: 8.18,
          },
          disclaimer: { research_prototype: true, note: '', framing: '' },
        },
        onReset: () => {},
      }),
      'ar'
    );
    assert.match(html, /مبهج \/ إيجابي/);
    assert.match(html, /نموذج بحثي تجريبي/);
    assert.match(html, /dir="ltr"[^>]*>-28\.6 dB<\/span>/);
    assert.match(html, /dir="ltr"[^>]*>101\.9 Hz<\/span>/);
    assert.match(html, /dir="ltr"[^>]*>8\.18 \/s<\/span>/);
    assert.match(html, /dir="ltr"[^>]*>48000 Hz<\/span>/);
    assert.match(html, /dir="ltr"[^>]*>RMS -26\.2 dBFS<\/span>/);
  });

  it('renders uncertain response with low-confidence banner and probability bars', () => {
    const { VoiceResult } = VoiceResultMod;
    const html = renderWithLanguage(
      React.createElement(VoiceResult, {
        result: {
          status: 'uncertain',
          label: 'happy',
          confidence: 0.44,
          probabilities: { calm: 0.36, happy: 0.44, anger_fear: 0.2 },
          disclaimer: { research_prototype: true, note: '', framing: '' },
        },
        onReset: () => {},
      }),
      'en'
    );
    assert.match(html, /data-status="uncertain"/);
    assert.match(html, /Low Reliability/);
    assert.match(html, /44\.0%/);
  });

  it('renders out_of_scope and abstained responses without fabricating labels or probabilities', () => {
    const { VoiceResult } = VoiceResultMod;
    for (const status of ['out_of_scope', 'abstained']) {
      const html = renderWithLanguage(
        React.createElement(VoiceResult, {
          result: {
            status,
            label: null,
            confidence: null,
            probabilities: null,
            speech_detection: { is_speech: status === 'abstained', gate: status, reasons: ['low_temporal_speech_dynamics'] },
            message: `status=${status}`,
            disclaimer: { research_prototype: true, note: '', framing: '' },
          },
          onReset: () => {},
        }),
        'en'
      );
      assert.match(html, new RegExp(`data-status="${status}"`));
      assert.match(html, /No emotion prediction was generated/);
      assert.match(html, /no (?:&quot;|")Sad(?:&quot;|") class exists/i);
      assert.doesNotMatch(html, /Relative Class Score Distribution/);
    }
  });

  it('renders silent and too_short responses without fabricating predictions', () => {
    const { VoiceResult } = VoiceResultMod;
    for (const status of ['silent', 'too_short', 'invalid']) {
      const html = renderWithLanguage(
        React.createElement(VoiceResult, {
          result: {
            status,
            label: null,
            confidence: null,
            probabilities: null,
            message: `status=${status}`,
            disclaimer: { research_prototype: true, note: '', framing: '' },
          },
          onReset: () => {},
        }),
        'en'
      );
      assert.match(html, new RegExp(`data-status="${status}"`));
      assert.match(html, /No emotion prediction was generated/);
      assert.doesNotMatch(html, /Relative Class Score Distribution/);
    }
  });
});

describe('amalApi.analyzeVoice', () => {
  it('posts multipart FormData with audio field, credentials include, CSRF header, and no manual Content-Type', async () => {
    const origFetch = globalThis.fetch;
    let capturedUrl = null;
    let capturedOptions = null;

    globalThis.document = { cookie: 'amal_csrf=csrf-xyz-789' };
    globalThis.fetch = async (url, options) => {
      capturedUrl = url;
      capturedOptions = options;
      return {
        ok: true,
        status: 200,
        headers: new Headers({ 'X-Request-ID': 'req-1' }),
        json: async () => ({ status: 'ok', label: 'calm', confidence: 0.9, probabilities: { calm: 0.9, happy: 0.05, anger_fear: 0.05 } }),
      };
    };

    try {
      const wavBlob = new Blob([new Uint8Array([0x52, 0x49, 0x46, 0x46])], { type: 'audio/wav' });
      const res = await amalApi.analyzeVoice(wavBlob, 'ar');
      assert.equal(res.status, 'ok');
      assert.equal(capturedUrl, '/api/v1/analysis/voice');
      assert.equal(capturedOptions.method, 'POST');
      assert.equal(capturedOptions.credentials, 'include');
      assert.equal(capturedOptions.headers['X-CSRF-Token'], 'csrf-xyz-789');
      assert.equal(capturedOptions.headers['Content-Type'], undefined);
      assert.ok(capturedOptions.body instanceof FormData);
      assert.deepEqual(Array.from(capturedOptions.body.keys()), ['audio']);
    } finally {
      globalThis.fetch = origFetch;
    }
  });

  it('maps HTTP 401/403/413/415/422/429/503 errors cleanly and supports AbortSignal cancellation', async () => {
    const origFetch = globalThis.fetch;
    globalThis.document = { cookie: 'amal_csrf=csrf-abc' };

    try {
      const cases = [
        [401, {}, 'AUTH_REQUIRED'],
        [403, { detail: { code: 'CSRF_INVALID' } }, 'CSRF_INVALID'],
        [413, { error: { code: 'AUDIO_TOO_LARGE', request_id: 'r-413' } }, 'AUDIO_TOO_LARGE'],
        [415, { error: { code: 'UNSUPPORTED_AUDIO_FORMAT' } }, 'UNSUPPORTED_AUDIO_FORMAT'],
        [422, { error: { code: 'INVALID_AUDIO' } }, 'INVALID_AUDIO'],
        [429, { error: { code: 'RATE_LIMITED' } }, 'RATE_LIMITED'],
        [503, { error: { code: 'MODEL_UNAVAILABLE' } }, 'MODEL_UNAVAILABLE'],
      ];

      for (const [status, body, expectedCode] of cases) {
        globalThis.fetch = async () => ({
          ok: false,
          status,
          headers: new Headers({ 'X-Request-ID': 'hdr-id' }),
          json: async () => body,
        });
        const blob = new Blob([new Uint8Array([1, 2, 3])], { type: 'audio/wav' });
        await assert.rejects(
          () => amalApi.analyzeVoice(blob, 'en'),
          (err) => err.code === expectedCode && err.status === status
        );
      }

      // External AbortSignal rejects with REQUEST_ABORTED (prevents stale responses)
      const ac = new AbortController();
      ac.abort();
      await assert.rejects(
        () => amalApi.analyzeVoice(new Blob([new Uint8Array([1])], { type: 'audio/wav' }), 'en', { signal: ac.signal }),
        (err) => err.code === 'REQUEST_ABORTED'
      );
    } finally {
      globalThis.fetch = origFetch;
    }
  });
});

describe('Router authentication protection', () => {
  it('protects both /voice and /voice-analysis routes with ProtectedRoute', () => {
    const routerSource = fs.readFileSync(path.join(APP_ROOT, 'src/app/router/index.jsx'), 'utf8');
    assert.match(routerSource, /path:\s*'voice'[\s\S]{0,180}<ProtectedRoute>[\s\S]{0,120}<VoiceAnalysisPage\s*\/>/);
    assert.match(
      routerSource,
      /path:\s*'voice-analysis'[\s\S]{0,180}<ProtectedRoute>[\s\S]{0,120}<VoiceAnalysisPage\s*\/>/
    );
  });
});
