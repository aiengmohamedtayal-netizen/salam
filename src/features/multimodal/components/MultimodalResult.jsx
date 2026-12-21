import { CheckCircle2, RotateCcw, AlertTriangle, Phone, Sparkles } from 'lucide-react';
import { Card } from '@/components/ui/Card';
import { Button } from '@/components/ui/Button';
import { Badge } from '@/components/ui/Badge';
import { AiGuidanceCard } from '@/components/feedback/AiGuidanceCard';
import { ModalityBadge } from './ModalityBadge';
import { ExplanationPanel } from './ExplanationPanel';
import { ImageAnalysisResult } from './ImageAnalysisResult';
import { VideoAnalysisResult } from './VideoAnalysisResult';
import { VoiceResult } from '@/features/voice/components/VoiceResult';
import { useTranslation } from '@/context/LanguageContext';
import { cn } from '@/lib/utils';

/**
 * MultimodalResult Component
 * Displays the exploratory evaluation findings, Explainability (XAI) panel,
 * and essential ethical disclaimers.
 *
 * @param {object} props
 * @param {'textOnly'|'imageOnly'|'multimodal'} props.modality
 * @param {() => void} props.onReset
 * @param {string} [props.className]
 */
export function MultimodalResult({
  modality = 'multimodal',
  dynamicResult,
  imageResult = null,
  imageError = '',
  voiceResult = null,
  voiceError = '',
  videoResult = null,
  videoError = '',
  synthesisResult = null,
  onReset,
  className,
}) {
  const { t, language } = useTranslation();
  const isEn = language === 'en';
  const analyzedModalities = Array.isArray(dynamicResult?.analyzedModalities)
    ? dynamicResult.analyzedModalities
    : [];
  const unprocessedModalities = Array.isArray(dynamicResult?.unprocessedModalities)
    ? dynamicResult.unprocessedModalities
    : [];
  const hasRealSignals = Array.isArray(dynamicResult?.linguisticSignals) && dynamicResult.linguisticSignals.length > 0;
  const isNonStandardStatus = dynamicResult?.status && dynamicResult.status !== 'ok';
  const resolvedSummary = dynamicResult
    ? isEn
      ? dynamicResult.summaryEn || dynamicResult.summary || dynamicResult.summaryAr
      : dynamicResult.summaryAr || dynamicResult.summary || dynamicResult.summaryEn
    : '';
  const activeGuidance = synthesisResult || (Array.isArray(dynamicResult?.recommendations) && dynamicResult.recommendations.length > 0 ? dynamicResult : null);

  return (
    <div className={cn('space-y-6', className)}>
      {/* Top Status Card */}
      <Card
        variant="default"
        padding="md"
        className="border border-surface-border bg-surface-card space-y-4"
      >
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 border-b border-surface-border pb-4">
          <div className="flex items-center gap-2.5">
            <div className="w-8 h-8 rounded-full bg-emerald-500/10 text-emerald-600 flex items-center justify-center shrink-0">
              <CheckCircle2 className="w-5 h-5" aria-hidden="true" />
            </div>
            <div>
              <h3 className="text-base font-bold text-text-primary">
                {t('multimodal.results.title')}
              </h3>
              <p className="text-xs text-text-muted">
                {dynamicResult
                  ? isEn
                    ? `Live model inference (${dynamicResult.status})`
                    : `اكتمل الاستدلال الفعلي للنموذج (${dynamicResult.status})`
                  : t('multimodal.results.statusReady')}
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2 self-start sm:self-center">
            <span className="text-xs text-text-muted">{t('multimodal.results.modalityUsed')}</span>
            <ModalityBadge modality={modality} />
          </div>
        </div>

        {/* Dynamic Model Analysis or Fallback Banner */}
        {dynamicResult ? (
          <div className="p-3.5 rounded-[var(--radius-lg)] bg-teal-500/10 border border-teal-500/20 text-xs text-teal-900 leading-relaxed space-y-1.5">
            <div className="flex flex-wrap items-center justify-between gap-2 font-bold text-teal-800">
              <div className="flex items-center gap-2">
                <Sparkles className="w-4 h-4 text-teal-600 shrink-0" aria-hidden="true" />
                <span>
                  {isEn ? 'Live Model Inference Output:' : 'نتيجة الاستدلال الفعلي عبر النموذج:'}
                </span>
              </div>
              {dynamicResult.ai_enhanced && (
                <Badge variant="primary" size="sm" className="gap-1 text-[11px]">
                  <Sparkles className="w-3 h-3" aria-hidden="true" />
                  <span>{isEn ? 'AI-Enhanced' : 'مُحسَّن بالذكاء الاصطناعي'}</span>
                </Badge>
              )}
            </div>
            <p className="text-xs text-teal-950 font-medium leading-relaxed">{resolvedSummary}</p>
            {dynamicResult.sentimentTone && !isNonStandardStatus && (
              <p className="text-[11px] text-teal-800">
                {isEn ? 'Emotional Tone:' : 'النبرة العاطفية:'}{' '}
                <strong className="font-bold">{dynamicResult.sentimentTone}</strong>
                {dynamicResult.overallRiskLevel &&
                  (isEn
                    ? ` — Indicator Level: ${dynamicResult.overallRiskLevel}`
                    : ` — مستوى المؤشر: ${dynamicResult.overallRiskLevel}`)}
                {Number.isFinite(dynamicResult.confidenceScore) &&
                  ` (${Math.round(dynamicResult.confidenceScore * 100)}%)`}
              </p>
            )}
            {analyzedModalities.length > 0 && (
              <p className="text-[11px] text-teal-900/90">
                {isEn ? 'Evaluated modalities:' : 'الوسائط المُحلَّلة فعلياً:'}{' '}
                <span className="font-mono font-semibold">{analyzedModalities.join(', ')}</span>
              </p>
            )}
            {dynamicResult.visualNote && (
              <p className="text-[11px] text-amber-900 bg-amber-500/10 border border-amber-500/30 rounded-md px-2.5 py-1.5 mt-1">
                {dynamicResult.visualNote}
              </p>
            )}
          </div>
        ) : (
          <div className="p-3.5 rounded-[var(--radius-lg)] bg-teal-500/10 border border-teal-500/20 text-xs text-teal-800 leading-relaxed flex items-start gap-2.5">
            <Sparkles className="w-4 h-4 text-teal-700 shrink-0 mt-0.5" aria-hidden="true" />
            <p>{t('multimodal.results.pendingBackend')}</p>
          </div>
        )}

        {/* Observed Indicators Summary */}
        <div className="space-y-3 pt-1">
          <h4 className="text-xs font-bold text-text-primary">
            {isEn ? 'Model Output Breakdown' : 'تفاصيل مخرجات النموذج الفعلية'}
          </h4>

          <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
            {/* Text Markers */}
            <div className="p-3 rounded-lg border border-surface-border bg-surface-elevated/40 space-y-1">
              <span className="text-xs font-bold text-teal-700 block">
                {t('multimodal.results.textMarkers')}
              </span>
              <p className="text-[11px] text-text-secondary leading-normal">
                {hasRealSignals
                  ? dynamicResult.linguisticSignals.join(' • ')
                  : isNonStandardStatus
                  ? isEn
                    ? 'Insufficient recognized Arabic emotional terms for attribution.'
                    : 'لا توجد مفردات عربية كافية لاستخراج مؤشرات لغوية.'
                  : t('multimodal.results.textMarkersDesc')}
              </p>
            </div>

            {/* Visual Markers */}
            <div className="p-3 rounded-lg border border-surface-border bg-surface-elevated/40 space-y-1">
              <span className="text-xs font-bold text-sky-700 block">
                {t('multimodal.results.visualMarkers')}
              </span>
              <p className="text-[11px] text-text-secondary leading-normal">
                {imageResult ? (
                  imageResult.facial_analysis?.face_count > 0 ? (
                    isEn
                      ? `Standalone image analysis: ${imageResult.facial_analysis.face_count} face(s) (${imageResult.facial_analysis.faces[0]?.expression}).`
                      : `التحليل المستقل للصورة: رُصد ${imageResult.facial_analysis.face_count} وجه (${imageResult.facial_analysis.faces[0]?.expression}).`
                  ) : imageResult.ocr_analysis?.has_text ? (
                    isEn
                      ? `OCR extracted ${imageResult.ocr_analysis.line_count} line(s) of text.`
                      : `استخرج OCR عدد ${imageResult.ocr_analysis.line_count} سطر نصي.`
                  ) : isEn ? (
                    'Image inspected: no faces or readable text detected.'
                  ) : (
                    'تم فحص الصورة: لم يُرصد وجه أو نص مقروء.'
                  )
                ) : unprocessedModalities.includes('image')
                  ? isEn
                    ? 'Not processed: raw image preprocessing (49-d facial encoder) is not bundled.'
                    : 'لم تُعالَج: استخراج خصائص الصور الخام (49 بُعداً) غير مرفق.'
                  : analyzedModalities.includes('visual_features')
                  ? isEn
                    ? 'Evaluated via 49-d visual sequence encoder.'
                    : 'تم التحليل عبر مشفّر التسلسل البصري (49 بُعداً).'
                  : videoResult
                  ? videoResult.visual_analysis?.frames_with_faces > 0
                    ? isEn
                      ? `Video frames: ${videoResult.visual_analysis.frames_with_faces}/${videoResult.visual_analysis.sampled_frames} frame(s) with faces (${videoResult.visual_analysis.dominant_expression}).`
                      : `إطارات الفيديو: رُصدت وجوه في ${videoResult.visual_analysis.frames_with_faces}/${videoResult.visual_analysis.sampled_frames} إطارات (${videoResult.visual_analysis.dominant_expression}).`
                    : videoResult.ocr_analysis?.has_text
                    ? isEn
                      ? `Video OCR extracted ${videoResult.ocr_analysis.line_count} unique line(s).`
                      : `استخرج OCR من الفيديو ${videoResult.ocr_analysis.line_count} سطر نصي فريد.`
                    : isEn
                    ? 'Video inspected: no faces or readable text detected.'
                    : 'تم فحص الفيديو: لم يُرصد وجه أو نص مقروء.'
                  : isEn
                  ? 'No image input submitted.'
                  : 'لم يتم إرفاق صورة.'}
              </p>
            </div>

            {/* Fusion Markers */}
            <div className="p-3 rounded-lg border border-surface-border bg-surface-elevated/40 space-y-1">
              <span className="text-xs font-bold text-amber-700 block">
                {t('multimodal.results.fusionMarkers')}
              </span>
              <p className="text-[11px] text-text-secondary leading-normal">
                {dynamicResult?.trimodalInfo?.trimodal_loaded
                  ? isEn
                    ? `Tri-modal checkpoint active (${analyzedModalities.join(' + ')})`
                    : `النموذج ثلاثي الوسائط نشط (${analyzedModalities.join(' + ')})`
                  : isEn
                  ? 'Single-modality text bundle evaluation.'
                  : 'تم التقييم عبر نموذج النصوص المعاير.'}
              </p>
            </div>
          </div>
        </div>
      </Card>

      {/* Unified AI Multimodal Synthesis or Tailored Recommendations */}
      {activeGuidance && (
        <AiGuidanceCard
          guidance={synthesisResult ? activeGuidance : { recommendations: activeGuidance.recommendations }}
          aiEnhanced={Boolean(synthesisResult ? synthesisResult.ai_enhanced : dynamicResult?.ai_enhanced)}
          crossModalNoteAr={synthesisResult?.crossModalNoteAr}
          crossModalNoteEn={synthesisResult?.crossModalNoteEn}
          titleAr={synthesisResult ? 'الملخص الشامل متعدد الوسائط' : 'إرشادات وتوصيات مخصصة'}
          titleEn={synthesisResult ? 'Unified Multimodal Synthesis' : 'Tailored Supportive Guidance'}
        />
      )}

      {/* Embedded Standalone Image Analysis Result (when an image was uploaded alongside text) */}
      {imageResult && (
        <ImageAnalysisResult
          result={imageResult}
          hideReset
          hideDisclaimer
          hideGuidance={Boolean(synthesisResult)}
        />
      )}

      {imageError && (
        <div className="p-3.5 rounded-[var(--radius-lg)] bg-amber-500/10 border border-amber-500/30 text-xs text-amber-900 leading-relaxed flex items-start gap-2">
          <AlertTriangle className="w-4 h-4 text-amber-700 shrink-0 mt-0.5" aria-hidden="true" />
          <span>{imageError}</span>
        </div>
      )}

      {/* Embedded Real Voice Analysis Result (when audio was recorded/uploaded alongside text) */}
      {voiceResult && (
        <VoiceResult
          result={voiceResult}
          hideReset
          hideDisclaimer
          hideGuidance={Boolean(synthesisResult)}
        />
      )}

      {voiceError && (
        <div className="p-3.5 rounded-[var(--radius-lg)] bg-amber-500/10 border border-amber-500/30 text-xs text-amber-900 leading-relaxed flex items-start gap-2">
          <AlertTriangle className="w-4 h-4 text-amber-700 shrink-0 mt-0.5" aria-hidden="true" />
          <span>{voiceError}</span>
        </div>
      )}

      {/* Embedded Standalone Video Analysis Result (when a video was uploaded alongside text/other media) */}
      {videoResult && (
        <VideoAnalysisResult
          result={videoResult}
          hideReset
          hideDisclaimer
          hideGuidance={Boolean(synthesisResult)}
        />
      )}

      {videoError && (
        <div className="p-3.5 rounded-[var(--radius-lg)] bg-amber-500/10 border border-amber-500/30 text-xs text-amber-900 leading-relaxed flex items-start gap-2">
          <AlertTriangle className="w-4 h-4 text-amber-700 shrink-0 mt-0.5" aria-hidden="true" />
          <span>{videoError}</span>
        </div>
      )}

      {/* Explainability (XAI) Panel */}
      <ExplanationPanel
        modality={modality}
        dynamicResult={dynamicResult}
        imageResult={imageResult}
        videoResult={videoResult}
        synthesisResult={synthesisResult}
      />

      {/* Safety & Hotline Guidance Callout */}
      <div className="p-4 rounded-[var(--radius-xl)] bg-amber-500/10 border border-amber-500/30 space-y-2">
        <div className="flex items-center gap-2 text-amber-900 font-bold text-xs">
          <AlertTriangle className="w-4 h-4 text-amber-700 shrink-0" aria-hidden="true" />
          <span>{isEn ? 'Scientific & Ethical Notice' : 'تنبيه علمي وأخلاقي'}</span>
        </div>
        <p className="text-xs text-text-secondary leading-relaxed">
          {t('multimodal.results.disclaimerNotice')}
        </p>
        <div className="flex items-center gap-2 pt-1 text-xs text-teal-800 font-semibold">
          <Phone className="w-3.5 h-3.5 text-teal-700 shrink-0" aria-hidden="true" />
          <span>{t('multimodal.results.hotlineAdvice')}</span>
        </div>
      </div>

      {/* Reset Action */}
      <div className="flex justify-center pt-2">
        <Button
          type="button"
          variant="secondary"
          size="md"
          onClick={onReset}
          className="flex items-center gap-2"
        >
          <RotateCcw className="w-4 h-4" aria-hidden="true" />
          <span>{t('multimodal.resetCta')}</span>
        </Button>
      </div>
    </div>
  );
}
