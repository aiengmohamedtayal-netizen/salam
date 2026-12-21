import { useState, useMemo, useEffect, useRef } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import { Layers, Activity, GitMerge, Sparkles } from 'lucide-react';
import { MultimodalAnalysisCard } from '../components/MultimodalAnalysisCard';
import { SocialPostPreview } from '../components/SocialPostPreview';
import { AnalysisProcess } from '../components/AnalysisProcess';
import { MultimodalResult } from '../components/MultimodalResult';
import { ImageAnalysisResult } from '../components/ImageAnalysisResult';
import { VideoAnalysisResult } from '../components/VideoAnalysisResult';
import { AnalysisPipelineVisual } from '../components/AnalysisPipelineVisual';
import { SignalOverview } from '../components/SignalOverview';
import { useTranslation } from '@/context/LanguageContext';
import { fadeUp, safeMotion } from '@/lib/motion';
import { cn } from '@/lib/utils';
import { ErrorState } from '@/components/feedback/ErrorState';
import { AiGuidanceCard } from '@/components/feedback/AiGuidanceCard';
import { VoiceResult } from '@/features/voice/components/VoiceResult';
import { analyzeImage, analyzeMultimodalPost, analyzeVideo, analyzeVoice, isAbortError, synthesizeMultimodal } from '@/services/amalApi';

function formatErrorWithRequestId(message, requestId) {
  if (!requestId) return message;
  return (
    <>
      <span>{message}</span>{' '}
      <span dir="ltr" className="inline-block font-mono text-xs text-text-muted">
        ({requestId})
      </span>
    </>
  );
}

function mapMultimodalApiErrorText(err, t, language) {
  if (err?.code === 'RAW_MEDIA_PREPROCESSING_UNAVAILABLE') {
    return language === 'en'
      ? 'Raw image preprocessing is unavailable because 49-d visual feature extractors are not bundled. Please add Arabic post text or a voice recording to run real inference.'
      : 'معالجة الصور الخام غير متاحة لأن مستخرِج الخصائص البصرية (49 بُعداً) غير مرفق. يرجى إدخال نص عربي أو تسجيل صوتي لتشغيل الاستدلال الفعلي.';
  }
  if (err?.code === 'AUTH_REQUIRED') {
    return language === 'en'
      ? 'Please sign in first to run analysis.'
      : 'يرجى تسجيل الدخول أولاً لإجراء التحليل.';
  }
  return t('multimodal.apiUnavailable');
}

function mapVoiceApiErrorText(err, t) {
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
  return map[code] || t('voice.apiErrors.generic');
}

function mapImageApiErrorText(err, t) {
  const code = err?.code || 'API_ERROR';
  const map = {
    AUTH_REQUIRED: t('multimodal.imageApiErrors.authRequired'),
    CSRF_INVALID: t('multimodal.imageApiErrors.csrfInvalid'),
    IMAGE_TOO_LARGE: t('multimodal.imageApiErrors.tooLarge'),
    UNSUPPORTED_IMAGE_FORMAT: t('multimodal.imageApiErrors.unsupportedFormat'),
    INVALID_IMAGE: t('multimodal.imageApiErrors.invalidImage'),
    RATE_LIMITED: t('multimodal.imageApiErrors.rateLimited'),
    MODEL_UNAVAILABLE: t('multimodal.imageApiErrors.modelUnavailable'),
    MODEL_INFERENCE_FAILED: t('multimodal.imageApiErrors.inferenceFailed'),
    API_TIMEOUT: t('multimodal.imageApiErrors.timeout'),
    API_UNAVAILABLE: t('multimodal.imageApiErrors.networkUnavailable'),
  };
  return map[code] || t('multimodal.imageApiErrors.generic');
}

