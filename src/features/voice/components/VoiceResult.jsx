import {
  CheckCircle2,
  AlertTriangle,
  AlertCircle,
  RotateCcw,
  Phone,
  Info,
  Activity,
  VolumeX,
  Clock,
  FlaskConical,
} from 'lucide-react';
import { Card } from '@/components/ui/Card';
import { Button } from '@/components/ui/Button';
import { AiGuidanceCard } from '@/components/feedback/AiGuidanceCard';
import { useTranslation } from '@/context/LanguageContext';
import { cn } from '@/lib/utils';

const CLASS_ORDER = ['calm', 'happy', 'anger_fear'];

const CLASS_STYLES = {
  calm: {
    bar: 'bg-teal-600',
    badge: 'bg-teal-500/15 text-teal-800 border-teal-500/30',
  },
  happy: {
    bar: 'bg-emerald-500',
    badge: 'bg-emerald-500/15 text-emerald-800 border-emerald-500/30',
  },
  anger_fear: {
    bar: 'bg-amber-600',
    badge: 'bg-amber-500/15 text-amber-900 border-amber-500/30',
  },
};

const FEATURE_META = [
  { key: 'f0_median_hz', unit: 'Hz', digits: 1 },
  { key: 'f0_std_semitones', unit: 'st', digits: 2 },
  { key: 'voiced_ratio', unit: '%', scale: 100, digits: 0 },
  { key: 'energy_db_mean', unit: 'dB', digits: 1 },
  { key: 'energy_cv', unit: '', digits: 2 },
  { key: 'pause_ratio', unit: '%', scale: 100, digits: 0 },
  { key: 'onset_rate_per_sec', unit: '/s', digits: 2 },
];

function formatPercent(value) {
  if (typeof value !== 'number' || !Number.isFinite(value)) return null;
  return `${Math.round(value * 100)}%`;
}

function formatFeatureValue(raw, meta) {
  if (typeof raw !== 'number' || !Number.isFinite(raw)) return null;
  const scaled = meta.scale ? raw * meta.scale : raw;
  const num = scaled.toFixed(meta.digits);
  return meta.unit ? `${num} ${meta.unit}` : num;
}

/**
 * VoiceResult Component
 * Renders actual backend Whisper Small voice emotion responses for:
 * ok | uncertain | silent | too_short | invalid.
 *
 * Never displays `stress_experimental` and never fabricates missing metrics.
 */
