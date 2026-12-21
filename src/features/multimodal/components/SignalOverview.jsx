import { useCallback, useEffect, useRef, useState } from 'react';
import {
  Activity,
  BarChart3,
  BookOpen,
  Clock,
  Cpu,
  Database,
  FileText,
  Image as ImageIcon,
  RefreshCw,
  ScanFace,
  ShieldCheck,
  Volume2,
  WifiOff,
} from 'lucide-react';
import { Card } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { useTranslation } from '@/context/LanguageContext';
import { fetchSystemOverview, isAbortError } from '@/services/amalApi';
import { cn } from '@/lib/utils';

function formatNumber(value, locale) {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '—';
  return new Intl.NumberFormat(locale).format(value);
}

function formatPct(value, locale) {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '—';
  return `${new Intl.NumberFormat(locale, {
    minimumFractionDigits: 1,
    maximumFractionDigits: 1,
  }).format(value * 100)}%`;
}

function formatDurationMs(ms, locale, isEn) {
  if (typeof ms !== 'number' || !Number.isFinite(ms)) return '—';
  if (ms >= 1000) {
    const secs = new Intl.NumberFormat(locale, {
      minimumFractionDigits: 1,
      maximumFractionDigits: 1,
    }).format(ms / 1000);
    return isEn ? `${secs}s` : `${secs} ث`;
  }
  return `${new Intl.NumberFormat(locale).format(ms)} ms`;
}

function formatTemplate(template, vars) {
  if (typeof template !== 'string') return '';
  return Object.entries(vars).reduce(
    (acc, [key, val]) => acc.replaceAll(`{${key}}`, String(val ?? '—')),
    template
  );
}

/**
 * SignalOverview Component
 * Fetches and renders genuine live platform metrics from `GET /api/v1/system/overview`:
 * - Real SQLite analysis counts across modalities
 * - Real loaded ML service status & active inference device
 * - Real TF-IDF vocabulary & Radar KB counts
 * - Real measured mean media processing latency (ms)
 * - Real evaluated benchmarks from checked-in eval JSON files
 */
