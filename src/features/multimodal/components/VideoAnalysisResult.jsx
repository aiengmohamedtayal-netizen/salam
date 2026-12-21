import {
  Video,
  FileText,
  Info,
  AlertTriangle,
  CheckCircle2,
  RotateCcw,
  Phone,
  Sparkles,
  ScanFace,
  Volume2,
  Clock,
} from 'lucide-react';
import { Card } from '@/components/ui/Card';
import { Button } from '@/components/ui/Button';
import { AiGuidanceCard } from '@/components/feedback/AiGuidanceCard';
import { VoiceResult } from '@/features/voice/components/VoiceResult';
import { useTranslation } from '@/context/LanguageContext';
import { cn } from '@/lib/utils';

const EXPRESSION_STYLES = {
  neutral: 'bg-slate-500/15 text-slate-800 border-slate-500/30',
  happy: 'bg-emerald-500/15 text-emerald-800 border-emerald-500/30',
  sad: 'bg-sky-500/15 text-sky-800 border-sky-500/30',
  angry: 'bg-rose-500/15 text-rose-800 border-rose-500/30',
  fear: 'bg-amber-500/15 text-amber-900 border-amber-500/30',
  disgust: 'bg-orange-500/15 text-orange-900 border-orange-500/30',
  surprise: 'bg-indigo-500/15 text-indigo-800 border-indigo-500/30',
};

function pct(value) {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '—';
  return `${Math.round(value * 100)}%`;
}

function formatTs(seconds) {
  if (typeof seconds !== 'number' || !Number.isFinite(seconds)) return '00:00';
  const mins = Math.floor(seconds / 60);
  const secs = Math.floor(seconds % 60);
  return `${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}`;
}

/**
 * VideoAnalysisResult Component
 * Renders genuine video-analysis outputs from `POST /api/v1/analysis/video`:
 * - Visual frame timeline & facial expression summary (YuNet + ViT FER)
 * - Deduplicated on-screen Arabic/English OCR + Arabic NLP analysis
 * - Extracted audio stream vocal tone analysis (Whisper Small)
 */
