import { describe, it, before, after } from 'node:test';
import assert from 'node:assert/strict';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { createServer } from 'vite';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const APP_ROOT = path.resolve(__dirname, '../../..');

let vite;
let amalApi;

before(async () => {
  globalThis.document = {
    cookie: 'amal_csrf=test-csrf-token-xyz',
  };

  vite = await createServer({
    root: APP_ROOT,
    logLevel: 'silent',
    server: { middlewareMode: true },
    appType: 'custom',
  });

  amalApi = await vite.ssrLoadModule('/src/services/amalApi.js');
});

after(async () => {
  if (vite) {
    await vite.close();
  }
});

describe('amalApi cancellation and error normalization', () => {
  it('aborts JSON POST endpoints via external AbortSignal and exposes isAbortError', async () => {
    const originalFetch = globalThis.fetch;
    globalThis.fetch = (_url, init) =>
      new Promise((_, reject) => {
        init.signal.addEventListener(
          'abort',
          () => {
            const abortErr = new Error('The operation was aborted');
            abortErr.name = 'AbortError';
            reject(abortErr);
          },
          { once: true }
        );
      });

    try {
      const controller = new AbortController();
      const pending = amalApi.analyzeText('نص للتجربة', 'ar', { signal: controller.signal });
      controller.abort();

      await assert.rejects(
        () => pending,
        (err) => amalApi.isAbortError(err) && err.code === 'REQUEST_ABORTED'
      );

      const preAborted = new AbortController();
      preAborted.abort();
      await assert.rejects(
        () => amalApi.verifyClaim('ادعاء تجريبي للتحقق', 'ar', { signal: preAborted.signal }),
        (err) => amalApi.isAbortError(err) && err.code === 'REQUEST_ABORTED'
      );
    } finally {
      globalThis.fetch = originalFetch;
    }
  });

  it('normalizes HTTP error payloads into ApiError with status and requestId', async () => {
    const originalFetch = globalThis.fetch;
    globalThis.fetch = async () =>
      new Response(
        JSON.stringify({
          error: {
            code: 'RATE_LIMITED',
            message: 'Too many requests',
            request_id: 'req-429-abc',
          },
        }),
        {
          status: 429,
          headers: { 'Content-Type': 'application/json' },
        }
      );

    try {
      await assert.rejects(
        () => amalApi.sendAssistantMessage({ message: 'مرحبا', history: [], lang: 'ar' }),
        (err) =>
          err instanceof amalApi.ApiError &&
          err.code === 'RATE_LIMITED' &&
          err.status === 429 &&
          err.requestId === 'req-429-abc' &&
          err.serverMessage === 'Too many requests'
      );
    } finally {
      globalThis.fetch = originalFetch;
    }
  });

  it('maps request timeouts to API_TIMEOUT rather than REQUEST_ABORTED', async () => {
    const originalFetch = globalThis.fetch;
    globalThis.fetch = (_url, init) =>
      new Promise((_, reject) => {
        init.signal.addEventListener(
          'abort',
          () => {
            const abortErr = new Error('The operation was aborted');
            abortErr.name = 'AbortError';
            reject(abortErr);
          },
          { once: true }
        );
      });

    try {
      await assert.rejects(
        () => amalApi.generateAwarenessArticle({ timeoutMs: 15 }),
        (err) => err instanceof amalApi.ApiError && err.code === 'API_TIMEOUT' && !amalApi.isAbortError(err)
      );
    } finally {
      globalThis.fetch = originalFetch;
    }
  });

  it('getAssessments sends GET with credentials and no-store and parses payload', async () => {
    const originalFetch = globalThis.fetch;
    let seenUrl;
    let seenInit;
    globalThis.fetch = async (url, init) => {
      seenUrl = url;
      seenInit = init;
      return new Response(JSON.stringify({ assessments: [{ id: 'a1' }] }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    };

    try {
      const controller = new AbortController();
      const body = await amalApi.getAssessments({ signal: controller.signal });
      assert.equal(seenUrl, '/api/v1/assessments');
      assert.equal(seenInit.method, 'GET');
      assert.equal(seenInit.credentials, 'include');
      assert.equal(seenInit.cache, 'no-store');
      assert.deepEqual(body, { assessments: [{ id: 'a1' }] });
    } finally {
      globalThis.fetch = originalFetch;
    }
  });

  it('deleteAssessments sends DELETE with X-CSRF-Token and normalizes 403 CSRF_INVALID', async () => {
    const originalFetch = globalThis.fetch;
    let seenInit;
    globalThis.fetch = async (_url, init) => {
      seenInit = init;
      return new Response(
        JSON.stringify({ detail: { code: 'CSRF_INVALID', message: 'Bad CSRF' } }),
        { status: 403, headers: { 'Content-Type': 'application/json' } }
      );
    };

    try {
      await assert.rejects(
        () => amalApi.deleteAssessments(),
        (err) =>
          err instanceof amalApi.ApiError &&
          err.code === 'CSRF_INVALID' &&
          err.status === 403
      );
      assert.equal(seenInit.method, 'DELETE');
      assert.equal(seenInit.credentials, 'include');
      assert.equal(seenInit.headers['X-CSRF-Token'], 'test-csrf-token-xyz');
    } finally {
      globalThis.fetch = originalFetch;
    }
  });

  it('buildApiUrl builds clean URL paths without duplicating slashes', () => {
    assert.equal(amalApi.buildApiUrl('/api/v1/auth/google/start?next=%2Far%2Fassessment'), '/api/v1/auth/google/start?next=%2Far%2Fassessment');
  });
});
