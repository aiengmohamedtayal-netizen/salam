/**
 * Privacy boundary for AMAL frontend features. All submitted content and AI
 * requests are sent strictly to the configured AMAL backend API.
 */
const API_BASE = (import.meta.env.VITE_API_BASE_URL || '').replace(/\/$/, '');
const DISCLAIMER = 'AMAL is an educational tool and does not provide a medical or psychological diagnosis.';

function getCsrfToken() {
  return document.cookie.split('; ').find((cookie) => cookie.startsWith('amal_csrf='))?.split('=').slice(1).join('=') || '';
}

async function post(path, payload, timeoutMs = 45000) {
  let response;
  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), timeoutMs);
  try {
    response = await fetch(`${API_BASE}${path}`, {
      method: 'POST',
      credentials: 'include',
      headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': getCsrfToken() },
      cache: 'no-store',
      body: JSON.stringify(payload),
      signal: controller.signal,
    });
  } catch (cause) {
    const error = new Error(cause?.name === 'AbortError' ? 'API_TIMEOUT' : 'API_UNAVAILABLE');
    error.code = cause?.name === 'AbortError' ? 'API_TIMEOUT' : 'API_UNAVAILABLE';
    throw error;
  } finally {
    clearTimeout(timeoutId);
  }

  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const error = new Error(data?.error?.code || 'API_ERROR');
    error.code = data?.error?.code || 'API_ERROR';
    error.requestId = data?.error?.request_id || response.headers.get('X-Request-ID');
    throw error;
  }
  return data;
}

export async function analyzeText(text, lang = 'ar') {
  const result = await post('/api/v1/analysis/text', { text, language: lang }, 60000);
  return {
    status: result.status,
    indicator_level: result.indicator_level ?? null,
    guided_level: result.guided_level ?? null,
    confidence_score: result.confidence_score ?? null,
    distress_probability: result.distress_probability ?? null,
    influenced_spans: Array.isArray(result.influenced_spans) ? result.influenced_spans : [],
    factors: Array.isArray(result.factors) ? result.factors : [],
    guidance: result.guidance ?? null,
    model_info: result.model_info ?? null,
    ai_enhanced: Boolean(result.ai_enhanced),
    disclaimer: DISCLAIMER,
    request_id: result.request_id,
  };
}

export async function analyzeGuidedAssessment(text, answers = {}, onProgress, lang = 'ar') {
  onProgress?.(0);
  const cleanAnswers = Object.fromEntries(
    Object.entries(answers || {}).map(([key, value]) => [key, value == null ? '' : String(value)])
  );
  onProgress?.(1);
  const result = await post('/api/v1/analysis/text', {
    text,
    answers: cleanAnswers,
    language: lang,
  }, 60000);
  onProgress?.(2);

  const mappedLevel =
    result.guided_level ||
    (result.status === 'insufficient_input'
      ? 'insufficient'
      : result.status === 'out_of_scope'
      ? 'out_of_scope'
      : result.status === 'abstained'
      ? 'abstained'
      : 'low');

  const uncertaintyPercentage = Number.isFinite(result.confidence_score)
    ? Math.max(2, Math.min(65, Math.round((1 - result.confidence_score) * 100)))
    : null;

  onProgress?.(3);

  return {
    assessmentId: result.request_id,
    createdAt: new Date().toISOString(),
    inputLength: text.length,
    level: mappedLevel,
    isAbstained: result.status !== 'ok',
    levelSummaryAr: result.guidance?.summaryAr || (lang === 'ar' ? result.guidance?.summary : undefined),
    levelSummaryEn: result.guidance?.summaryEn || (lang === 'en' ? result.guidance?.summary : undefined),
    uncertaintyPercentage,
    confidenceScore: result.confidence_score ?? null,
    distressProbability: result.distress_probability ?? null,
    influencedSpans: Array.isArray(result.influenced_spans) ? result.influenced_spans : [],
    factors: Array.isArray(result.factors) ? result.factors : [],
    recommendations: Array.isArray(result.guidance?.recommendations) ? result.guidance.recommendations : [],
    modelInfo: result.model_info ?? null,
    aiEnhanced: Boolean(result.ai_enhanced),
    disclaimer: DISCLAIMER,
  };
}

