import { useState, useRef, useEffect, useCallback } from 'react';
import {
  UploadCloud,
  Video,
  X,
  RefreshCw,
  AlertCircle,
  CheckCircle2,
  Film,
  Clock,
  Camera,
  Square,
  Loader2,
} from 'lucide-react';
import { Button } from '@/components/ui/Button';
import { useTranslation } from '@/context/LanguageContext';
import { cn } from '@/lib/utils';
import {
  VIDEO_ACCEPT_ATTR,
  formatVideoDuration,
  formatVideoFileSize,
  validateUploadedVideoFile,
} from '../utils/videoValidation';

const MAX_RECORD_SECONDS = 60;

/**
 * VideoUploader Component
 * Provides drag-and-drop & file selection AND quick live camera video recording
 * with client-side preview, size/type validation, duration display, memory cleanup,
 * and remove/replace controls.
 */
export function VideoUploader({
  file,
  previewUrl,
  duration = 0,
  onChange,
  disabled = false,
  className,
}) {
  const { t } = useTranslation();
  const fileInputRef = useRef(null);
  const liveVideoRef = useRef(null);
  const streamRef = useRef(null);
  const recorderRef = useRef(null);
  const chunksRef = useRef([]);
  const timerRef = useRef(null);
  const startTsRef = useRef(0);
  const isMountedRef = useRef(true);

  const [mode, setMode] = useState('upload'); // 'upload' | 'camera'
  const [recState, setRecState] = useState('idle'); // 'idle' | 'starting' | 'ready' | 'recording'
  const [elapsedSec, setElapsedSec] = useState(0);
  const [isDragging, setIsDragging] = useState(false);
  const [errorMessage, setErrorMessage] = useState(null);

  const clearTimer = useCallback(() => {
    if (timerRef.current) {
      clearInterval(timerRef.current);
      timerRef.current = null;
    }
  }, []);

  const stopCameraResources = useCallback(() => {
    clearTimer();
    if (recorderRef.current && recorderRef.current.state !== 'inactive') {
      try {
        recorderRef.current.stop();
      } catch {
        // ignore
      }
    }
    recorderRef.current = null;
    if (streamRef.current) {
      streamRef.current.getTracks().forEach((track) => track.stop());
      streamRef.current = null;
    }
    if (liveVideoRef.current) {
      liveVideoRef.current.srcObject = null;
    }
    if (isMountedRef.current) {
      setRecState('idle');
      setElapsedSec(0);
    }
  }, [clearTimer]);

  const mapCameraError = useCallback(
    (err) => {
      const name = err?.name || '';
      if (name === 'NotAllowedError' || name === 'PermissionDeniedError') {
        return t('multimodal.camera.errors.permissionDenied');
      }
      if (name === 'NotFoundError' || name === 'DevicesNotFoundError') {
        return t('multimodal.camera.errors.notFound');
      }
      if (name === 'NotReadableError' || name === 'TrackStartError') {
        return t('multimodal.camera.errors.inUse');
      }
      return t('multimodal.camera.errors.unsupported');
    },
    [t]
  );

  const openCameraPreview = useCallback(async () => {
    if (disabled) return;
    setErrorMessage(null);
    if (
      !navigator.mediaDevices ||
      !navigator.mediaDevices.getUserMedia ||
      typeof window.MediaRecorder === 'undefined'
    ) {
      setErrorMessage(t('multimodal.camera.errors.unsupported'));
      return;
    }

    stopCameraResources();
    setMode('camera');
    setRecState('starting');

    try {
      let stream;
      try {
        stream = await navigator.mediaDevices.getUserMedia({
          video: { facingMode: 'user', width: { ideal: 1280 }, height: { ideal: 720 } },
          audio: true,
        });
      } catch {
        // Fallback to video-only if no microphone is available
        stream = await navigator.mediaDevices.getUserMedia({
          video: { facingMode: 'user', width: { ideal: 1280 }, height: { ideal: 720 } },
          audio: false,
        });
      }

      if (!isMountedRef.current) {
        stream.getTracks().forEach((track) => track.stop());
        return;
      }

      streamRef.current = stream;
      setRecState('ready');
    } catch (err) {
      if (!isMountedRef.current) return;
      setRecState('idle');
      setMode('upload');
      setErrorMessage(mapCameraError(err));
    }
  }, [disabled, mapCameraError, stopCameraResources, t]);

  useEffect(() => {
    const videoEl = liveVideoRef.current;
    if ((recState === 'ready' || recState === 'recording') && videoEl && streamRef.current) {
      videoEl.srcObject = streamRef.current;
      videoEl.play().catch(() => {});
    }
  }, [recState]);

  useEffect(() => {
    isMountedRef.current = true;
    return () => {
      isMountedRef.current = false;
      clearTimer();
      if (streamRef.current) {
        streamRef.current.getTracks().forEach((track) => track.stop());
        streamRef.current = null;
      }
    };
  }, [clearTimer]);

  const stopRecording = useCallback(() => {
    clearTimer();
    if (recorderRef.current && recorderRef.current.state !== 'inactive') {
      try {
        recorderRef.current.stop();
      } catch {
        // ignore
      }
    }
  }, [clearTimer]);

  const startRecording = () => {
    if (!streamRef.current || recState !== 'ready') return;
    setErrorMessage(null);

    let options = {};
    if (MediaRecorder.isTypeSupported('video/webm;codecs=vp8,opus')) {
      options = { mimeType: 'video/webm;codecs=vp8,opus' };
    } else if (MediaRecorder.isTypeSupported('video/webm')) {
      options = { mimeType: 'video/webm' };
    } else if (MediaRecorder.isTypeSupported('video/mp4')) {
      options = { mimeType: 'video/mp4' };
    }

    try {
      const recorder = new MediaRecorder(streamRef.current, options);
      recorderRef.current = recorder;
      chunksRef.current = [];
      startTsRef.current = Date.now();
      setElapsedSec(0);
      setRecState('recording');

      recorder.ondataavailable = (e) => {
        if (e.data && e.data.size > 0) {
          chunksRef.current.push(e.data);
        }
      };

      recorder.onstop = () => {
        clearTimer();
        const mimeType = recorder.mimeType || options.mimeType || 'video/webm';
        const isMp4 = mimeType.includes('mp4');
        const ext = isMp4 ? 'mp4' : 'webm';
        const blob = new Blob(chunksRef.current, { type: isMp4 ? 'video/mp4' : 'video/webm' });
        const finalDur = Math.max(1, Math.round((Date.now() - startTsRef.current) / 1000));

        if (streamRef.current) {
          streamRef.current.getTracks().forEach((track) => track.stop());
          streamRef.current = null;
        }
        if (!isMountedRef.current) return;

        if (blob.size <= 0) {
          setRecState('idle');
          setErrorMessage(t('multimodal.camera.errors.captureFailed'));
          return;
        }

        const recordedFile = new File([blob], `camera-video-${Date.now()}.${ext}`, {
          type: isMp4 ? 'video/mp4' : 'video/webm',
        });

        if (previewUrl && previewUrl.startsWith('blob:')) {
          URL.revokeObjectURL(previewUrl);
        }

        const newUrl = URL.createObjectURL(recordedFile);
        setRecState('idle');
        setMode('upload');
        onChange(recordedFile, newUrl, finalDur);
      };

      recorder.start(250);
      timerRef.current = setInterval(() => {
        const secs = Math.floor((Date.now() - startTsRef.current) / 1000);
        if (isMountedRef.current) {
          setElapsedSec(secs);
        }
        if (secs >= MAX_RECORD_SECONDS) {
          stopRecording();
        }
      }, 300);
    } catch {
      setErrorMessage(t('multimodal.camera.errors.captureFailed'));
      stopCameraResources();
    }
  };

  const handleFileProcess = useCallback(
    (selectedFile) => {
      if (disabled || !selectedFile) return;
      setErrorMessage(null);

      const validation = validateUploadedVideoFile(selectedFile);
      if (!validation.valid) {
        if (validation.errorCode === 'FILE_TOO_LARGE') {
          setErrorMessage(t('multimodal.videoSizeError'));
        } else if (validation.errorCode === 'UNSUPPORTED_TYPE') {
          setErrorMessage(t('multimodal.videoTypeError'));
        } else {
          setErrorMessage(t('multimodal.videoInvalidError'));
        }
        return;
      }

      if (previewUrl && previewUrl.startsWith('blob:')) {
        URL.revokeObjectURL(previewUrl);
      }

      stopCameraResources();
      const newUrl = URL.createObjectURL(selectedFile);
      onChange(selectedFile, newUrl, 0);
    },
    [disabled, onChange, previewUrl, stopCameraResources, t]
  );

  const handleDrop = (e) => {
    e.preventDefault();
    setIsDragging(false);
    if (disabled) return;
    if (e.dataTransfer.files && e.dataTransfer.files.length > 0) {
      handleFileProcess(e.dataTransfer.files[0]);
    }
  };

  const handleDragOver = (e) => {
    e.preventDefault();
    if (!disabled) setIsDragging(true);
  };

  const handleDragLeave = (e) => {
    e.preventDefault();
    setIsDragging(false);
  };

  const handleRemove = (e) => {
    e.stopPropagation();
    if (disabled) return;
    if (previewUrl && previewUrl.startsWith('blob:')) {
      URL.revokeObjectURL(previewUrl);
    }
    stopCameraResources();
    onChange(null, null, 0);
    setErrorMessage(null);
    if (fileInputRef.current) {
      fileInputRef.current.value = '';
    }
  };

  const handleBrowseClick = () => {
    if (disabled) return;
    fileInputRef.current?.click();
  };

  useEffect(() => {
    return () => {
      if (previewUrl && previewUrl.startsWith('blob:')) {
        URL.revokeObjectURL(previewUrl);
      }
    };
  }, [previewUrl]);

  return (
    <div className={cn('flex flex-col gap-3', className)}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <label className="text-sm font-semibold text-text-primary flex items-center gap-1.5">
          <Video className="w-4 h-4 text-teal-600" aria-hidden="true" />
          <span>{t('multimodal.videoLabel')}</span>
          {file && (
            <span className="inline-flex items-center gap-2 text-xs text-text-muted font-normal ms-1">
              {duration > 0 && (
                <span dir="ltr" className="inline-flex items-center gap-1 font-mono">
                  <Clock className="w-3 h-3" aria-hidden="true" />
                  {formatVideoDuration(duration)}
                </span>
              )}
              <span dir="ltr" className="font-mono">
                ({formatVideoFileSize(file.size)})
              </span>
            </span>
          )}
        </label>

        {!previewUrl && (
          <div className="inline-flex items-center gap-1 p-1 rounded-lg bg-surface-elevated border border-surface-border">
            <button
              type="button"
              disabled={disabled || recState === 'recording'}
              onClick={() => {
                stopCameraResources();
                setMode('upload');
              }}
              className={cn(
                'flex items-center gap-1.5 px-2.5 py-1 text-xs font-semibold rounded-md transition-all cursor-pointer disabled:opacity-50',
                mode === 'upload'
                  ? 'bg-surface-card text-teal-700 shadow-xs border border-surface-border'
                  : 'text-text-muted hover:text-text-primary'
              )}
            >
              <UploadCloud className="w-3.5 h-3.5" aria-hidden="true" />
              <span>{t('multimodal.camera.uploadVideoMode')}</span>
            </button>
            <button
              type="button"
              disabled={disabled || recState === 'recording'}
              onClick={openCameraPreview}
              className={cn(
                'flex items-center gap-1.5 px-2.5 py-1 text-xs font-semibold rounded-md transition-all cursor-pointer disabled:opacity-50',
                mode === 'camera'
                  ? 'bg-surface-card text-teal-700 shadow-xs border border-surface-border'
                  : 'text-text-muted hover:text-text-primary'
              )}
            >
              <Camera className="w-3.5 h-3.5" aria-hidden="true" />
              <span>{t('multimodal.camera.recordVideoMode')}</span>
            </button>
          </div>
        )}
      </div>

      <input
        ref={fileInputRef}
        type="file"
        accept={VIDEO_ACCEPT_ATTR}
        className="hidden"
        disabled={disabled}
        onChange={(e) => {
          if (e.target.files && e.target.files.length > 0) {
            handleFileProcess(e.target.files[0]);
          }
          if (fileInputRef.current) {
            fileInputRef.current.value = '';
          }
        }}
        aria-label={t('multimodal.videoLabel')}
      />

      {previewUrl ? (
        <div className="relative rounded-[var(--radius-xl)] border border-surface-border overflow-hidden bg-slate-900/5 shadow-sm">
          <div className="bg-black/90 flex items-center justify-center overflow-hidden">
            <video
              src={previewUrl}
              controls
              preload="metadata"
              onLoadedMetadata={(e) => {
                const loadedDur = e.currentTarget.duration;
                if (file && Number.isFinite(loadedDur) && loadedDur > 0 && duration === 0) {
                  onChange(file, previewUrl, loadedDur);
                }
              }}
              className="w-full max-h-64 object-contain"
            />
          </div>

          <div className="p-3 bg-surface-card border-t border-surface-border flex flex-wrap items-center justify-between gap-2 text-xs">
            <div className="flex items-center gap-2 overflow-hidden text-text-secondary">
              <CheckCircle2 className="w-4 h-4 text-emerald-600 shrink-0" aria-hidden="true" />
              <span className="truncate font-medium">{file?.name || t('multimodal.videoUploaded')}</span>
            </div>

            <div className="flex items-center gap-2 shrink-0">
              <Button
                type="button"
                variant="ghost"
                size="sm"
                disabled={disabled}
                onClick={handleBrowseClick}
                className="h-8 px-2.5 text-xs text-text-secondary hover:text-teal-700 flex items-center gap-1.5"
                title={t('multimodal.replaceVideo')}
              >
                <RefreshCw className="w-3.5 h-3.5" aria-hidden="true" />
                <span>{t('multimodal.replaceVideo')}</span>
              </Button>

              <Button
                type="button"
                variant="ghost"
                size="sm"
                disabled={disabled}
                onClick={handleRemove}
                className="h-8 px-2.5 text-xs text-rose-600 hover:text-rose-700 hover:bg-rose-50 flex items-center gap-1.5"
                title={t('multimodal.removeVideo')}
              >
                <X className="w-3.5 h-3.5" aria-hidden="true" />
                <span>{t('multimodal.removeVideo')}</span>
              </Button>
            </div>
          </div>
        </div>
      ) : mode === 'camera' ? (
        <div className="rounded-[var(--radius-xl)] border border-teal-500/40 overflow-hidden bg-slate-950 shadow-sm">
          <div className="relative flex items-center justify-center bg-black min-h-[240px] max-h-72 overflow-hidden">
            {recState === 'starting' && (
              <div className="flex flex-col items-center gap-2 text-white/90 py-12">
                <Loader2 className="w-6 h-6 animate-spin text-teal-300" aria-hidden="true" />
                <span className="text-xs font-medium">{t('multimodal.camera.starting')}</span>
              </div>
            )}
            <video
              ref={liveVideoRef}
              autoPlay
              playsInline
              muted
              className={cn(
                'w-full max-h-72 object-contain',
                recState !== 'ready' && recState !== 'recording' && 'hidden'
              )}
            />
            {(recState === 'ready' || recState === 'recording') && (
              <div className="absolute top-3 start-3 inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-black/65 backdrop-blur-sm text-[11px] font-bold text-white border border-white/15">
                <span
                  className={cn(
                    'w-2 h-2 rounded-full',
                    recState === 'recording' ? 'bg-rose-500 animate-pulse' : 'bg-emerald-400'
                  )}
                  aria-hidden="true"
                />
                <span>
                  {recState === 'recording'
                    ? `${t('multimodal.camera.recordingVideo')} (${formatVideoDuration(elapsedSec)})`
                    : t('multimodal.camera.liveBadge')}
                </span>
              </div>
            )}
          </div>

          <div className="p-3 bg-surface-card border-t border-surface-border flex flex-wrap items-center justify-between gap-2">
            <Button
              type="button"
              variant="ghost"
              size="sm"
              disabled={recState === 'recording'}
              onClick={() => {
                stopCameraResources();
                setMode('upload');
              }}
              className="h-9 px-3 text-xs text-rose-600 hover:text-rose-700 hover:bg-rose-50 flex items-center gap-1.5"
            >
              <X className="w-4 h-4" aria-hidden="true" />
              <span>{t('multimodal.camera.closeCamera')}</span>
            </Button>

            {recState === 'recording' ? (
              <Button
                type="button"
                variant="primary"
                size="sm"
                onClick={stopRecording}
                className="h-9 px-4 text-xs font-bold bg-rose-600 hover:bg-rose-700 flex items-center gap-2"
              >
                <Square className="w-3.5 h-3.5 fill-current" aria-hidden="true" />
                <span>{t('multimodal.camera.stopVideoRecord')}</span>
              </Button>
            ) : (
              <Button
                type="button"
                variant="primary"
                size="sm"
                disabled={recState !== 'ready'}
                onClick={startRecording}
                className="h-9 px-4 text-xs font-bold flex items-center gap-2"
              >
                <Camera className="w-4 h-4" aria-hidden="true" />
                <span>{t('multimodal.camera.startVideoRecord')}</span>
              </Button>
            )}
          </div>
        </div>
      ) : (
        <div
          onDrop={handleDrop}
          onDragOver={handleDragOver}
          onDragLeave={handleDragLeave}
          onClick={handleBrowseClick}
          role="button"
          tabIndex={disabled ? -1 : 0}
          aria-disabled={disabled}
          onKeyDown={(e) => {
            if (!disabled && (e.key === 'Enter' || e.key === ' ')) {
              e.preventDefault();
              handleBrowseClick();
            }
          }}
          className={cn(
            'flex flex-col items-center justify-center p-6 rounded-[var(--radius-xl)] border-2 border-dashed transition-all duration-200 text-center select-none',
            disabled
              ? 'opacity-50 cursor-not-allowed border-surface-border bg-surface-elevated/40'
              : isDragging
              ? 'border-teal-500 bg-teal-500/10 scale-[1.01] cursor-pointer'
              : 'border-surface-border bg-surface-card/60 hover:bg-surface-card hover:border-teal-500/40 cursor-pointer',
            errorMessage ? 'border-rose-400 bg-rose-50/50' : ''
          )}
        >
          <div className="w-12 h-12 rounded-full bg-teal-50 flex items-center justify-center text-teal-700 mb-3 shadow-sm">
            <UploadCloud className="w-6 h-6" aria-hidden="true" />
          </div>
          <p className="text-sm font-medium text-text-primary">
            {t('multimodal.videoDropzoneText')}
          </p>
          <p className="text-xs text-text-muted mt-1">
            {t('multimodal.videoDropzoneHint')}
          </p>
          <div className="mt-3 flex flex-wrap items-center justify-center gap-2">
            <span className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full bg-surface-elevated border border-surface-border text-[11px] text-text-muted">
              <Film className="w-3 h-3 text-teal-600" aria-hidden="true" />
              <span>{t('multimodal.videoDropzoneFormats')}</span>
            </span>
          </div>
          <div className="mt-4 pt-3 border-t border-surface-border/60 w-full flex justify-center">
            <Button
              type="button"
              variant="secondary"
              size="sm"
              disabled={disabled}
              onClick={(e) => {
                e.stopPropagation();
                openCameraPreview();
              }}
              className="flex items-center gap-2 text-xs font-semibold"
            >
              <Camera className="w-4 h-4 text-teal-700" aria-hidden="true" />
              <span>{t('multimodal.camera.recordVideoMode')}</span>
            </Button>
          </div>
        </div>
      )}

      {errorMessage && (
        <div className="flex items-center gap-1.5 text-xs text-rose-600 mt-1 font-medium" role="alert">
          <AlertCircle className="w-4 h-4 shrink-0" aria-hidden="true" />
          <span>{errorMessage}</span>
        </div>
      )}
    </div>
  );
}
