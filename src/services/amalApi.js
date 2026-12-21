/**
 * Privacy boundary for AMAL frontend features. All submitted content and AI
 * requests are sent strictly to the configured AMAL backend API.
 */
const API_BASE = (import.meta.env.VITE_API_BASE_URL || '').replace(/\/$/, '');
const DISCLAIMER = 'AMAL is an educational tool and does not provide a medical or psychological diagnosis.';

export function buildApiUrl(path) {
  return `${API_BASE}${path}`;
}

export class ApiError extends Error {
  constructor(code, { status = null, serverMessage = '', requestId = null } = {}) {
    super(code);
    this.name = 'ApiError';
    this.code = code;
    this.status = status;
    this.serverMessage = serverMessage;
    this.requestId = requestId;
  }
}

export function isAbortError(error) {
  return error?.code === 'REQUEST_ABORTED' || error?.name === 'AbortError';
}

function getCsrfToken() {
  return document.cookie.split('; ').find((cookie) => cookie.startsWith('amal_csrf='))?.split('=').slice(1).join('=') || '';
}

async function fetchWithAbortAndTimeout(path, fetchOptions, { signal: externalSignal, timeoutMs = 45000 } = {}) {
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
      throw new ApiError('REQUEST_ABORTED');
    }
    externalSignal.addEventListener('abort', onExternalAbort, { once: true });
  }

  try {
    return await fetch(buildApiUrl(path), {
      ...fetchOptions,
      signal: controller.signal,
    });
  } catch (cause) {
    if (externalSignal?.aborted && !timedOut) {
      throw new ApiError('REQUEST_ABORTED');
    }
    const code = cause?.name === 'AbortError' || timedOut ? 'API_TIMEOUT' : 'API_UNAVAILABLE';
    throw new ApiError(code);
  } finally {
    clearTimeout(timeoutId);
    if (externalSignal) {
      externalSignal.removeEventListener('abort', onExternalAbort);
    }
  }
}

async function post(path, payload, timeoutMs = 45000, { signal } = {}) {
  const response = await fetchWithAbortAndTimeout(
    path,
    {
      method: 'POST',
      credentials: 'include',
      headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': getCsrfToken() },
      cache: 'no-store',
      body: JSON.stringify(payload),
    },
    { signal, timeoutMs }
  );

  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const code = data?.error?.code || data?.detail?.code || 'API_ERROR';
    throw new ApiError(code, {
      status: response.status,
      serverMessage: data?.error?.message || data?.detail?.message || '',
      requestId: data?.error?.request_id || response.headers.get('X-Request-ID'),
    });
  }
  return data;
}