export async function verifyClaim(claimText, lang = 'ar') {
  return post('/api/v1/analysis/claims', { text: claimText, language: lang }, 60000);
}

export async function analyzeMultimodalPost({ text = '', modality = 'multimodal' }, lang = 'ar') {
  return post('/api/v1/analysis/multimodal', { text, modality, language: lang }, 60000);
}

export async function synthesizeMultimodal(
  { modality, text = '', textResult = null, imageResult = null, voiceResult = null },
  lang = 'ar'
) {
  return post(
    '/api/v1/analysis/multimodal/synthesize',
    {
      modality,
      language: lang === 'en' ? 'en' : 'ar',
      text,
      text_result: textResult,
      image_result: imageResult,
      voice_result: voiceResult,
    },
    60000
  );
}

function fallbackImageErrorCodeForStatus(status) {
  if (status === 401) return 'AUTH_REQUIRED';
  if (status === 403) return 'CSRF_INVALID';
  if (status === 413) return 'IMAGE_TOO_LARGE';
  if (status === 415) return 'UNSUPPORTED_IMAGE_FORMAT';
  if (status === 422) return 'INVALID_IMAGE';
  if (status === 429) return 'RATE_LIMITED';
  if (status === 503) return 'MODEL_UNAVAILABLE';
  return 'API_ERROR';
}

/**
 * Submit a raw JPG/JPEG/PNG/WebP File to POST /api/v1/analysis/image via multipart/form-data.
 */
export async function analyzeImage(imageFile, lang = 'ar', { signal: externalSignal, timeoutMs = 120000 } = {}) {
  const formData = new FormData();
  formData.append('image', imageFile, imageFile?.name || 'upload.png');
  formData.append('language', lang === 'en' ? 'en' : 'ar');

  const controller = new AbortController();
  let timedOut = false;
  const timeoutId = setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, timeoutMs);

  const onExternalAbort = () => controller.abort();
  if (externalSignal) {
    if (externalSignal.aborted) {
      clearTimeout(timeoutId);
      const abortErr = new Error('REQUEST_ABORTED');
      abortErr.code = 'REQUEST_ABORTED';
      throw abortErr;
    }
    externalSignal.addEventListener('abort', onExternalAbort, { once: true });
  }

  let response;
  try {
    response = await fetch(`${API_BASE}/api/v1/analysis/image`, {
      method: 'POST',
      credentials: 'include',
      headers: { 'X-CSRF-Token': getCsrfToken() },
      cache: 'no-store',
      body: formData,
      signal: controller.signal,
    });
  } catch (cause) {
    if (externalSignal?.aborted && !timedOut) {
      const abortErr = new Error('REQUEST_ABORTED');
      abortErr.code = 'REQUEST_ABORTED';
      throw abortErr;
    }
    const code = cause?.name === 'AbortError' || timedOut ? 'API_TIMEOUT' : 'API_UNAVAILABLE';
    const error = new Error(code);
    error.code = code;
    throw error;
  } finally {
    clearTimeout(timeoutId);
    if (externalSignal) {
      externalSignal.removeEventListener('abort', onExternalAbort);
    }
  }

  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const code = data?.error?.code || data?.detail?.code || fallbackImageErrorCodeForStatus(response.status);
    const error = new Error(code);
    error.code = code;
    error.status = response.status;
    error.serverMessage = data?.error?.message || data?.detail?.message || '';
    error.requestId = data?.error?.request_id || response.headers.get('X-Request-ID');
    throw error;
  }

  return data;
}

function inferAudioFilename(audioFileOrBlob) {
  if (typeof File !== 'undefined' && audioFileOrBlob instanceof File && audioFileOrBlob.name) {
    return audioFileOrBlob.name;
  }
  if (audioFileOrBlob && typeof audioFileOrBlob.name === 'string' && audioFileOrBlob.name.trim()) {
    return audioFileOrBlob.name.trim();
  }
  const mime = (audioFileOrBlob?.type || '').split(';')[0].trim().toLowerCase();
  const extByMime = {
    'audio/wav': 'wav',
    'audio/wave': 'wav',
    'audio/x-wav': 'wav',
    'audio/mpeg': 'mp3',
    'audio/mp3': 'mp3',
    'audio/mp4': 'm4a',
    'audio/m4a': 'm4a',
    'audio/x-m4a': 'm4a',
    'audio/ogg': 'ogg',
    'audio/flac': 'flac',
    'audio/x-flac': 'flac',
    'audio/webm': 'webm',
  };
  const ext = extByMime[mime] || 'wav';
  return `recording.${ext}`;
}