export function VoiceResult({
  result,
  onReset,
  hideReset = false,
  hideDisclaimer = false,
  hideGuidance = false,
  className,
}) {
  const { t } = useTranslation();

  if (!result || typeof result !== 'object') {
    return null;
  }

  const status = result.status || 'invalid';
  const isOk = status === 'ok';
  const isUncertain = status === 'uncertain';
  const isSilent = status === 'silent';
  const isTooShort = status === 'too_short';
  const isOutOfScope = status === 'out_of_scope';
  const isAbstained = status === 'abstained';
  const isUnusable = isSilent || isTooShort || isOutOfScope || isAbstained || status === 'invalid';

  const probabilities =
    (isOk || isUncertain) && result.probabilities && typeof result.probabilities === 'object'
      ? result.probabilities
      : null;

  const predictedLabel = (isOk || isUncertain) && result.label ? result.label : null;
  const confidencePct = isOk || isUncertain ? formatPercent(result.confidence) : null;
  const marginPct = isOk || isUncertain ? formatPercent(result.margin) : null;

  const qualityWarnings = Array.isArray(result.quality?.warnings) ? result.quality.warnings : [];
  const inputInfo = result.input_info || null;

  const availableFeatures =
    (isOk || isUncertain) && result.features && typeof result.features === 'object'
      ? FEATURE_META.filter(
          (meta) => typeof result.features[meta.key] === 'number' && Number.isFinite(result.features[meta.key])
        )
      : [];

  const getClassLabel = (key) => {
    const translated = t(`voice.results.classes.${key}`);
    return translated && translated !== `voice.results.classes.${key}` ? translated : key;
  };

  const getWarningLabel = (code) => {
    const key = `voice.results.warnings.${code}`;
    const translated = t(key);
    return translated && translated !== key ? translated : code;
  };

  const statusHeader = (() => {
    if (isOk) {
      return {
        icon: CheckCircle2,
        iconBox: 'bg-emerald-500/15 text-emerald-700',
        title: t('voice.results.statusOkTitle'),
        subtitle: t('voice.results.statusOkSubtitle'),
      };
    }
    if (isUncertain) {
      return {
        icon: AlertTriangle,
        iconBox: 'bg-amber-500/15 text-amber-700',
        title: t('voice.results.statusUncertainTitle'),
        subtitle: t('voice.results.statusUncertainSubtitle'),
      };
    }
    if (isSilent) {
      return {
        icon: VolumeX,
        iconBox: 'bg-rose-500/15 text-rose-700',
        title: t('voice.results.statusSilentTitle'),
        subtitle: t('voice.results.statusSilentSubtitle'),
      };
    }
    if (isTooShort) {
      return {
        icon: Clock,
        iconBox: 'bg-rose-500/15 text-rose-700',
        title: t('voice.results.statusTooShortTitle'),
        subtitle: t('voice.results.statusTooShortSubtitle'),
      };
    }
    if (isOutOfScope) {
      return {
        icon: AlertTriangle,
        iconBox: 'bg-amber-500/15 text-amber-700',
        title: t('voice.results.statusOutOfScopeTitle'),
        subtitle: t('voice.results.statusOutOfScopeSubtitle'),
      };
    }
    if (isAbstained) {
      return {
        icon: AlertTriangle,
        iconBox: 'bg-amber-500/15 text-amber-700',
        title: t('voice.results.statusAbstainedTitle'),
        subtitle: t('voice.results.statusAbstainedSubtitle'),
      };
    }
    return {
      icon: AlertCircle,
      iconBox: 'bg-rose-500/15 text-rose-700',
      title: t('voice.results.statusInvalidTitle'),
      subtitle: t('voice.results.statusInvalidSubtitle'),
    };
  })();

  const StatusIcon = statusHeader.icon;

  return (
    <div className={cn('space-y-6', className)} data-testid="voice-result" data-status={status}>
      {/* Primary Result Card */}
      <Card variant="default" padding="lg" className="border border-surface-border bg-surface-card space-y-5">
        {/* Status Header */}
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 border-b border-surface-border pb-4">
          <div className="flex items-start gap-3">
            <div className={cn('w-10 h-10 rounded-full flex items-center justify-center shrink-0', statusHeader.iconBox)}>
              <StatusIcon className="w-5 h-5" aria-hidden="true" />
            </div>
            <div className="space-y-0.5">
              <h2 className="text-base sm:text-lg font-bold text-text-primary">
                {statusHeader.title}
              </h2>
              <p className="text-xs text-text-muted leading-relaxed">
                {statusHeader.subtitle}
              </p>
            </div>
          </div>

          <span className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full bg-surface-elevated border border-surface-border text-[11px] font-semibold text-text-secondary self-start sm:self-center">
            <FlaskConical className="w-3.5 h-3.5 text-teal-600" aria-hidden="true" />
            <span>{t('voice.results.prototypeBadge')}</span>
          </span>
        </div>

        {/* Confident Prediction Summary */}
        {isOk && predictedLabel && (
          <div className="p-4 rounded-[var(--radius-xl)] bg-teal-500/10 border border-teal-500/25 space-y-3">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
              <div className="space-y-1">
                <span className="text-xs font-semibold text-teal-800 block">
                  {t('voice.results.predictedClass')}
                </span>
                <div className="flex flex-wrap items-center gap-2">
                  <span
                    className={cn(
                      'inline-flex items-center px-3 py-1 rounded-full border text-sm font-bold',
                      CLASS_STYLES[predictedLabel]?.badge || 'bg-teal-500/15 text-teal-800 border-teal-500/30'
                    )}
                  >
                    {getClassLabel(predictedLabel)}
                  </span>
                  <span dir="ltr" className="inline-block text-xs font-mono text-text-muted">
                    ({predictedLabel})
                  </span>
                </div>
              </div>

              {confidencePct && (
                <div className="flex items-center gap-4">
                  <div className="text-start sm:text-end">
                    <span className="text-[11px] text-text-muted block">
                      {t('voice.results.confidenceLabel')}
                    </span>
                    <span dir="ltr" className="inline-block text-2xl font-extrabold font-mono text-teal-800">
                      {confidencePct}
                    </span>
                  </div>
                  {marginPct && (
                    <div className="text-start sm:text-end border-s border-teal-500/20 ps-4">
                      <span className="text-[11px] text-text-muted block">
                        {t('voice.results.marginLabel')}
                      </span>
                      <span dir="ltr" className="inline-block text-sm font-bold font-mono text-text-primary">
                        {marginPct}
                      </span>
                    </div>
                  )}
                </div>
              )}
            </div>

            <p className="text-[11px] text-teal-900/80 border-t border-teal-500/15 pt-2 leading-relaxed">
              {t('voice.results.softmaxCaveat')}
            </p>
          </div>
        )}

        {/* Uncertain Banner */}
        {isUncertain && (
          <div
            role="status"
            className="p-4 rounded-[var(--radius-xl)] bg-amber-500/10 border border-amber-500/30 space-y-1.5"
          >
            <div className="flex items-center gap-2 text-amber-900 dark:text-amber-200 font-bold text-sm">
              <AlertTriangle className="w-4 h-4 text-amber-700 dark:text-amber-300 shrink-0" aria-hidden="true" />
              <span>{t('voice.results.uncertainBannerTitle')}</span>
            </div>
            <p className="text-xs text-amber-950/90 dark:text-amber-100/90 leading-relaxed">
              {t('voice.results.uncertainBannerBody')}
              {confidencePct ? (
                <>
                  {' ('}
                  {t('voice.results.confidenceLabel')}
                  {': '}
                  <span dir="ltr" className="inline-block font-mono font-semibold">
                    {confidencePct}
                  </span>
                  {')'}
                </>
              ) : (
                ''
              )}
            </p>
          </div>
        )}

        {/* Out-of-Scope / Abstained / Silent / Too Short / Invalid Notice */}
        {isUnusable && (
          <div
            role="alert"
            className={cn(
              'p-4 rounded-[var(--radius-xl)] border space-y-2',
              isOutOfScope || isAbstained
                ? 'bg-amber-500/10 border-amber-500/30'
                : 'bg-rose-500/10 border-rose-500/25'
            )}
          >
            <p
              className={cn(
                'text-sm font-semibold',
                isOutOfScope || isAbstained
                  ? 'text-amber-900 dark:text-amber-200'
                  : 'text-rose-800 dark:text-rose-200'
              )}
            >
              {t('voice.results.noPredictionMade')}
            </p>
            {(isOutOfScope || isAbstained) && (
              <p className="text-xs text-text-secondary leading-relaxed">
                {t('voice.results.outOfScopeGuidance')}
              </p>
            )}
            {result.speech_detection && (
              <p className="text-[11px] text-text-muted">
                {t('voice.results.speechCheckLabel')}{' '}
                <span className="font-semibold text-text-primary">
                  {result.speech_detection.is_speech
                    ? t('voice.results.speechDetected')
                    : t('voice.results.speechNotDetected')}
                </span>
              </p>
            )}
            {result.message && (
              <p dir="ltr" className="text-xs text-text-muted font-mono">
                {result.message}
              </p>
            )}
          </div>
        )}

        {/* Probability Distribution (shown for ok & uncertain only) */}
        {probabilities && (
          <div className="space-y-3">
            <div className="flex items-center justify-between">
              <h3 className="text-xs font-bold text-text-primary uppercase tracking-wide">
                {t('voice.results.probabilitiesTitle')}
              </h3>
              <span className="text-[11px] text-text-muted">
                {t('voice.results.probabilitiesNote')}
              </span>
            </div>

            <div className="space-y-2.5">
              {CLASS_ORDER.filter((cls) => typeof probabilities[cls] === 'number').map((cls) => {
                const value = probabilities[cls];
                const pct = Math.max(0, Math.min(100, Math.round(value * 100)));
                const isTop = isOk && cls === predictedLabel;
                return (
                  <div key={cls} className="space-y-1">
                    <div className="flex items-center justify-between text-xs">
                      <span className={cn('font-semibold', isTop ? 'text-text-primary' : 'text-text-secondary')}>
                        {getClassLabel(cls)}
                      </span>
                      <span dir="ltr" className="inline-block font-mono font-semibold text-text-primary">
                        {(value * 100).toFixed(1)}%
                      </span>
                    </div>
                    <div className="h-2.5 w-full rounded-full bg-surface-elevated border border-surface-border/60 overflow-hidden">
                      <div
                        className={cn(
                          'h-full rounded-full transition-all duration-300',
                          CLASS_STYLES[cls]?.bar || 'bg-teal-600',
                          isUncertain && 'opacity-75'
                        )}
                        style={{ width: `${pct}%` }}
                      />
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        )}

        {/* Audio Quality Warnings & Input Metadata */}
        {(qualityWarnings.length > 0 || inputInfo) && (
          <div className="pt-3 border-t border-surface-border space-y-3">
            {qualityWarnings.length > 0 && (
              <div className="p-3 rounded-lg bg-amber-500/10 border border-amber-500/25 space-y-1.5">
                <div className="flex items-center gap-1.5 text-xs font-bold text-amber-900 dark:text-amber-200">
                  <AlertTriangle className="w-3.5 h-3.5 text-amber-700 dark:text-amber-300 shrink-0" aria-hidden="true" />
                  <span>{t('voice.results.qualityWarningsTitle')}</span>
                </div>
                <ul className="list-disc list-inside text-xs text-amber-950/90 dark:text-amber-100/90 space-y-0.5">
                  {qualityWarnings.map((warning) => (
                    <li key={warning}>{getWarningLabel(warning)}</li>
                  ))}
                </ul>
              </div>
            )}

            {inputInfo && (
              <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[11px] text-text-muted font-mono">
                {typeof inputInfo.duration_sec === 'number' && (
                  <span>
                    {t('voice.duration')}{' '}
                    <span dir="ltr" className="inline-block">
                      {inputInfo.duration_sec.toFixed(1)}
                    </span>{' '}
                    {t('voice.seconds')}
                  </span>
                )}
                {typeof inputInfo.orig_sr === 'number' && (
                  <span dir="ltr" className="inline-block">
                    {inputInfo.orig_sr} Hz
                  </span>
                )}
                {typeof inputInfo.channels === 'number' && (
                  <span dir="ltr" className="inline-block">
                    {inputInfo.channels === 1 ? 'Mono' : `${inputInfo.channels} ch`}
                  </span>
                )}
                {typeof result.quality?.rms_db === 'number' && (
                  <span dir="ltr" className="inline-block">
                    RMS {result.quality.rms_db.toFixed(1)} dBFS
                  </span>
                )}
              </div>
            )}
          </div>
        )}

        {/* Informational Acoustic Descriptors (optional) */}
        {availableFeatures.length > 0 && (
          <div className="pt-3 border-t border-surface-border space-y-3">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-1.5">
                <Activity className="w-4 h-4 text-teal-600" aria-hidden="true" />
                <h3 className="text-xs font-bold text-text-primary">
                  {t('voice.results.acousticDescriptorsTitle')}
                </h3>
              </div>
              <span className="text-[11px] text-text-muted">
                {t('voice.results.informationalOnly')}
              </span>
            </div>

            <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 gap-2.5">
              {availableFeatures.map((meta) => {
                const formatted = formatFeatureValue(result.features[meta.key], meta);
                return (
                  <div
                    key={meta.key}
                    className="p-2.5 rounded-lg border border-surface-border bg-surface-elevated/50 space-y-0.5"
                  >
                    <span className="text-[11px] text-text-muted block">
                      {t(`voice.results.descriptors.${meta.key}`)}
                    </span>
                    <span dir="ltr" className="inline-block text-xs font-bold font-mono text-text-primary">
                      {formatted}
                    </span>
                  </div>
                );
              })}
            </div>
          </div>
        )}
      </Card>

      {/* AI-Enhanced Vocal Insight & Guidance (optional) */}
      {!hideGuidance && result.guidance && (
        <AiGuidanceCard
          guidance={result.guidance}
          aiEnhanced={Boolean(result.ai_enhanced)}
          titleAr="التفسير والإرشاد الصوتي الداعم"
          titleEn="Supportive Vocal Insight & Guidance"
        />
      )}

      {/* Mandatory Research Prototype & Ethical Disclaimer */}
      {!hideDisclaimer && (
        <div className="p-4 rounded-[var(--radius-xl)] bg-amber-500/10 border border-amber-500/30 space-y-2">
          <div className="flex items-center gap-2 text-amber-900 dark:text-amber-200 font-bold text-xs">
            <Info className="w-4 h-4 text-amber-700 dark:text-amber-300 shrink-0" aria-hidden="true" />
            <span>{t('voice.results.researchDisclaimerTitle')}</span>
          </div>
          <p className="text-xs text-text-secondary leading-relaxed">
            {t('voice.results.researchDisclaimerBody')}
          </p>
          <div className="flex items-center gap-2 pt-1 text-xs text-teal-800 font-semibold">
            <Phone className="w-3.5 h-3.5 text-teal-700 shrink-0" aria-hidden="true" />
            <span>{t('voice.results.hotlineAdvice')}</span>
          </div>
        </div>
      )}

      {/* Retry / Analyze Another Action */}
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
            <span>{t('voice.results.tryAnother')}</span>
          </Button>
        </div>
      )}
    </div>
  );
}