export function VideoAnalysisResult({
  result,
  onReset,
  hideReset = false,
  hideDisclaimer = false,
  hideGuidance = false,
  className,
}) {
  const { t, language } = useTranslation();
  const isEn = language === 'en';

  if (!result || typeof result !== 'object') {
    return null;
  }

  const videoInfo = result.video_info || {};
  const visual = result.visual_analysis || {};
  const ocr = result.ocr_analysis || {};
  const textAnalysis = result.text_analysis || null;
  const audio = result.audio_analysis || null;
  const disclaimer = result.disclaimer || {};
  const timeline = Array.isArray(visual.timeline) ? visual.timeline : [];
  const distribution =
    visual.expression_distribution && typeof visual.expression_distribution === 'object'
      ? Object.entries(visual.expression_distribution).sort((a, b) => b[1] - a[1])
      : [];
  const isNoSignal = result.status === 'no_signal';

  const getExpressionLabel = (key) => {
    const translated = t(`multimodal.imageResults.expressions.${key}`);
    return translated && translated !== `multimodal.imageResults.expressions.${key}` ? translated : key;
  };

  const audioHasModelOutput =
    audio && ['ok', 'uncertain', 'silent', 'too_short', 'out_of_scope', 'abstained'].includes(audio.status);

  return (
    <div className={cn('space-y-6', className)} data-testid="video-analysis-result" data-status={result.status}>
      <Card variant="default" padding="lg" className="border border-surface-border bg-surface-card space-y-5">
        {/* Header */}
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 border-b border-surface-border pb-4">
          <div className="flex items-start gap-3">
            <div
              className={cn(
                'w-10 h-10 rounded-full flex items-center justify-center shrink-0',
                isNoSignal ? 'bg-amber-500/15 text-amber-700' : 'bg-indigo-500/15 text-indigo-700'
              )}
            >
              {isNoSignal ? (
                <AlertTriangle className="w-5 h-5" aria-hidden="true" />
              ) : (
                <CheckCircle2 className="w-5 h-5" aria-hidden="true" />
              )}
            </div>
            <div className="space-y-0.5">
              <h3 className="text-base font-bold text-text-primary">
                {isNoSignal ? t('multimodal.videoResults.noSignalTitle') : t('multimodal.videoResults.title')}
              </h3>
              <p className="text-xs text-text-muted leading-relaxed">
                {isNoSignal ? t('multimodal.videoResults.noSignalDesc') : t('multimodal.videoResults.subtitle')}
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2 text-[11px] text-text-muted">
            {videoInfo.format && (
              <span dir="ltr" className="px-2.5 py-1 rounded-full bg-surface-elevated border border-surface-border font-mono">
                {String(videoInfo.format).toUpperCase()} {videoInfo.width}×{videoInfo.height}
              </span>
            )}
            {Number.isFinite(videoInfo.duration_sec) && (
              <span dir="ltr" className="px-2.5 py-1 rounded-full bg-surface-elevated border border-surface-border font-mono">
                {videoInfo.duration_sec}s
              </span>
            )}
            {Number.isFinite(videoInfo.sampled_frames) && (
              <span className="px-2.5 py-1 rounded-full bg-surface-elevated border border-surface-border">
                {videoInfo.sampled_frames} {t('multimodal.videoResults.framesBadge')}
              </span>
            )}
            {Number.isFinite(result.processing_ms) && (
              <span dir="ltr" className="px-2.5 py-1 rounded-full bg-surface-elevated border border-surface-border font-mono">
                {result.processing_ms} ms
              </span>
            )}
          </div>
        </div>

        {/* Path A: Visual Frame Timeline & Facial Expressions */}
        <div className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <ScanFace className="w-4 h-4 text-sky-600" aria-hidden="true" />
              <h4 className="text-sm font-bold text-text-primary">
                {t('multimodal.videoResults.visualTitle')}
              </h4>
            </div>
            <span className="text-xs font-semibold text-text-secondary">
              {t('multimodal.videoResults.framesWithFaces')}{' '}
              <span dir="ltr" className="font-mono font-bold text-text-primary">
                {visual.frames_with_faces ?? 0}/{visual.sampled_frames ?? timeline.length}
              </span>
            </span>
          </div>

          {!visual.frames_with_faces ? (
            <div className="p-3.5 rounded-lg border border-surface-border bg-surface-elevated/40 text-xs text-text-secondary">
              {visual.note || t('multimodal.videoResults.noFaces')}
            </div>
          ) : (
            <div className="space-y-4">
              {/* Dominant Expression & Distribution */}
              <div className="p-4 rounded-[var(--radius-lg)] border border-surface-border bg-surface-elevated/40 space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <span className="text-xs font-bold text-text-secondary">
                      {t('multimodal.videoResults.dominantExpression')}
                    </span>
                    <span
                      className={cn(
                        'inline-flex items-center px-2.5 py-0.5 rounded-full border text-xs font-bold',
                        EXPRESSION_STYLES[visual.dominant_expression] || EXPRESSION_STYLES.neutral
                      )}
                    >
                      {getExpressionLabel(visual.dominant_expression)}
                    </span>
                  </div>

                  {Number.isFinite(visual.dominant_confidence) && (
                    <span className="text-[11px] text-text-muted">
                      {t('multimodal.imageResults.expressionConfidence')}{' '}
                      <strong dir="ltr" className="font-mono text-text-primary">
                        {pct(visual.dominant_confidence)}
                      </strong>
                    </span>
                  )}
                </div>

                {distribution.length > 0 && (
                  <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
                    {distribution.map(([label, share]) => (
                      <div key={label} className="space-y-1">
                        <div className="flex items-center justify-between text-[11px] text-text-secondary">
                          <span>{getExpressionLabel(label)}</span>
                          <span dir="ltr" className="font-mono font-semibold text-text-primary">
                            {pct(share)}
                          </span>
                        </div>
                        <div className="h-1.5 w-full rounded-full bg-surface-border overflow-hidden">
                          <div
                            className={cn(
                              'h-full rounded-full transition-all',
                              label === visual.dominant_expression ? 'bg-sky-600' : 'bg-sky-400/50'
                            )}
                            style={{ width: `${Math.max(4, Math.round(share * 100))}%` }}
                          />
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              {/* Sampled Frame Timeline */}
              {timeline.length > 0 && (
                <div className="space-y-2">
                  <span className="text-xs font-bold text-text-secondary block">
                    {t('multimodal.videoResults.timelineTitle')}
                  </span>
                  <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5">
                    {timeline.map((item, idx) => (
                      <div
                        key={idx}
                        className="p-2.5 rounded-lg border border-surface-border bg-surface-elevated/30 space-y-1.5"
                      >
                        <div className="flex items-center justify-between text-[11px] text-text-muted">
                          <span dir="ltr" className="inline-flex items-center gap-1 font-mono font-semibold text-text-primary">
                            <Clock className="w-3 h-3 text-teal-600" aria-hidden="true" />
                            {formatTs(item.timestamp_sec)}
                          </span>
                          <span className="text-[10px]">
                            #{idx + 1}
                          </span>
                        </div>
                        {item.face_count > 0 && item.primary_expression ? (
                          <div className="flex items-center justify-between gap-1">
                            <span
                              className={cn(
                                'inline-flex items-center px-2 py-0.5 rounded-full border text-[10px] font-bold truncate',
                                EXPRESSION_STYLES[item.primary_expression] || EXPRESSION_STYLES.neutral
                              )}
                            >
                              {getExpressionLabel(item.primary_expression)}
                            </span>
                            <span dir="ltr" className="text-[10px] font-mono text-text-muted shrink-0">
                              {pct(item.confidence)}
                            </span>
                          </div>
                        ) : (
                          <span className="text-[11px] text-text-muted block">
                            {t('multimodal.videoResults.noFaceInFrame')}
                          </span>
                        )}
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {visual.note && (
                <p className="text-[11px] text-amber-900 bg-amber-500/10 border border-amber-500/25 rounded-md px-3 py-2 leading-relaxed">
                  {visual.note}
                </p>
              )}
            </div>
          )}

          {visual.model_info?.name && (
            <div className="flex items-center gap-1.5 text-[11px] text-text-muted">
              <Video className="w-3.5 h-3.5 shrink-0" aria-hidden="true" />
              <span>{t('multimodal.imageResults.modelProvenance')}</span>
              <span dir="ltr" className="font-mono">
                {visual.detector_info?.name || 'YuNet'} + {visual.model_info.name} ({visual.model_info.license})
              </span>
            </div>
          )}
        </div>

        {/* Path B: On-screen OCR & Arabic NLP Text Analysis */}
        <div className="pt-4 border-t border-surface-border space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <FileText className="w-4 h-4 text-teal-600" aria-hidden="true" />
              <h4 className="text-sm font-bold text-text-primary">
                {t('multimodal.videoResults.ocrTitle')}
              </h4>
            </div>

            {ocr.has_text && (
              <div className="flex items-center gap-3 text-[11px] text-text-muted">
                <span>
                  {t('multimodal.imageResults.ocrLines')}{' '}
                  <strong dir="ltr" className="font-mono text-text-primary">
                    {ocr.line_count}
                  </strong>
                </span>
                {Number.isFinite(ocr.average_confidence) && (
                  <span>
                    {t('multimodal.imageResults.ocrConfidence')}{' '}
                    <strong dir="ltr" className="font-mono text-text-primary">
                      {pct(ocr.average_confidence)}
                    </strong>
                  </span>
                )}
              </div>
            )}
          </div>

          {!ocr.has_text ? (
            <div className="p-3.5 rounded-lg border border-surface-border bg-surface-elevated/40 text-xs text-text-secondary">
              {t('multimodal.videoResults.noText')}
            </div>
          ) : (
            <div className="space-y-3">
              <div className="p-3.5 rounded-[var(--radius-lg)] border border-surface-border bg-surface-elevated/40 space-y-1.5">
                <span className="text-[11px] font-bold text-text-muted block">
                  {t('multimodal.imageResults.extractedTextLabel')}
                </span>
                <p
                  dir="auto"
                  className="text-xs text-text-primary whitespace-pre-wrap leading-relaxed font-medium"
                >
                  {ocr.extracted_text}
                </p>
              </div>

              {textAnalysis && (
                <div className="p-4 rounded-[var(--radius-lg)] border border-teal-500/25 bg-teal-500/5 space-y-2">
                  <div className="flex items-center gap-2 text-xs font-bold text-teal-800">
                    <Sparkles className="w-4 h-4 text-teal-600 shrink-0" aria-hidden="true" />
                    <span>{t('multimodal.imageResults.textAnalysisTitle')}</span>
                  </div>

                  {textAnalysis.status === 'ok' ? (
                    <div className="space-y-1.5 text-xs text-text-secondary">
                      <div className="flex flex-wrap items-center gap-4">
                        <span>
                          {t('multimodal.imageResults.textAnalysisLevel')}{' '}
                          <strong className="text-teal-900">{textAnalysis.indicator_level}</strong>
                        </span>
                        {Number.isFinite(textAnalysis.distress_probability) && (
                          <span>
                            {t('multimodal.imageResults.textAnalysisProb')}{' '}
                            <strong dir="ltr" className="font-mono text-text-primary">
                              {pct(textAnalysis.distress_probability)}
                            </strong>
                          </span>
                        )}
                        {Number.isFinite(textAnalysis.confidence_score) && (
                          <span>
                            {t('multimodal.imageResults.textAnalysisConfidence')}{' '}
                            <strong dir="ltr" className="font-mono text-text-primary">
                              {pct(textAnalysis.confidence_score)}
                            </strong>
                          </span>
                        )}
                      </div>

                      {textAnalysis.guidance?.summary && (
                        <p className="text-xs text-text-primary leading-relaxed pt-1">
                          {textAnalysis.guidance.summary}
                        </p>
                      )}

                      {Array.isArray(textAnalysis.influenced_spans) && textAnalysis.influenced_spans.length > 0 && (
                        <p className="text-[11px] text-text-muted">
                          {t('multimodal.imageResults.textAnalysisSpans')}{' '}
                          <span className="text-text-primary font-medium">
                            {textAnalysis.influenced_spans.join(' • ')}
                          </span>
                        </p>
                      )}
                    </div>
                  ) : (
                    <div className="text-xs text-text-secondary space-y-1">
                      <p>
                        {t('multimodal.imageResults.textAnalysisNonOk')}{' '}
                        <span dir="ltr" className="font-mono font-semibold text-text-primary">
                          {textAnalysis.status}
                        </span>
                      </p>
                      {textAnalysis.guidance?.summary && (
                        <p className="text-xs text-text-muted">{textAnalysis.guidance.summary}</p>
                      )}
                    </div>
                  )}
                </div>
              )}
            </div>
          )}
        </div>

        {/* Path C: Extracted Audio Stream Summary */}
        <div className="pt-4 border-t border-surface-border space-y-3">
          <div className="flex items-center gap-2">
            <Volume2 className="w-4 h-4 text-emerald-600" aria-hidden="true" />
            <h4 className="text-sm font-bold text-text-primary">
              {t('multimodal.videoResults.audioTitle')}
            </h4>
          </div>

          {!audioHasModelOutput && (
            <div className="p-3.5 rounded-lg border border-surface-border bg-surface-elevated/40 text-xs text-text-secondary">
              {audio?.message || t('multimodal.videoResults.noAudio')}
            </div>
          )}
        </div>
      </Card>

      {/* Embedded VoiceResult for extracted video audio stream */}
      {audioHasModelOutput && (
        <VoiceResult
          result={audio}
          hideReset
          hideDisclaimer
          hideGuidance
        />
      )}

      {/* AI-Enhanced Video Guidance */}
      {!hideGuidance && result.guidance && (
        <AiGuidanceCard
          guidance={result.guidance}
          aiEnhanced={Boolean(result.ai_enhanced)}
          titleAr="خلاصة وإرشادات تحليل الفيديو"
          titleEn="Video Analysis Summary & Guidance"
        />
      )}

      {/* Non-Diagnostic Ethical Disclaimer */}
      {!hideDisclaimer && (
        <div className="p-4 rounded-[var(--radius-xl)] bg-amber-500/10 border border-amber-500/30 space-y-2">
          <div className="flex items-center gap-2 text-amber-900 font-bold text-xs">
            <Info className="w-4 h-4 text-amber-700 shrink-0" aria-hidden="true" />
            <span>{isEn ? 'Scientific & Ethical Notice' : 'تنبيه علمي وأخلاقي مهم'}</span>
          </div>
          {disclaimer.facial_expression_notice && (
            <p className="text-xs text-text-secondary leading-relaxed">
              {disclaimer.facial_expression_notice}
            </p>
          )}
          {disclaimer.audio_notice && (
            <p className="text-xs text-text-secondary leading-relaxed">
              {disclaimer.audio_notice}
            </p>
          )}
          {disclaimer.text_analysis_notice && (
            <p className="text-xs text-text-secondary leading-relaxed">
              {disclaimer.text_analysis_notice}
            </p>
          )}
          <div className="flex items-center gap-2 pt-1 text-xs text-teal-800 font-semibold">
            <Phone className="w-3.5 h-3.5 text-teal-700 shrink-0" aria-hidden="true" />
            <span>{t('multimodal.results.hotlineAdvice')}</span>
          </div>
        </div>
      )}

      {!hideReset && onReset && (
        <div className="flex justify-center pt-1">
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
      )}
    </div>
  );
}
