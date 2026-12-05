import { useState, useRef, useEffect, useCallback } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import { Sparkles, Shield, AlertTriangle, RotateCcw } from 'lucide-react';
import { VoiceAnalysisCard } from '../components/VoiceAnalysisCard';
import { VoiceResult } from '../components/VoiceResult';
import { ErrorState } from '@/components/feedback/ErrorState';
import { LoadingState } from '@/components/feedback/LoadingState';
import { Button } from '@/components/ui/Button';
import { SalamNeuralNetwork } from '@/components/three/SalamNeuralNetwork';
import { analyzeVoice } from '@/services/amalApi';
import { useTranslation } from '@/context/LanguageContext';
import { fadeUp, safeMotion } from '@/lib/motion';

function mapVoiceApiError(err, t) {
  const code = err?.code || 'API_ERROR';
  const map = {
    AUTH_REQUIRED: t('voice.apiErrors.authRequired'),
    CSRF_INVALID: t('voice.apiErrors.csrfInvalid'),
    AUDIO_TOO_LARGE: t('voice.apiErrors.tooLarge'),
    UNSUPPORTED_AUDIO_FORMAT: t('voice.apiErrors.unsupportedFormat'),
    INVALID_AUDIO: t('voice.apiErrors.invalidAudio'),
    RATE_LIMITED: t('voice.apiErrors.rateLimited'),
    MODEL_UNAVAILABLE: t('voice.apiErrors.modelUnavailable'),
    MODEL_INFERENCE_FAILED: t('voice.apiErrors.inferenceFailed'),
    API_TIMEOUT: t('voice.apiErrors.timeout'),
    API_UNAVAILABLE: t('voice.apiErrors.networkUnavailable'),
  };
  const base = map[code] || t('voice.apiErrors.generic');
  return err?.requestId ? `${base} (${err.requestId})` : base;
}

/**
 * VoiceAnalysisPage Component
 * Dedicated authenticated page for vocal emotion exploration powered by the
 * backend Whisper Small research prototype (`POST /api/v1/analysis/voice`).
 */