function mapVideoApiErrorText(err, t) {
  const code = err?.code || 'API_ERROR';
  const map = {
    AUTH_REQUIRED: t('multimodal.videoApiErrors.authRequired'),
    CSRF_INVALID: t('multimodal.videoApiErrors.csrfInvalid'),
    VIDEO_TOO_LARGE: t('multimodal.videoApiErrors.tooLarge'),
    UNSUPPORTED_VIDEO_FORMAT: t('multimodal.videoApiErrors.unsupportedFormat'),
    VIDEO_TOO_LONG: t('multimodal.videoApiErrors.tooLong'),
    INVALID_VIDEO: t('multimodal.videoApiErrors.invalidVideo'),
    RATE_LIMITED: t('multimodal.videoApiErrors.rateLimited'),
    MODEL_UNAVAILABLE: t('multimodal.videoApiErrors.modelUnavailable'),
    MODEL_INFERENCE_FAILED: t('multimodal.videoApiErrors.inferenceFailed'),
    API_TIMEOUT: t('multimodal.videoApiErrors.timeout'),
    API_UNAVAILABLE: t('multimodal.videoApiErrors.networkUnavailable'),
  };
  return map[code] || t('multimodal.videoApiErrors.generic');
}

/**
 * MultimodalAnalysisPage Component
 * Main page for multimodal social-media content analysis.
 * Multimodal analysis workspace integrated with the AMAL API.
 */