function fallbackErrorCodeForStatus(status) {
  if (status === 401) return 'AUTH_REQUIRED';
  if (status === 403) return 'CSRF_INVALID';
  if (status === 413) return 'AUDIO_TOO_LARGE';
  if (status === 415) return 'UNSUPPORTED_AUDIO_FORMAT';
  if (status === 422) return 'INVALID_AUDIO';
  if (status === 429) return 'RATE_LIMITED';
  if (status === 503) return 'MODEL_UNAVAILABLE';
  return 'API_ERROR';
}

/**
 * Submit an audio File or WAV Blob to POST /api/v1/analysis/voice.
 * Sends multipart/form-data (`audio` field only, matching contracts/openapi.json)
 * with session credentials and double-submit CSRF token.
 */
export async function analyzeVoice(audioFileOrBlob, _lang = 'ar', { signal: externalSignal, timeoutMs = 90000 } = {}) {
  const formData = new FormData();
  formData.append('audio', audioFileOrBlob, inferAudioFilename(audioFileOrBlob));

  const controller = new AbortController();
  let timedOut = false;
  const timeoutId = setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, timeoutMs);

  const onExternalAbort = () => controller.abort();
  if (externalSignal) {
    if (externalSignal.aborted) {
      clearTimeout(timeoutId);
      const abortErr = new Error('REQUEST_ABORTED');
      abortErr.code = 'REQUEST_ABORTED';
      throw abortErr;
    }
    externalSignal.addEventListener('abort', onExternalAbort, { once: true });
  }

  let response;
  try {
    response = await fetch(`${API_BASE}/api/v1/analysis/voice`, {
      method: 'POST',
      credentials: 'include',
      headers: { 'X-CSRF-Token': getCsrfToken() },
      cache: 'no-store',
      body: formData,
      signal: controller.signal,
    });
  } catch (cause) {
    if (externalSignal?.aborted && !timedOut) {
      const abortErr = new Error('REQUEST_ABORTED');
      abortErr.code = 'REQUEST_ABORTED';
      throw abortErr;
    }
    const code = cause?.name === 'AbortError' || timedOut ? 'API_TIMEOUT' : 'API_UNAVAILABLE';
    const error = new Error(code);
    error.code = code;
    throw error;
  } finally {
    clearTimeout(timeoutId);
    if (externalSignal) {
      externalSignal.removeEventListener('abort', onExternalAbort);
    }
  }

  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const code = data?.error?.code || data?.detail?.code || fallbackErrorCodeForStatus(response.status);
    const error = new Error(code);
    error.code = code;
    error.status = response.status;
    error.serverMessage = data?.error?.message || data?.detail?.message || '';
    error.requestId = data?.error?.request_id || response.headers.get('X-Request-ID');
    throw error;
  }

  return data;
}

export async function sendAssistantMessage({ message, history = [], lang = 'ar' }) {
  return post('/api/v1/assistant/messages', { message, history, language: lang }, 50000);
}

export async function getGeneratedMindfulTips(count = 2) {
  const data = await post('/api/v1/tips/generate', { count }, 80000);
  if (!data?.tips || !Array.isArray(data.tips) || data.tips.length === 0) {
    throw new Error('EMPTY_TIPS_RESPONSE');
  }
  return data.tips;
}

export async function generateAwarenessArticle() {
  const data = await post('/api/v1/awareness/articles/generate', {}, 65000);
  if (!data?.article) {
    throw new Error('INVALID_AWARENESS_ARTICLE');
  }
  return data.article;
}

export async function generateCulturalMyths() {
  const data = await post('/api/v1/awareness/myths/generate', {}, 65000);
  if (!data?.myths || !Array.isArray(data.myths) || data.myths.length === 0) {
    throw new Error('INVALID_AWARENESS_MYTHS');
  }
  return data.myths;
}

