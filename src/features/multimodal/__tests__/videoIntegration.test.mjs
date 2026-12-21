import { describe, it, before, after } from 'node:test';
import assert from 'node:assert/strict';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { createServer } from 'vite';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const APP_ROOT = path.resolve(__dirname, '../../../..');

let vite;
let videoValidation;
let VideoAnalysisResultMod;
let MultimodalAnalysisCardMod;
let ModalityBadgeMod;
let ImageUploaderMod;
let VideoUploaderMod;
let amalApi;
let LanguageContextMod;

function renderWithLanguage(element, lang = 'en') {
  globalThis.window = {
    location: { pathname: lang === 'en' ? '/en/multimodal' : '/ar/multimodal' },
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
    location: { pathname: '/en/multimodal' },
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

  videoValidation = await vite.ssrLoadModule('/src/features/multimodal/utils/videoValidation.js');
  VideoAnalysisResultMod = await vite.ssrLoadModule('/src/features/multimodal/components/VideoAnalysisResult.jsx');
  MultimodalAnalysisCardMod = await vite.ssrLoadModule('/src/features/multimodal/components/MultimodalAnalysisCard.jsx');
  ModalityBadgeMod = await vite.ssrLoadModule('/src/features/multimodal/components/ModalityBadge.jsx');
  ImageUploaderMod = await vite.ssrLoadModule('/src/features/multimodal/components/ImageUploader.jsx');
  VideoUploaderMod = await vite.ssrLoadModule('/src/features/multimodal/components/VideoUploader.jsx');
  amalApi = await vite.ssrLoadModule('/src/services/amalApi.js');
  LanguageContextMod = await vite.ssrLoadModule('/src/context/LanguageContext.jsx');
});

after(async () => {
  if (vite) {
    await vite.close();
  }
});

describe('videoValidation', () => {
  it('enforces 50 MB size limit and accepts valid video extensions/MIME types', () => {
    assert.deepEqual(videoValidation.validateUploadedVideoFile(null), {
      valid: false,
      errorCode: 'EMPTY_FILE',
    });
    assert.deepEqual(
      videoValidation.validateUploadedVideoFile({ name: 'tiny.mp4', size: 0, type: 'video/mp4' }),
      { valid: false, errorCode: 'EMPTY_FILE' }
    );
    assert.deepEqual(
      videoValidation.validateUploadedVideoFile({
        name: 'huge.mp4',
        size: videoValidation.MAX_VIDEO_FILE_SIZE_BYTES + 1,
        type: 'video/mp4',
      }),
      { valid: false, errorCode: 'FILE_TOO_LARGE' }
    );
    assert.deepEqual(
      videoValidation.validateUploadedVideoFile({ name: 'photo.png', size: 1024, type: 'image/png' }),
      { valid: false, errorCode: 'UNSUPPORTED_TYPE' }
    );
    assert.deepEqual(
      videoValidation.validateUploadedVideoFile({ name: 'clip.mp4', size: 2048, type: 'video/mp4' }),
      { valid: true }
    );
    assert.deepEqual(
      videoValidation.validateUploadedVideoFile({ name: 'clip.webm', size: 2048, type: 'video/webm' }),
      { valid: true }
    );
  });
});

describe('MultimodalAnalysisCard & ModalityBadge video support', () => {
  it('renders the Video input tab alongside Text, Image, and Voice in Arabic and English', () => {
    const arHtml = renderWithLanguage(
      React.createElement(MultimodalAnalysisCardMod.MultimodalAnalysisCard, {
        text: '',
        onTextChange: () => {},
        imageFile: null,
        imagePreviewUrl: null,
        onImageChange: () => {},
        audioBlob: null,
        audioUrl: null,
        audioDuration: 0,
        onAudioChange: () => {},
        videoFile: null,
        videoPreviewUrl: null,
        videoDuration: 0,
        onVideoChange: () => {},
        modality: 'videoOnly',
        onAnalyze: () => {},
        onReset: () => {},
      }),
      'ar'
    );
    assert.match(arHtml, /الفيديو/);
    assert.match(arHtml, /فيديو فقط/);

    const enBadge = renderWithLanguage(
      React.createElement(ModalityBadgeMod.ModalityBadge, { modality: 'textVideo' }),
      'en'
    );
    assert.match(enBadge, /Text \+ Video/);
  });

  it('renders live camera capture options on both ImageUploader and VideoUploader', () => {
    const imgAr = renderWithLanguage(
      React.createElement(ImageUploaderMod.ImageUploader, {
        file: null,
        previewUrl: null,
        onChange: () => {},
      }),
      'ar'
    );
    assert.match(imgAr, /التقاط سريع من الكاميرا/);
    assert.match(imgAr, /التقاط لايف/);

    const vidEn = renderWithLanguage(
      React.createElement(VideoUploaderMod.VideoUploader, {
        file: null,
        previewUrl: null,
        duration: 0,
        onChange: () => {},
      }),
      'en'
    );
    assert.match(vidEn, /Live Record/);
  });
});