export function MultimodalAnalysisPage() {
  const { t, language } = useTranslation();

  const [activeTab, setActiveTab] = useState('workspace');
  const [text, setText] = useState('');
  const [imageFile, setImageFile] = useState(null);
  const [imagePreviewUrl, setImagePreviewUrl] = useState(null);
  const [audioBlob, setAudioBlob] = useState(null);
  const [audioUrl, setAudioUrl] = useState(null);
  const [audioDuration, setAudioDuration] = useState(0);
  const [videoFile, setVideoFile] = useState(null);
  const [videoPreviewUrl, setVideoPreviewUrl] = useState(null);
  const [videoDuration, setVideoDuration] = useState(0);
  const [viewState, setViewState] = useState('input'); // 'input' | 'analyzing' | 'result'
  const [multimodalResult, setMultimodalResult] = useState(null);
  const [textError, setTextError] = useState('');
  const [imageResult, setImageResult] = useState(null);
  const [imageError, setImageError] = useState('');
  const [voiceResult, setVoiceResult] = useState(null);
  const [voiceError, setVoiceError] = useState('');
  const [videoResult, setVideoResult] = useState(null);
  const [videoError, setVideoError] = useState('');
  const [synthesisResult, setSynthesisResult] = useState(null);
  const [analysisError, setAnalysisError] = useState(null);
  const mediaUrlsRef = useRef({ image: null, audio: null, video: null });
  const analysisAbortRef = useRef(null);

  useEffect(() => {
    mediaUrlsRef.current = {
      image: imagePreviewUrl,
      audio: audioUrl,
      video: videoPreviewUrl,
    };
  }, [imagePreviewUrl, audioUrl, videoPreviewUrl]);

  useEffect(() => () => {
    analysisAbortRef.current?.abort();
    analysisAbortRef.current = null;
    const urls = mediaUrlsRef.current;
    Object.values(urls).forEach((url) => {
      if (url && url.startsWith('blob:')) {
        URL.revokeObjectURL(url);
      }
    });
  }, []);

  // Determine active input modality across Text, Image, Voice, Video
  const modality = useMemo(() => {
    const hasText = text && text.trim().length > 0;
    const hasImage = Boolean(imagePreviewUrl);
    const hasAudio = Boolean(audioUrl && audioDuration >= 2);
    const hasVideo = Boolean(videoPreviewUrl);

    if (hasText && hasImage && hasAudio && hasVideo) return 'quadModal';
    if (hasVideo && [hasText, hasImage, hasAudio].filter(Boolean).length >= 2) return 'videoMultimodal';
    if (hasText && hasVideo) return 'textVideo';
    if (hasImage && hasVideo) return 'imageVideo';
    if (hasAudio && hasVideo) return 'voiceVideo';
    if (hasVideo) return 'videoOnly';
    if (hasText && hasImage && hasAudio) return 'triModal';
    if (hasText && hasImage) return 'multimodal';
    if (hasText && hasAudio) return 'textVoice';
    if (hasImage && hasAudio) return 'imageVoice';
    if (hasText) return 'textOnly';
    if (hasImage) return 'imageOnly';
    if (hasAudio) return 'voiceOnly';
    return 'empty';
  }, [text, imagePreviewUrl, audioUrl, audioDuration, videoPreviewUrl]);

  const handleImageChange = (file, url) => {
    setImageFile(file);
    setImagePreviewUrl(url);
  };

  const handleAudioChange = (blob, url, duration) => {
    setAudioBlob(blob);
    setAudioUrl(url);
    setAudioDuration(duration);
  };

  const handleVideoChange = (file, url, duration = 0) => {
    setVideoFile(file);
    setVideoPreviewUrl(url);
    setVideoDuration(duration);
  };

  const handleReset = () => {
    analysisAbortRef.current?.abort();
    analysisAbortRef.current = null;
    if (imagePreviewUrl && imagePreviewUrl.startsWith('blob:')) {
      URL.revokeObjectURL(imagePreviewUrl);
    }
    if (audioUrl && audioUrl.startsWith('blob:')) {
      URL.revokeObjectURL(audioUrl);
    }
    if (videoPreviewUrl && videoPreviewUrl.startsWith('blob:')) {
      URL.revokeObjectURL(videoPreviewUrl);
    }
    setText('');
    setImageFile(null);
    setImagePreviewUrl(null);
    setAudioBlob(null);
    setAudioUrl(null);
    setAudioDuration(0);
    setVideoFile(null);
    setVideoPreviewUrl(null);
    setVideoDuration(0);
    setMultimodalResult(null);
    setTextError('');
    setImageResult(null);
    setImageError('');
    setVoiceResult(null);
    setVoiceError('');
    setVideoResult(null);
    setVideoError('');
    setSynthesisResult(null);
    setAnalysisError(null);
    setViewState('input');
  };

  const handleStartAnalysis = async () => {
    if (modality === 'empty') return;
    const hasText = Boolean(text && text.trim().length > 0);
    const hasImage = Boolean(imageFile && imagePreviewUrl);
    const hasAudio = Boolean(audioBlob && audioUrl && audioDuration >= 2);
    const hasVideo = Boolean(videoFile && videoPreviewUrl);

    analysisAbortRef.current?.abort();
    const controller = new AbortController();
    analysisAbortRef.current = controller;

    setAnalysisError(null);
    setTextError('');
    setImageResult(null);
    setImageError('');
    setVoiceResult(null);
    setVoiceError('');
    setVideoResult(null);
    setVideoError('');
    setMultimodalResult(null);
    setSynthesisResult(null);
    setViewState('analyzing');

    try {
      const tasks = {};
      if (hasText) {
        tasks.text = analyzeMultimodalPost({ text, modality }, language, { signal: controller.signal });
      }
      if (hasImage) {
        tasks.image = analyzeImage(imageFile, language, { signal: controller.signal });
      }
      if (hasAudio) {
        tasks.audio = analyzeVoice(audioBlob, language, { signal: controller.signal });
      }
      if (hasVideo) {
        tasks.video = analyzeVideo(videoFile, language, { signal: controller.signal });
      }

      const keys = Object.keys(tasks);
      const settledList = await Promise.allSettled(Object.values(tasks));
      if (controller.signal.aborted || analysisAbortRef.current !== controller) {
        return;
      }
      const outcomes = Object.fromEntries(keys.map((k, idx) => [k, settledList[idx]]));

      const textOut = outcomes.text;
      const imageOut = outcomes.image;
      const audioOut = outcomes.audio;
      const videoOut = outcomes.video;

      const anySuccess = settledList.some((entry) => entry.status === 'fulfilled');
      if (!anySuccess) {
        const firstErr =
          (textOut?.status === 'rejected' && { kind: 'text', err: textOut.reason }) ||
          (imageOut?.status === 'rejected' && { kind: 'image', err: imageOut.reason }) ||
          (audioOut?.status === 'rejected' && { kind: 'audio', err: audioOut.reason }) ||
          (videoOut?.status === 'rejected' && { kind: 'video', err: videoOut.reason });
        const msg =
          firstErr?.kind === 'image'
            ? mapImageApiErrorText(firstErr.err, t)
            : firstErr?.kind === 'audio'
            ? mapVoiceApiErrorText(firstErr.err, t)
            : firstErr?.kind === 'video'
            ? mapVideoApiErrorText(firstErr.err, t)
            : mapMultimodalApiErrorText(firstErr?.err, t, language);
        setAnalysisError(formatErrorWithRequestId(msg, firstErr?.err?.requestId));
        setViewState('error');
        return;
      }

      if (imageOut?.status === 'fulfilled') {
        setImageResult(imageOut.value);
      } else if (imageOut?.status === 'rejected') {
        setImageError(formatErrorWithRequestId(mapImageApiErrorText(imageOut.reason, t), imageOut.reason?.requestId));
      }

      if (audioOut?.status === 'fulfilled') {
        setVoiceResult(audioOut.value);
      } else if (audioOut?.status === 'rejected') {
        setVoiceError(formatErrorWithRequestId(mapVoiceApiErrorText(audioOut.reason, t), audioOut.reason?.requestId));
      }

      if (videoOut?.status === 'fulfilled') {
        setVideoResult(videoOut.value);
      } else if (videoOut?.status === 'rejected') {
        setVideoError(formatErrorWithRequestId(mapVideoApiErrorText(videoOut.reason, t), videoOut.reason?.requestId));
      }

      if (textOut?.status === 'fulfilled') {
        let mmRes = textOut.value;
        const processedSet = new Set(mmRes.analyzedModalities || []);
        let remainingUnprocessed = [...(mmRes.unprocessedModalities || [])];

        if (imageOut?.status === 'fulfilled') {
          processedSet.add('image');
          remainingUnprocessed = remainingUnprocessed.filter((m) => m !== 'image');
        }
        if (audioOut?.status === 'fulfilled') {
          processedSet.add('voice');
          remainingUnprocessed = remainingUnprocessed.filter((m) => m !== 'audio');
        }
        if (videoOut?.status === 'fulfilled') {
          processedSet.add('video');
          remainingUnprocessed = remainingUnprocessed.filter((m) => m !== 'video');
        }

        const updatedVisualNote = remainingUnprocessed.length
          ? language === 'en'
            ? `Unprocessed modalities (${remainingUnprocessed.join(', ')}): could not be evaluated in this run.`
            : `الوسائط غير المعالجة (${remainingUnprocessed.join('، ')}): تعذر تحليلها في هذه المحاولة.`
          : null;

        mmRes = {
          ...mmRes,
          analyzedModalities: Array.from(processedSet),
          unprocessedModalities: remainingUnprocessed,
          visualNote: updatedVisualNote,
        };
        setMultimodalResult(mmRes);
      } else if (textOut?.status === 'rejected') {
        setTextError(
          formatErrorWithRequestId(
            mapMultimodalApiErrorText(textOut.reason, t, language),
            textOut.reason?.requestId
          )
        );
      }

      const succeededCount = [textOut, imageOut, audioOut, videoOut].filter((o) => o?.status === 'fulfilled').length;
      if (succeededCount >= 2) {
        const synth = await synthesizeMultimodal(
          {
            modality,
            text,
            textResult: textOut?.status === 'fulfilled' ? textOut.value : null,
            imageResult: imageOut?.status === 'fulfilled' ? imageOut.value : null,
            voiceResult: audioOut?.status === 'fulfilled' ? audioOut.value : null,
            videoResult: videoOut?.status === 'fulfilled' ? videoOut.value : null,
          },
          language,
          { signal: controller.signal }
        ).catch(() => null);
        if (controller.signal.aborted || analysisAbortRef.current !== controller) {
          return;
        }
        if (synth) {
          setSynthesisResult(synth);
        }
      }

      if (analysisAbortRef.current === controller) {
        setViewState('result');
      }
    } catch (err) {
      if (isAbortError(err) || controller.signal.aborted || analysisAbortRef.current !== controller) {
        return;
      }
      const msg = mapMultimodalApiErrorText(err, t, language);
      setAnalysisError(formatErrorWithRequestId(msg, err?.requestId));
      setViewState('error');
    }
  };

  const tabs = [
    { id: 'workspace', label: t('multimodal.tabs.workspace'), icon: Layers },
    { id: 'pipeline', label: t('multimodal.tabs.pipeline'), icon: GitMerge },
    { id: 'overview', label: t('multimodal.tabs.overview'), icon: Activity },
  ];

  return (
    <motion.main
      {...safeMotion(fadeUp)}
      className="min-h-dvh py-10 px-4 sm:px-6 lg:px-8 max-w-7xl mx-auto space-y-8"
    >
      {/* Page Header */}
      <div className="text-center max-w-3xl mx-auto space-y-3">
        <div className="inline-flex items-center gap-2 px-3 py-1 rounded-full bg-teal-500/10 border border-teal-500/20 text-xs font-semibold text-teal-800">
          <Sparkles className="w-3.5 h-3.5 text-teal-600" aria-hidden="true" />
          <span>{t('multimodal.pageBadge')}</span>
        </div>

        <h1 className="text-3xl sm:text-4xl font-extrabold text-text-primary tracking-tight">
          {t('multimodal.pageTitle')}
        </h1>

        <p className="text-sm sm:text-base text-text-secondary leading-relaxed">
          {t('multimodal.pageSubtitle')}
        </p>

        {/* Navigation Tabs */}
        <div className="flex items-center justify-center pt-2">
          <div className="flex items-center gap-1.5 p-1 rounded-xl bg-surface-elevated/80 border border-surface-border">
            {tabs.map((tab) => {
              const Icon = tab.icon;
              const isSelected = activeTab === tab.id;
              return (
                <button
                  key={tab.id}
                  type="button"
                  onClick={() => setActiveTab(tab.id)}
                  className={cn(
                    'flex items-center gap-2 px-4 py-2 text-xs sm:text-sm font-semibold rounded-lg transition-all duration-150',
                    isSelected
                      ? 'bg-surface-card text-teal-700 shadow-sm border border-surface-border'
                      : 'text-text-muted hover:text-text-primary'
                  )}
                >
                  <Icon className="w-4 h-4 shrink-0" aria-hidden="true" />
                  <span>{tab.label}</span>
                </button>
              );
            })}
          </div>
        </div>
      </div>

      {/* Main Tab Content */}
      <AnimatePresence mode="wait">
    {activeTab === 'workspace' && (
          <motion.div
            key="workspace-tab"
            initial={{ opacity: 0, y: 8 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -8 }}
            transition={{ duration: 0.2 }}
            className="space-y-8"
          >
            {viewState === 'input' && (
              <div className="grid grid-cols-1 lg:grid-cols-12 gap-8 items-start">
                {/* Left (Desktop): Input Workspace Card */}
                <div className="lg:col-span-7">
                  <MultimodalAnalysisCard
                    text={text}
                    onTextChange={setText}
                    imageFile={imageFile}
                    imagePreviewUrl={imagePreviewUrl}
                    onImageChange={handleImageChange}
                    audioBlob={audioBlob}
                    audioUrl={audioUrl}
                    audioDuration={audioDuration}
                    onAudioChange={handleAudioChange}
                    videoFile={videoFile}
                    videoPreviewUrl={videoPreviewUrl}
                    videoDuration={videoDuration}
                    onVideoChange={handleVideoChange}
                    modality={modality}
                    onAnalyze={handleStartAnalysis}
                    onReset={handleReset}
                  />
                </div>

                {/* Right (Desktop): Live Social Post Preview */}
                <div className="lg:col-span-5 space-y-3 sticky top-24">
                  <div className="text-xs font-bold text-text-secondary px-1">
                    {t('multimodal.postPreviewTitle')}
                  </div>
                  <SocialPostPreview
                    text={text}
                    imageUrl={imagePreviewUrl}
                    audioUrl={audioUrl}
                    audioDuration={audioDuration}
                    videoUrl={videoPreviewUrl}
                  />
                </div>
              </div>
            )}

            {viewState === 'analyzing' && (
              <div className="max-w-2xl mx-auto">
                <AnalysisProcess modality={modality} />
              </div>
            )}

            {viewState === 'result' && (
              <div className="max-w-4xl mx-auto space-y-4">
                {!multimodalResult ? (
                  <>
                    {textError && (
                      <div className="p-3.5 rounded-[var(--radius-lg)] bg-amber-500/10 border border-amber-500/30 text-xs text-amber-900 leading-relaxed">
                        {textError}
                      </div>
                    )}
                    {imageError && (
                      <div className="p-3.5 rounded-[var(--radius-lg)] bg-amber-500/10 border border-amber-500/30 text-xs text-amber-900 leading-relaxed">
                        {imageError}
                      </div>
                    )}
                    {voiceError && (
                      <div className="p-3.5 rounded-[var(--radius-lg)] bg-amber-500/10 border border-amber-500/30 text-xs text-amber-900 leading-relaxed">
                        {voiceError}
                      </div>
                    )}
                    {videoError && (
                      <div className="p-3.5 rounded-[var(--radius-lg)] bg-amber-500/10 border border-amber-500/30 text-xs text-amber-900 leading-relaxed">
                        {videoError}
                      </div>
                    )}
                    {synthesisResult && (
                      <AiGuidanceCard
                        guidance={synthesisResult}
                        aiEnhanced={Boolean(synthesisResult.ai_enhanced)}
                        crossModalNoteAr={synthesisResult.crossModalNoteAr}
                        crossModalNoteEn={synthesisResult.crossModalNoteEn}
                        titleAr="الملخص الشامل متعدد الوسائط"
                        titleEn="Unified Multimodal Synthesis"
                      />
                    )}
                    {imageResult && (
                      <ImageAnalysisResult
                        result={imageResult}
                        onReset={handleReset}
                        hideReset={Boolean(voiceResult || videoResult)}
                        hideDisclaimer={Boolean(voiceResult || videoResult)}
                        hideGuidance={Boolean(synthesisResult)}
                      />
                    )}
                    {voiceResult && (
                      <VoiceResult
                        result={voiceResult}
                        onReset={handleReset}
                        hideReset={Boolean(videoResult)}
                        hideDisclaimer={Boolean(videoResult)}
                        hideGuidance={Boolean(synthesisResult)}
                      />
                    )}
                    {videoResult && (
                      <VideoAnalysisResult
                        result={videoResult}
                        onReset={handleReset}
                        hideGuidance={Boolean(synthesisResult)}
                      />
                    )}
                  </>
                ) : (
                  <MultimodalResult
                    modality={modality}
                    dynamicResult={multimodalResult}
                    imageResult={imageResult}
                    imageError={imageError}
                    voiceResult={voiceResult}
                    voiceError={voiceError}
                    videoResult={videoResult}
                    videoError={videoError}
                    synthesisResult={synthesisResult}
                    onReset={handleReset}
                  />
                )}
              </div>
            )}
            {viewState === 'error' && (
              <div className="max-w-2xl mx-auto">
                <ErrorState
                  title={t('multimodal.apiUnavailableTitle')}
                  message={analysisError}
                  onRetry={() => setViewState('input')}
                  retryLabel={t('multimodal.resetCta')}
                />
              </div>
            )}
          </motion.div>
        )}

        {activeTab === 'pipeline' && (
          <motion.div
            key="pipeline-tab"
            initial={{ opacity: 0, y: 8 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -8 }}
            transition={{ duration: 0.2 }}
          >
            <AnalysisPipelineVisual />
          </motion.div>
        )}

        {activeTab === 'overview' && (
          <motion.div
            key="overview-tab"
            initial={{ opacity: 0, y: 8 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -8 }}
            transition={{ duration: 0.2 }}
          >
            <SignalOverview />
          </motion.div>
        )}
      </AnimatePresence>
    </motion.main>
  );
}
