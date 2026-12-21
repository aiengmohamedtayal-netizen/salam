import { useState, useRef, useEffect, useCallback } from 'react';
import {
  UploadCloud,
  Image as ImageIcon,
  X,
  RefreshCw,
  AlertCircle,
  CheckCircle2,
  Camera,
  SwitchCamera,
  Loader2,
} from 'lucide-react';
import { Button } from '@/components/ui/Button';
import { useTranslation } from '@/context/LanguageContext';
import { cn } from '@/lib/utils';

const MAX_FILE_SIZE_BYTES = 10 * 1024 * 1024; // 10 MB
const ACCEPTED_TYPES = ['image/png', 'image/jpeg', 'image/jpg', 'image/webp'];

/**
 * ImageUploader Component
 * Provides drag-and-drop & file selection AND quick live camera capture
 * with client-side preview, size/type validation, stream & memory cleanup,
 * and remove/replace controls.
 */
export function ImageUploader({ file, previewUrl, onChange, className }) {
  const { t } = useTranslation();
  const fileInputRef = useRef(null);
  const videoRef = useRef(null);
  const streamRef = useRef(null);
  const isMountedRef = useRef(true);

  const [mode, setMode] = useState('upload'); // 'upload' | 'camera'
  const [cameraStatus, setCameraStatus] = useState('idle'); // 'idle' | 'starting' | 'active'
  const [facingMode, setFacingMode] = useState('user');
  const [isDragging, setIsDragging] = useState(false);
  const [errorMessage, setErrorMessage] = useState(null);

  const formatFileSize = (bytes) => {
    if (!bytes || bytes === 0) return '0 B';
    const k = 1024;
    const sizes = ['B', 'KB', 'MB'];
    const i = Math.floor(Math.log(bytes) / Math.log(k));
    return `${parseFloat((bytes / Math.pow(k, i)).toFixed(1))} ${sizes[i]}`;
  };

  const stopCameraStream = useCallback(() => {
    if (streamRef.current) {
      streamRef.current.getTracks().forEach((track) => track.stop());
      streamRef.current = null;
    }
    if (videoRef.current) {
      videoRef.current.srcObject = null;
    }
    if (isMountedRef.current) {
      setCameraStatus('idle');
    }
  }, []);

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

  const startCamera = useCallback(
    async (requestedFacing = facingMode) => {
      setErrorMessage(null);
      if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
        setErrorMessage(t('multimodal.camera.errors.unsupported'));
        return;
      }

      stopCameraStream();
      setMode('camera');
      setCameraStatus('starting');

      try {
        const stream = await navigator.mediaDevices.getUserMedia({
          video: {
            facingMode: requestedFacing,
            width: { ideal: 1280 },
            height: { ideal: 720 },
          },
          audio: false,
        });

        if (!isMountedRef.current) {
          stream.getTracks().forEach((track) => track.stop());
          return;
        }

        streamRef.current = stream;
        setCameraStatus('active');
      } catch (err) {
        if (!isMountedRef.current) return;
        setCameraStatus('idle');
        setMode('upload');
        setErrorMessage(mapCameraError(err));
      }
    },
    [facingMode, mapCameraError, stopCameraStream, t]
  );

  // Attach active MediaStream to <video> element once rendered
  useEffect(() => {
    const videoEl = videoRef.current;
    if (cameraStatus === 'active' && videoEl && streamRef.current) {
      videoEl.srcObject = streamRef.current;
      videoEl.play().catch(() => {});
    }
  }, [cameraStatus]);

  useEffect(() => {
    isMountedRef.current = true;
    return () => {
      isMountedRef.current = false;
      if (streamRef.current) {
        streamRef.current.getTracks().forEach((track) => track.stop());
        streamRef.current = null;
      }
    };
  }, []);

  const handleCapturePhoto = () => {
    const videoEl = videoRef.current;
    if (!videoEl || videoEl.readyState < 2 || !videoEl.videoWidth || !videoEl.videoHeight) {
      setErrorMessage(t('multimodal.camera.errors.captureFailed'));
      return;
    }

    const canvas = document.createElement('canvas');
    canvas.width = videoEl.videoWidth;
    canvas.height = videoEl.videoHeight;
    const ctx = canvas.getContext('2d');
    if (!ctx) {
      setErrorMessage(t('multimodal.camera.errors.captureFailed'));
      return;
    }

    ctx.drawImage(videoEl, 0, 0, canvas.width, canvas.height);
    canvas.toBlob(
      (blob) => {
        if (!blob) {
          setErrorMessage(t('multimodal.camera.errors.captureFailed'));
          return;
        }
        const capturedFile = new File([blob], `camera-capture-${Date.now()}.jpg`, {
          type: 'image/jpeg',
        });

        if (previewUrl && previewUrl.startsWith('blob:')) {
          URL.revokeObjectURL(previewUrl);
        }

        const newUrl = URL.createObjectURL(capturedFile);
        stopCameraStream();
        onChange(capturedFile, newUrl);
      },
      'image/jpeg',
      0.92
    );
  };

  const handleSwitchCamera = () => {
    const nextFacing = facingMode === 'user' ? 'environment' : 'user';
    setFacingMode(nextFacing);
    startCamera(nextFacing);
  };

  const handleFileProcess = useCallback(
    (selectedFile) => {
      setErrorMessage(null);
      if (!selectedFile) return;

      if (!ACCEPTED_TYPES.includes(selectedFile.type)) {
        setErrorMessage(t('multimodal.typeError'));
        return;
      }

      if (selectedFile.size > MAX_FILE_SIZE_BYTES) {
        setErrorMessage(t('multimodal.sizeError'));
        return;
      }

      if (previewUrl && previewUrl.startsWith('blob:')) {
        URL.revokeObjectURL(previewUrl);
      }

      stopCameraStream();
      const newUrl = URL.createObjectURL(selectedFile);
      onChange(selectedFile, newUrl);
    },
    [previewUrl, onChange, stopCameraStream, t]
  );

  const handleDrop = (e) => {
    e.preventDefault();
    setIsDragging(false);
    if (e.dataTransfer.files && e.dataTransfer.files.length > 0) {
      handleFileProcess(e.dataTransfer.files[0]);
    }
  };

  const handleDragOver = (e) => {
    e.preventDefault();
    setIsDragging(true);
  };

  const handleDragLeave = (e) => {
    e.preventDefault();
    setIsDragging(false);
  };

  const handleRemove = (e) => {
    e.stopPropagation();
    if (previewUrl && previewUrl.startsWith('blob:')) {
      URL.revokeObjectURL(previewUrl);
    }
    stopCameraStream();
    onChange(null, null);
    setErrorMessage(null);
    if (fileInputRef.current) {
      fileInputRef.current.value = '';
    }
  };

  const handleBrowseClick = () => {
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
      {/* Header Row with Quick Mode Toggle */}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <label className="text-sm font-semibold text-text-primary flex items-center gap-1.5">
          <ImageIcon className="w-4 h-4 text-teal-600" aria-hidden="true" />
          <span>{t('multimodal.imageLabel')}</span>
          {file && (
            <span className="text-xs text-text-muted font-normal ms-1">
              ({formatFileSize(file.size)})
            </span>
          )}
        </label>

        {!previewUrl && (
          <div className="inline-flex items-center gap-1 p-1 rounded-lg bg-surface-elevated border border-surface-border">
            <button
              type="button"
              onClick={() => {
                stopCameraStream();
                setMode('upload');
              }}
              className={cn(
                'flex items-center gap-1.5 px-2.5 py-1 text-xs font-semibold rounded-md transition-all cursor-pointer',
                mode === 'upload'
                  ? 'bg-surface-card text-teal-700 shadow-xs border border-surface-border'
                  : 'text-text-muted hover:text-text-primary'
              )}
            >
              <UploadCloud className="w-3.5 h-3.5" aria-hidden="true" />
              <span>{t('multimodal.camera.uploadMode')}</span>
            </button>
            <button
              type="button"
              onClick={() => startCamera(facingMode)}
              className={cn(
                'flex items-center gap-1.5 px-2.5 py-1 text-xs font-semibold rounded-md transition-all cursor-pointer',
                mode === 'camera'
                  ? 'bg-surface-card text-teal-700 shadow-xs border border-surface-border'
                  : 'text-text-muted hover:text-text-primary'
              )}
            >
              <Camera className="w-3.5 h-3.5" aria-hidden="true" />
              <span>{t('multimodal.camera.liveMode')}</span>
            </button>
          </div>
        )}
      </div>

      {/* Hidden file input */}
      <input
        ref={fileInputRef}
        type="file"
        accept="image/png,image/jpeg,image/jpg,image/webp"
        className="hidden"
        onChange={(e) => {
          if (e.target.files && e.target.files.length > 0) {
            handleFileProcess(e.target.files[0]);
          }
        }}
        aria-label={t('multimodal.imageLabel')}
      />

      {/* Preview State (Uploaded or Captured Photo) */}
      {previewUrl ? (
        <div className="relative rounded-[var(--radius-xl)] border border-surface-border overflow-hidden bg-slate-900/5 group shadow-sm">
          <div className="max-h-64 flex items-center justify-center bg-black/10 overflow-hidden">
            <img
              src={previewUrl}
              alt="Uploaded post media preview"
              className="w-full h-auto max-h-64 object-contain rounded-t-[calc(var(--radius-xl)-1px)] transition-transform duration-300 group-hover:scale-[1.01]"
            />
          </div>

          <div className="p-3 bg-surface-card border-t border-surface-border flex flex-wrap items-center justify-between gap-2 text-xs">
            <div className="flex items-center gap-2 overflow-hidden text-text-secondary">
              <CheckCircle2 className="w-4 h-4 text-emerald-600 shrink-0" aria-hidden="true" />
              <span className="truncate font-medium">
                {file?.name?.startsWith('camera-capture-')
                  ? t('multimodal.camera.capturedFilename')
                  : file?.name || t('multimodal.imageUploaded')}
              </span>
            </div>

            <div className="flex items-center gap-1.5 shrink-0">
              <Button
                type="button"
                variant="ghost"
                size="sm"
                onClick={() => startCamera(facingMode)}
                className="h-8 px-2.5 text-xs text-text-secondary hover:text-teal-700 flex items-center gap-1.5"
                title={t('multimodal.camera.retake')}
              >
                <Camera className="w-3.5 h-3.5" aria-hidden="true" />
                <span>{t('multimodal.camera.retake')}</span>
              </Button>

              <Button
                type="button"
                variant="ghost"
                size="sm"
                onClick={handleBrowseClick}
                className="h-8 px-2.5 text-xs text-text-secondary hover:text-teal-700 flex items-center gap-1.5"
                title={t('multimodal.replaceImage')}
              >
                <RefreshCw className="w-3.5 h-3.5" aria-hidden="true" />
                <span>{t('multimodal.replaceImage')}</span>
              </Button>

              <Button
                type="button"
                variant="ghost"
                size="sm"
                onClick={handleRemove}
                className="h-8 px-2.5 text-xs text-rose-600 hover:text-rose-700 hover:bg-rose-50 flex items-center gap-1.5"
                title={t('multimodal.removeImage')}
              >
                <X className="w-3.5 h-3.5" aria-hidden="true" />
                <span>{t('multimodal.removeImage')}</span>
              </Button>
            </div>
          </div>
        </div>
      ) : mode === 'camera' ? (
        /* Live Camera Viewfinder */
        <div className="rounded-[var(--radius-xl)] border border-teal-500/40 overflow-hidden bg-slate-950 shadow-sm">
          <div className="relative flex items-center justify-center bg-black min-h-[240px] max-h-72 overflow-hidden">
            {cameraStatus === 'starting' && (
              <div className="flex flex-col items-center gap-2 text-white/90 py-12">
                <Loader2 className="w-6 h-6 animate-spin text-teal-300" aria-hidden="true" />
                <span className="text-xs font-medium">{t('multimodal.camera.starting')}</span>
              </div>
            )}
            <video
              ref={videoRef}
              autoPlay
              playsInline
              muted
              className={cn(
                'w-full max-h-72 object-contain',
                cameraStatus !== 'active' && 'hidden'
              )}
            />
            {cameraStatus === 'active' && (
              <div className="absolute top-3 start-3 inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-black/60 backdrop-blur-sm text-[11px] font-bold text-white border border-white/15">
                <span className="w-2 h-2 rounded-full bg-rose-500 animate-pulse" aria-hidden="true" />
                <span>{t('multimodal.camera.liveBadge')}</span>
              </div>
            )}
          </div>

          <div className="p-3 bg-surface-card border-t border-surface-border flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <Button
                type="button"
                variant="ghost"
                size="sm"
                onClick={handleSwitchCamera}
                disabled={cameraStatus !== 'active'}
                className="h-9 px-3 text-xs text-text-secondary hover:text-teal-700 flex items-center gap-1.5"
              >
                <SwitchCamera className="w-4 h-4" aria-hidden="true" />
                <span>{t('multimodal.camera.switchCamera')}</span>
              </Button>

              <Button
                type="button"
                variant="ghost"
                size="sm"
                onClick={() => {
                  stopCameraStream();
                  setMode('upload');
                }}
                className="h-9 px-3 text-xs text-rose-600 hover:text-rose-700 hover:bg-rose-50 flex items-center gap-1.5"
              >
                <X className="w-4 h-4" aria-hidden="true" />
                <span>{t('multimodal.camera.closeCamera')}</span>
              </Button>
            </div>

            <Button
              type="button"
              variant="primary"
              size="sm"
              disabled={cameraStatus !== 'active'}
              onClick={handleCapturePhoto}
              className="h-9 px-4 text-xs font-bold flex items-center gap-2"
            >
              <Camera className="w-4 h-4" aria-hidden="true" />
              <span>{t('multimodal.camera.captureNow')}</span>
            </Button>
          </div>
        </div>
      ) : (
        /* Upload Dropzone + Quick Live Camera Shortcut */
        <div className="space-y-3">
          <div
            onDrop={handleDrop}
            onDragOver={handleDragOver}
            onDragLeave={handleDragLeave}
            onClick={handleBrowseClick}
            role="button"
            tabIndex={0}
            onKeyDown={(e) => {
              if (e.key === 'Enter' || e.key === ' ') {
                e.preventDefault();
                handleBrowseClick();
              }
            }}
            className={cn(
              'flex flex-col items-center justify-center p-6 rounded-[var(--radius-xl)] border-2 border-dashed transition-all duration-200 cursor-pointer text-center select-none',
              isDragging
                ? 'border-teal-500 bg-teal-500/10 scale-[1.01]'
                : 'border-surface-border bg-surface-card/60 hover:bg-surface-card hover:border-teal-500/40',
              errorMessage ? 'border-rose-400 bg-rose-50/50' : ''
            )}
          >
            <div className="w-12 h-12 rounded-full bg-teal-50 flex items-center justify-center text-teal-700 mb-3 shadow-sm">
              <UploadCloud className="w-6 h-6" aria-hidden="true" />
            </div>
            <p className="text-sm font-medium text-text-primary">
              {t('multimodal.dropzoneText')}
            </p>
            <p className="text-xs text-text-muted mt-1">
              {t('multimodal.dropzoneHint')}
            </p>

            <div className="mt-4 pt-3 border-t border-surface-border/60 w-full flex justify-center">
              <Button
                type="button"
                variant="secondary"
                size="sm"
                onClick={(e) => {
                  e.stopPropagation();
                  startCamera(facingMode);
                }}
                className="flex items-center gap-2 text-xs font-semibold"
              >
                <Camera className="w-4 h-4 text-teal-700" aria-hidden="true" />
                <span>{t('multimodal.camera.openCamera')}</span>
              </Button>
            </div>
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