export async function analyzeText(text, lang = 'ar', { signal, timeoutMs = 60000 } = {}) {
  const result = await post('/api/v1/analysis/text', { text, language: lang }, timeoutMs, { signal });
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

export async function analyzeGuidedAssessment(text, answers = {}, onProgress, lang = 'ar', { signal, timeoutMs = 60000 } = {}) {
  onProgress?.(0);
  const cleanAnswers = Object.fromEntries(
    Object.entries(answers || {}).map(([key, value]) => [key, value == null ? '' : String(value)])
  );
  onProgress?.(1);
  const result = await post(
    '/api/v1/analysis/text',
    {
      text,
      answers: cleanAnswers,
      language: lang,
    },
    timeoutMs,
    { signal }
  );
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

export async function verifyClaim(claimText, lang = 'ar', { signal, timeoutMs = 60000 } = {}) {
  return post('/api/v1/analysis/claims', { text: claimText, language: lang }, timeoutMs, { signal });
}

export async function analyzeMultimodalPost({ text = '', modality = 'multimodal' }, lang = 'ar', { signal, timeoutMs = 60000 } = {}) {
  return post('/api/v1/analysis/multimodal', { text, modality, language: lang }, timeoutMs, { signal });
}

export async function synthesizeMultimodal(
  { modality, text = '', textResult = null, imageResult = null, voiceResult = null, videoResult = null },
  lang = 'ar',
  { signal, timeoutMs = 60000 } = {}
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
      video_result: videoResult,
    },
    timeoutMs,
    { signal }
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

function fallbackVideoErrorCodeForStatus(status) {
  if (status === 401) return 'AUTH_REQUIRED';
  if (status === 403) return 'CSRF_INVALID';
  if (status === 413) return 'VIDEO_TOO_LARGE';
  if (status === 415) return 'UNSUPPORTED_VIDEO_FORMAT';
  if (status === 422) return 'INVALID_VIDEO';
  if (status === 429) return 'RATE_LIMITED';
  if (status === 503) return 'MODEL_UNAVAILABLE';
  return 'API_ERROR';
}

async function postMultipart(path, formData, fallbackStatusMapper, { signal: externalSignal, timeoutMs = 120000 } = {}) {
  const response = await fetchWithAbortAndTimeout(
    path,
    {
      method: 'POST',
      credentials: 'include',
      headers: { 'X-CSRF-Token': getCsrfToken() },
      cache: 'no-store',
      body: formData,
    },
    { signal: externalSignal, timeoutMs }
  );

  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const code = data?.error?.code || data?.detail?.code || fallbackStatusMapper(response.status);
    throw new ApiError(code, {
      status: response.status,
      serverMessage: data?.error?.message || data?.detail?.message || '',
      requestId: data?.error?.request_id || response.headers.get('X-Request-ID'),
    });
  }

  return data;
}

/**
 * Submit a raw JPG/JPEG/PNG/WebP File to POST /api/v1/analysis/image via multipart/form-data.
 */
export async function analyzeImage(imageFile, lang = 'ar', { signal, timeoutMs = 120000 } = {}) {
  const formData = new FormData();
  formData.append('image', imageFile, imageFile?.name || 'upload.png');
  formData.append('language', lang === 'en' ? 'en' : 'ar');
  return postMultipart('/api/v1/analysis/image', formData, fallbackImageErrorCodeForStatus, { signal, timeoutMs });
}

/**
 * Submit an MP4/WebM/MOV/MKV/AVI File to POST /api/v1/analysis/video via multipart/form-data.
 */
export async function analyzeVideo(videoFile, lang = 'ar', { signal, timeoutMs = 180000 } = {}) {
  const formData = new FormData();
  formData.append('video', videoFile, videoFile?.name || 'upload.mp4');
  formData.append('language', lang === 'en' ? 'en' : 'ar');
  return postMultipart('/api/v1/analysis/video', formData, fallbackVideoErrorCodeForStatus, { signal, timeoutMs });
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
export async function analyzeVoice(audioFileOrBlob, _lang = 'ar', { signal, timeoutMs = 90000 } = {}) {
  const formData = new FormData();
  formData.append('audio', audioFileOrBlob, inferAudioFilename(audioFileOrBlob));
  return postMultipart('/api/v1/analysis/voice', formData, fallbackErrorCodeForStatus, { signal, timeoutMs });
}

export async function sendAssistantMessage({ message, history = [], lang = 'ar', signal, timeoutMs = 40000 }) {
  return post('/api/v1/assistant/messages', { message, history, language: lang }, timeoutMs, { signal });
}

export async function getGeneratedMindfulTips(count = 2, { signal, timeoutMs = 70000 } = {}) {
  const data = await post('/api/v1/tips/generate', { count }, timeoutMs, { signal });
  if (!data?.tips || !Array.isArray(data.tips) || data.tips.length === 0) {
    throw new ApiError('EMPTY_TIPS_RESPONSE');
  }
  return data.tips;
}

export async function generateAwarenessArticle({ signal, timeoutMs = 75000 } = {}) {
  const data = await post('/api/v1/awareness/articles/generate', {}, timeoutMs, { signal });
  if (!data?.article) {
    throw new ApiError('INVALID_AWARENESS_ARTICLE');
  }
  return data.article;
}

export async function generateCulturalMyths({ signal, timeoutMs = 60000 } = {}) {
  const data = await post('/api/v1/awareness/myths/generate', {}, timeoutMs, { signal });
  if (!data?.myths || !Array.isArray(data.myths) || data.myths.length === 0) {
    throw new ApiError('INVALID_AWARENESS_MYTHS');
  }
  return data.myths;
}

/**
 * Fetch live runtime model readiness, anonymous SQLite analysis counts/latencies,
 * and real evaluated model benchmarks from GET /api/v1/system/overview.
 */
export async function fetchSystemOverview({ signal, timeoutMs = 15000 } = {}) {
  const response = await fetchWithAbortAndTimeout(
    '/api/v1/system/overview',
    {
      method: 'GET',
      credentials: 'include',
      cache: 'no-store',
    },
    { signal, timeoutMs }
  );

  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const code = data?.error?.code || data?.detail?.code || 'API_ERROR';
    throw new ApiError(code, {
      status: response.status,
      serverMessage: data?.error?.message || data?.detail?.message || '',
      requestId: data?.error?.request_id || response.headers.get('X-Request-ID'),
    });
  }
  return data;
}

export async function getAssessments({ signal, timeoutMs = 20000 } = {}) {
  const response = await fetchWithAbortAndTimeout(
    '/api/v1/assessments',
    {
      method: 'GET',
      credentials: 'include',
      cache: 'no-store',
    },
    { signal, timeoutMs }
  );

  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const code = data?.error?.code || data?.detail?.code || 'API_ERROR';
    throw new ApiError(code, {
      status: response.status,
      serverMessage: data?.error?.message || data?.detail?.message || '',
      requestId: data?.error?.request_id || response.headers.get('X-Request-ID'),
    });
  }
  return data;
}

export async function deleteAssessments({ signal, timeoutMs = 20000 } = {}) {
  const response = await fetchWithAbortAndTimeout(
    '/api/v1/assessments',
    {
      method: 'DELETE',
      credentials: 'include',
      cache: 'no-store',
      headers: { 'X-CSRF-Token': getCsrfToken() },
    },
    { signal, timeoutMs }
  );

  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const code = data?.error?.code || data?.detail?.code || 'API_ERROR';
    throw new ApiError(code, {
      status: response.status,
      serverMessage: data?.error?.message || data?.detail?.message || '',
      requestId: data?.error?.request_id || response.headers.get('X-Request-ID'),
    });
  }
  return data;
}