export function VoiceAnalysisPage() {
  const { t, language } = useTranslation();

  const [mode, setMode] = useState('record'); // 'record' | 'upload'
  const [audioBlob, setAudioBlob] = useState(null);
  const [audioUrl, setAudioUrl] = useState(null);
  const [duration, setDuration] = useState(0);
  const [viewState, setViewState] = useState('input'); // 'input' | 'analyzing' | 'result' | 'error'
  const [result, setResult] = useState(null);
  const [errorMessage, setErrorMessage] = useState('');

  const inFlightRef = useRef(false);
  const requestSeqRef = useRef(0);
  const abortControllerRef = useRef(null);
  const audioUrlRef = useRef(null);

  useEffect(() => {
    audioUrlRef.current = audioUrl;
  }, [audioUrl]);

  // Cleanup active request & blob URL on unmount
  useEffect(() => {
    return () => {
      if (abortControllerRef.current) {
        abortControllerRef.current.abort();
      }
      if (audioUrlRef.current && audioUrlRef.current.startsWith('blob:')) {
        URL.revokeObjectURL(audioUrlRef.current);
      }
    };
  }, []);

  const clearSelectedAudio = useCallback(() => {
    if (audioUrlRef.current && audioUrlRef.current.startsWith('blob:')) {
      URL.revokeObjectURL(audioUrlRef.current);
    }
    setAudioBlob(null);
    setAudioUrl(null);
    setDuration(0);
  }, []);

  const handleModeChange = (nextMode) => {
    if (inFlightRef.current || nextMode === mode) return;
    clearSelectedAudio();
    setErrorMessage('');
    setMode(nextMode);
  };

  const handleAudioChange = (blob, url, recDuration) => {
    setAudioBlob(blob);
    setAudioUrl(url);
    setDuration(recDuration);
    setErrorMessage('');
  };

  const handleStartAnalysis = async () => {
    if (!audioBlob || !audioUrl || inFlightRef.current) return;

    inFlightRef.current = true;
    const seq = ++requestSeqRef.current;

    if (abortControllerRef.current) {
      abortControllerRef.current.abort();
    }
    const controller = new AbortController();
    abortControllerRef.current = controller;

    setErrorMessage('');
    setViewState('analyzing');

    try {
      const response = await analyzeVoice(audioBlob, language, { signal: controller.signal });
      if (seq !== requestSeqRef.current) {
        return; // Discard stale response
      }
      setResult(response);
      setViewState('result');
    } catch (err) {
      if (seq !== requestSeqRef.current || err?.code === 'REQUEST_ABORTED') {
        return;
      }
      setErrorMessage(mapVoiceApiError(err, t));
      setViewState('error');
    } finally {
      if (seq === requestSeqRef.current) {
        inFlightRef.current = false;
        abortControllerRef.current = null;
      }
    }
  };

  const handleReturnToInput = () => {
    setErrorMessage('');
    setViewState('input');
  };

  const handleReset = () => {
    if (abortControllerRef.current) {
      abortControllerRef.current.abort();
      abortControllerRef.current = null;
    }
    requestSeqRef.current += 1;
    inFlightRef.current = false;
    clearSelectedAudio();
    setResult(null);
    setErrorMessage('');
    setViewState('input');
  };

  return (
    <motion.main
      {...safeMotion(fadeUp)}
      className="min-h-screen py-10 px-4 sm:px-6 lg:px-8 max-w-5xl mx-auto space-y-8"
    >
      {/* Page Header */}
      <div className="text-center max-w-3xl mx-auto space-y-3">
        <div className="inline-flex items-center gap-2 px-3 py-1 rounded-full bg-teal-500/10 border border-teal-500/20 text-xs font-semibold text-teal-800">
          <Sparkles className="w-3.5 h-3.5 text-teal-600" aria-hidden="true" />
          <span>{t('voice.badge')}</span>
        </div>

        <h1 className="text-3xl sm:text-4xl font-extrabold text-text-primary tracking-tight">
          {t('voice.title')}
        </h1>

        <p className="text-sm sm:text-base text-text-secondary leading-relaxed">
          {t('voice.subtitle')}
        </p>

        {/* Floating 3D Ambient Visual Layer */}
        <div className="w-full max-w-sm h-36 mx-auto relative flex items-center justify-center">
          <SalamNeuralNetwork
            state={viewState === 'analyzing' ? 'processing' : 'idle'}
            className="w-full h-full"
          />
        </div>
      </div>

      {/* Main Flow State Views */}
      <AnimatePresence mode="wait">
        {viewState === 'input' && (
          <motion.div
            key="input-view"
            initial={{ opacity: 0, y: 8 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -8 }}
            transition={{ duration: 0.2 }}
            className="space-y-6"
          >
            <VoiceAnalysisCard
              mode={mode}
              onModeChange={handleModeChange}
              audioBlob={audioBlob}
              audioUrl={audioUrl}
              duration={duration}
              onAudioChange={handleAudioChange}
              onAnalyze={handleStartAnalysis}
              isLoading={false}
            />

            {/* Scientific & Privacy Assurance Bar */}
            <div className="p-4 rounded-[var(--radius-xl)] bg-surface-elevated border border-surface-border flex flex-col sm:flex-row items-center justify-between gap-3 text-xs text-text-muted">
              <div className="flex items-center gap-2">
                <Shield className="w-4 h-4 text-teal-600 shrink-0" aria-hidden="true" />
                <span>{t('voice.privacyNotice')}</span>
              </div>
              <div className="flex items-center gap-1.5 text-text-secondary">
                <AlertTriangle className="w-3.5 h-3.5 text-amber-600 shrink-0" aria-hidden="true" />
                <span>{t('voice.disclaimerShort')}</span>
              </div>
            </div>
          </motion.div>
        )}

        {viewState === 'analyzing' && (
          <motion.div
            key="analyzing-view"
            initial={{ opacity: 0, y: 8 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -8 }}
            transition={{ duration: 0.2 }}
            className="max-w-xl mx-auto py-8"
          >
            <LoadingState
              title={t('voice.analyzingVoice')}
              message={t('voice.processingHint')}
            />
          </motion.div>
        )}

        {viewState === 'result' && (
          <motion.div
            key="result-view"
            initial={{ opacity: 0, y: 8 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -8 }}
            transition={{ duration: 0.2 }}
            className="max-w-3xl mx-auto"
          >
            <VoiceResult result={result} onReset={handleReset} />
          </motion.div>
        )}

        {viewState === 'error' && (
          <motion.div
            key="error-view"
            initial={{ opacity: 0, y: 8 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -8 }}
            transition={{ duration: 0.2 }}
            className="max-w-2xl mx-auto"
          >
            <ErrorState
              title={t('voice.apiErrors.title')}
              message={errorMessage || t('voice.apiErrors.generic')}
              onRetry={handleReturnToInput}
              retryLabel={t('voice.retryLabel')}
              secondaryAction={
                <Button
                  type="button"
                  variant="outline"
                  size="md"
                  onClick={handleReset}
                  className="flex items-center gap-1.5"
                >
                  <RotateCcw className="w-4 h-4" aria-hidden="true" />
                  <span>{t('voice.results.tryAnother')}</span>
                </Button>
              }
            />
          </motion.div>
        )}
      </AnimatePresence>
    </motion.main>
  );
}