export function SignalOverview({ className }) {
  const { t, language } = useTranslation();
  const isEn = language === 'en';
  const locale = isEn ? 'en-US' : 'ar-EG';

  const [overview, setOverview] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(false);
  const abortControllerRef = useRef(null);

  const handleRefresh = useCallback(async () => {
    abortControllerRef.current?.abort();
    const controller = new AbortController();
    abortControllerRef.current = controller;

    setLoading(true);
    setError(false);
    try {
      const data = await fetchSystemOverview({ signal: controller.signal });
      if (abortControllerRef.current === controller) {
        setOverview(data);
        setError(false);
      }
    } catch (err) {
      if (!isAbortError(err) && abortControllerRef.current === controller) {
        setError(true);
      }
    } finally {
      if (abortControllerRef.current === controller) {
        setLoading(false);
      }
    }
  }, []);

  useEffect(() => {
    abortControllerRef.current?.abort();
    const controller = new AbortController();
    abortControllerRef.current = controller;

    fetchSystemOverview({ signal: controller.signal })
      .then((data) => {
        if (abortControllerRef.current === controller) {
          setOverview(data);
          setError(false);
          setLoading(false);
        }
      })
      .catch((err) => {
        if (!isAbortError(err) && abortControllerRef.current === controller) {
          setError(true);
          setLoading(false);
        }
      });

    return () => {
      controller.abort();
      if (abortControllerRef.current === controller) {
        abortControllerRef.current = null;
      }
    };
  }, []);

  const usage = overview?.usage || {};
  const byModality = usage.by_modality || {};
  const runtime = overview?.runtime || {};
  const benchmarks = overview?.benchmarks || {};
  const textBench = benchmarks.text_assessment || null;
  const imageBench = benchmarks.image_analysis || null;
  const videoAffect = benchmarks.video_affect || null;
  const voiceBench = benchmarks.voice_emotion || null;

  const latencySamples = Number(usage.media_latency_samples || 0);
  const meanLatencyMs = usage.mean_media_processing_ms;
  const hasLatency = latencySamples > 0 && typeof meanLatencyMs === 'number';

  const metrics = overview
    ? [
        {
          label: t('multimodal.overview.statTotalAnalyses'),
          value: formatNumber(usage.total_analyses ?? 0, locale),
          icon: Database,
          desc: formatTemplate(t('multimodal.overview.statTotalDesc'), {
            text: formatNumber(byModality.text ?? 0, locale),
            voice: formatNumber(byModality.voice ?? 0, locale),
            image: formatNumber(byModality.image ?? 0, locale),
            video: formatNumber(byModality.video ?? 0, locale),
          }),
          accent: 'text-teal-700 bg-teal-50 border-teal-200',
        },
        {
          label: t('multimodal.overview.statActiveModels'),
          value: `${formatNumber(runtime.models_loaded ?? 0, locale)} / ${formatNumber(runtime.models_total ?? 7, locale)}`,
          icon: Cpu,
          desc: formatTemplate(t('multimodal.overview.statActiveModelsDesc'), {
            device: String(runtime.device || 'cpu').toUpperCase(),
          }),
          accent: 'text-emerald-700 bg-emerald-50 border-emerald-200',
        },
        {
          label: t('multimodal.overview.statVocabAndKb'),
          value: formatTemplate(t('multimodal.overview.statVocabValue'), {
            vocab: formatNumber(benchmarks.text_vocab_terms, locale),
            kb: formatNumber(benchmarks.radar_evidence_items, locale),
          }),
          icon: BookOpen,
          desc: t('multimodal.overview.statVocabDesc'),
          accent: 'text-sky-700 bg-sky-50 border-sky-200',
        },
        {
          label: t('multimodal.overview.statLatency'),
          value: hasLatency
            ? formatDurationMs(meanLatencyMs, locale, isEn)
            : t('multimodal.overview.statLatencyNotMeasured'),
          icon: Clock,
          desc: hasLatency
            ? formatTemplate(t('multimodal.overview.statLatencyDesc'), {
                samples: formatNumber(latencySamples, locale),
              })
            : t('multimodal.overview.statLatencyNoSamplesDesc'),
          accent: 'text-amber-700 bg-amber-50 border-amber-200',
        },
      ]
    : [];

  return (
    <div className={cn('space-y-6', className)} data-testid="signal-overview">
      {/* Header Banner */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 p-4 rounded-[var(--radius-xl)] bg-surface-elevated/70 border border-surface-border">
        <div className="space-y-1">
          <div className="flex items-center gap-2">
            <Activity className="w-5 h-5 text-teal-600" aria-hidden="true" />
            <h3 className="text-base font-bold text-text-primary">
              {t('multimodal.overview.title')}
            </h3>
          </div>
          <p className="text-xs text-text-muted">
            {t('multimodal.overview.researchNote')}
          </p>
        </div>

        <div className="flex items-center gap-2 shrink-0 self-start sm:self-center">
          <Badge variant={error ? 'attention' : 'calm'} size="sm">
            {error ? (
              <WifiOff className="w-3.5 h-3.5" aria-hidden="true" />
            ) : (
              <ShieldCheck className="w-3.5 h-3.5" aria-hidden="true" />
            )}
            <span>
              {error ? t('multimodal.overview.offlineBadge') : t('multimodal.overview.badge')}
            </span>
          </Badge>

          <Button
            type="button"
            variant="secondary"
            size="sm"
            onClick={handleRefresh}
            disabled={loading}
            aria-label={t('multimodal.overview.refresh')}
          >
            <RefreshCw className={cn('w-3.5 h-3.5', loading && 'animate-spin')} aria-hidden="true" />
            <span>{t('multimodal.overview.refresh')}</span>
          </Button>
        </div>
      </div>

      {/* Loading State */}
      {loading && !overview && (
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4" aria-busy="true">
          {[0, 1, 2, 3].map((idx) => (
            <Card key={idx} variant="default" padding="sm" className="border border-surface-border animate-pulse space-y-3">
              <div className="h-4 w-28 rounded bg-surface-border" />
              <div className="h-7 w-20 rounded bg-surface-border" />
              <div className="h-3 w-full rounded bg-surface-border" />
            </Card>
          ))}
        </div>
      )}

      {/* Offline / Error State (never falls back to fake numbers) */}
      {!loading && error && !overview && (
        <Card variant="default" padding="md" className="border border-amber-500/30 bg-amber-500/5 space-y-1.5">
          <p className="text-sm font-bold text-text-primary">
            {t('multimodal.overview.unavailableTitle')}
          </p>
          <p className="text-xs text-text-secondary">
            {t('multimodal.overview.unavailableDesc')}
          </p>
        </Card>
      )}

      {/* Live Metric Cards Grid */}
      {metrics.length > 0 && (
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
          {metrics.map((m, idx) => {
            const Icon = m.icon;
            return (
              <Card
                key={idx}
                variant="default"
                padding="sm"
                className="flex flex-col justify-between border border-surface-border hover:border-teal-500/40 transition-colors"
              >
                <div className="flex items-center justify-between gap-2 mb-3">
                  <span className="text-xs font-semibold text-text-secondary leading-tight">
                    {m.label}
                  </span>
                  <div className={cn('w-8 h-8 rounded-lg flex items-center justify-center border shrink-0', m.accent)}>
                    <Icon className="w-4 h-4" aria-hidden="true" />
                  </div>
                </div>

                <div className="space-y-1">
                  <span className="text-2xl font-black text-text-primary tracking-tight block">
                    {m.value}
                  </span>
                  <p className="text-[11px] text-text-muted leading-relaxed">
                    {m.desc}
                  </p>
                </div>
              </Card>
            );
          })}
        </div>
      )}

      {/* Evaluated Model Benchmarks & Loaded Artifact Specs */}
      {(textBench || imageBench || videoAffect || voiceBench) && (
        <div className="space-y-3">
          <div className="flex items-center gap-2">
            <BarChart3 className="w-4 h-4 text-teal-600" aria-hidden="true" />
            <h4 className="text-sm font-bold text-text-primary">
              {t('multimodal.overview.benchmarksTitle')}
            </h4>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {textBench && (
              <Card variant="default" padding="md" className="border border-surface-border space-y-2.5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <FileText className="w-4 h-4 text-indigo-600" aria-hidden="true" />
                    <span className="text-xs font-bold text-text-primary">
                      {t('multimodal.overview.textModelTitle')}
                    </span>
                  </div>
                  <Badge variant="calm" size="sm">
                    {t('multimodal.overview.textModelBadge')}
                  </Badge>
                </div>
                <p className="text-sm font-bold text-text-primary">
                  {textBench.eval_report_available && typeof textBench.accuracy === 'number'
                    ? formatTemplate(t('multimodal.overview.textModelStatsWithAcc'), {
                        acc: formatPct(textBench.accuracy, locale),
                        f1: formatPct(textBench.macro_f1, locale),
                        samples: formatNumber(textBench.test_samples, locale),
                      })
                    : formatTemplate(t('multimodal.overview.textModelStats'), {
                        vocab: formatNumber(textBench.vocab_terms, locale),
                      })}
                </p>
                <p className="text-[11px] text-text-muted leading-relaxed">
                  {textBench.eval_report_available && typeof textBench.accuracy === 'number'
                    ? formatTemplate(t('multimodal.overview.textModelNoteWithAcc'), {
                        vocab: formatNumber(textBench.vocab_terms, locale),
                      })
                    : t('multimodal.overview.textModelNote')}
                </p>
              </Card>
            )}

            {imageBench && (
              <Card variant="default" padding="md" className="border border-surface-border space-y-2.5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <ImageIcon className="w-4 h-4 text-emerald-600" aria-hidden="true" />
                    <span className="text-xs font-bold text-text-primary">
                      {t('multimodal.overview.imageModelTitle')}
                    </span>
                  </div>
                  <Badge variant="neutral" size="sm">
                    {formatTemplate(t('multimodal.overview.imageModelBadge'), {
                      classes: formatNumber(imageBench.classes, locale),
                    })}
                  </Badge>
                </div>
                <p className="text-sm font-bold text-text-primary">
                  {typeof imageBench.accuracy === 'number'
                    ? formatTemplate(t('multimodal.overview.imageModelStatsWithAcc'), {
                        acc: formatPct(imageBench.accuracy, locale),
                        classes: formatNumber(imageBench.classes, locale),
                      })
                    : formatTemplate(t('multimodal.overview.imageModelStatsNoAcc'), {
                        classes: formatNumber(imageBench.classes, locale),
                      })}
                </p>
                <p className="text-[11px] text-text-muted leading-relaxed">
                  {formatTemplate(t('multimodal.overview.imageModelNote'), {
                    langs: Array.isArray(imageBench.ocr_languages)
                      ? imageBench.ocr_languages.join(' + ').toUpperCase()
                      : 'AR + EN',
                  })}
                </p>
              </Card>
            )}

            {videoAffect && (
              <Card variant="default" padding="md" className="border border-surface-border space-y-2.5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <ScanFace className="w-4 h-4 text-sky-600" aria-hidden="true" />
                    <span className="text-xs font-bold text-text-primary">
                      {t('multimodal.overview.videoAffectTitle')}
                    </span>
                  </div>
                  <Badge variant="neutral" size="sm">
                    {t('multimodal.overview.videoAffectBadge')}
                  </Badge>
                </div>
                <p className="text-sm font-bold text-text-primary">
                  {formatTemplate(t('multimodal.overview.videoAffectStats'), {
                    acc: formatPct(videoAffect.accuracy, locale),
                    f1: formatPct(videoAffect.macro_f1, locale),
                    clips: formatNumber(videoAffect.test_clips, locale),
                    classes: formatNumber(videoAffect.classes, locale),
                  })}
                </p>
                <p className="text-[11px] text-text-muted leading-relaxed">
                  {t('multimodal.overview.videoAffectNote')}
                </p>
              </Card>
            )}

            {voiceBench && (
              <Card variant="default" padding="md" className="border border-surface-border space-y-2.5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <Volume2 className="w-4 h-4 text-teal-600" aria-hidden="true" />
                    <span className="text-xs font-bold text-text-primary">
                      {t('multimodal.overview.voiceTitle')}
                    </span>
                  </div>
                  <Badge variant="neutral" size="sm">
                    {t('multimodal.overview.voiceBadge')}
                  </Badge>
                </div>
                <p className="text-sm font-bold text-text-primary">
                  {formatTemplate(t('multimodal.overview.voiceStats'), {
                    acc: formatPct(voiceBench.accuracy, locale),
                    f1: formatPct(voiceBench.macro_f1, locale),
                    rows: formatNumber(voiceBench.clean_rows, locale),
                  })}
                </p>
                <p className="text-[11px] text-text-muted leading-relaxed">
                  {t('multimodal.overview.voiceNote')}
                </p>
              </Card>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