describe('VideoAnalysisResult rendering', () => {
  it('renders visual timeline, OCR text, extracted audio VoiceResult, and AI guidance', () => {
    const sampleResult = {
      status: 'ok',
      video_info: {
        format: 'mp4',
        width: 1280,
        height: 720,
        fps: 30,
        duration_sec: 8.5,
        sampled_frames: 4,
        has_audio: true,
        size_bytes: 102400,
      },
      visual_analysis: {
        status: 'ok',
        sampled_frames: 4,
        frames_with_faces: 3,
        total_faces_detected: 3,
        dominant_expression: 'neutral',
        dominant_confidence: 0.84,
        expression_distribution: { neutral: 0.67, happy: 0.33 },
        timeline: [
          { frame_index: 0, timestamp_sec: 0, face_count: 1, primary_expression: 'neutral', confidence: 0.88 },
          { frame_index: 75, timestamp_sec: 2.5, face_count: 1, primary_expression: 'happy', confidence: 0.79 },
        ],
        note: 'Descriptive visual cues only.',
        model_info: { name: 'trpakov/vit-face-expression', license: 'Apache-2.0' },
        detector_info: { name: 'opencv/face_detection_yunet', license: 'MIT' },
      },
      ocr_analysis: {
        status: 'ok',
        has_text: true,
        extracted_text: 'أشعر بإرهاق متكرر',
        line_count: 1,
        average_confidence: 0.92,
      },
      text_analysis: {
        status: 'ok',
        indicator_level: 'moderate',
        distress_probability: 0.64,
        confidence_score: 0.78,
        influenced_spans: ['إرهاق'],
      },
      audio_analysis: {
        status: 'ok',
        label: 'calm',
        confidence: 0.81,
        margin: 0.51,
        probabilities: { calm: 0.81, happy: 0.12, anger_fear: 0.07 },
        input_info: { orig_sr: 16000, channels: 1, duration_sec: 8.5 },
        quality: { warnings: [] },
        features: { f0_median_hz: 155.2 },
        disclaimer: { research_prototype: true, label_source: 'HuBERT', note: 'Prototype', framing: 'Exploratory' },
        model_info: { model_version: 'v1', backbone: 'openai/whisper-small', device: 'cpu', classes: ['calm', 'happy', 'anger_fear'] },
      },
      guidance: {
        summary: 'Summary text',
        summaryAr: 'ملخص عربي',
        summaryEn: 'Summary text',
        recommendations: [{ titleAr: 'راحة', titleEn: 'Rest', textAr: 'استرح قليلاً.', textEn: 'Take a short break.' }],
      },
      ai_enhanced: true,
      disclaimer: {
        non_diagnostic: true,
        facial_expression_notice: 'Not diagnostic.',
        audio_notice: 'Research prototype.',
        text_analysis_notice: 'Awareness only.',
      },
      processing_ms: 420,
    };

    const html = renderWithLanguage(
      React.createElement(VideoAnalysisResultMod.VideoAnalysisResult, { result: sampleResult }),
      'en'
    );
    assert.match(html, /Multi-Stream Video Analysis Results/);
    assert.match(html, /MP4 1280×720/);
    assert.match(html, /أشعر بإرهاق متكرر/);
    assert.match(html, /data-testid="voice-result"/);
    assert.match(html, /Summary text/);
  });
});

describe('amalApi.analyzeVideo', () => {
  it('posts multipart FormData with video & language fields and CSRF header', async () => {
    const origFetch = globalThis.fetch;
    const calls = [];
    globalThis.fetch = async (url, init) => {
      calls.push({ url, init });
      return {
        ok: true,
        status: 200,
        headers: new Headers(),
        json: async () => ({ status: 'ok', video_info: { format: 'mp4' } }),
      };
    };

    try {
      const fakeFile = new File(['dummy'], 'clip.mp4', { type: 'video/mp4' });
      const res = await amalApi.analyzeVideo(fakeFile, 'ar');
      assert.equal(res.status, 'ok');
      assert.equal(calls.length, 1);
      assert.match(calls[0].url, /\/api\/v1\/analysis\/video$/);
      assert.equal(calls[0].init.credentials, 'include');
      assert.equal(calls[0].init.headers['X-CSRF-Token'], 'test-csrf-token-123');
      assert.equal(calls[0].init.body.get('language'), 'ar');
      assert.ok(calls[0].init.body.get('video'));
    } finally {
      globalThis.fetch = origFetch;
    }
  });
});
