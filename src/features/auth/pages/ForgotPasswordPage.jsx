import { useState } from 'react';
import { Link } from 'react-router-dom';
import { Mail, AlertCircle, CheckCircle2, ArrowRight, ArrowLeft } from 'lucide-react';
import { AuthShell } from '../components/AuthShell';
import { AuthHeader } from '../components/AuthHeader';
import { Input } from '@/components/ui/Input';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { Alert } from '@/components/ui/Alert';
import { useTranslation } from '@/context/LanguageContext';
import { useAuth } from '@/context/AuthContext';

export function ForgotPasswordPage() {
  const { t, language } = useTranslation();
  const { requestPasswordReset } = useAuth();
  const isAr = language !== 'en';
  const loginPath = isAr ? '/ar/login' : '/en/login';

  const [email, setEmail] = useState('');
  const [emailError, setEmailError] = useState('');
  const [isLoading, setIsLoading] = useState(false);
  const [formAlert, setFormAlert] = useState(null);
  const [sent, setSent] = useState(false);

  const isValidEmail = (val) => /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(val.trim());

  const getErrorMessage = (error) => {
    if (error?.code === 'EMAIL_SERVICE_UNCONFIGURED') {
      return isAr
        ? 'خدمة إرسال البريد الإلكتروني غير مفعّلة على الخادم حالياً.'
        : 'Email service is not configured on the server.';
    }
    if (error?.code === 'EMAIL_DELIVERY_FAILED') {
      return isAr
        ? 'تعذر إرسال رابط إعادة تعيين كلمة المرور. يرجى المحاولة لاحقاً.'
        : 'Could not deliver the reset link. Please try again later.';
    }
    if (error?.code === 'RATE_LIMITED' || error?.status === 429) {
      return isAr
        ? 'تم إرسال عدة طلبات متتالية. يرجى الانتظار دقيقة ثم المحاولة مجدداً.'
        : 'Too many requests. Please wait a minute and try again.';
    }
    const isNetworkError =
      error?.code === 'API_UNAVAILABLE' ||
      error?.code === 'API_ERROR' ||
      (error?.status && error.status >= 500);
    if (isNetworkError) {
      return isAr
        ? 'تعذر الاتصال بالخادم. يرجى التأكد من تشغيل خادم الباك إند (Port 8000) وإعادة المحاولة.'
        : 'Unable to connect to server. Please verify the backend API server is running on port 8000.';
    }
    return t('auth.errors.generalFailure');
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    setFormAlert(null);

    if (!email.trim()) {
      setEmailError(t('auth.validation.emailRequired'));
      return;
    }
    if (!isValidEmail(email)) {
      setEmailError(t('auth.validation.emailInvalid'));
      return;
    }

    setIsLoading(true);
    try {
      await requestPasswordReset(email.trim(), isAr ? 'ar' : 'en');
      setSent(true);
      setFormAlert({
        type: 'success',
        title: t('auth.resetLinkSentTitle'),
        message: t('auth.resetLinkSentMessage'),
      });
    } catch (error) {
      setFormAlert({
        type: 'error',
        title: isAr ? 'تعذر إرسال الرابط' : 'Request Failed',
        message: getErrorMessage(error),
      });
    } finally {
      setIsLoading(false);
    }
  };

  const BackIcon = isAr ? ArrowRight : ArrowLeft;

  return (
    <AuthShell>
      <AuthHeader
        title={t('auth.forgotPasswordTitle')}
        subtitle={t('auth.forgotPasswordSubtitle')}
      />

      <Card
        variant="elevated"
        padding="lg"
        className="border border-surface-border/80 bg-surface-card/95 backdrop-blur-md shadow-[var(--shadow-xl)]"
      >
        {formAlert && (
          <div className="mb-6">
            <Alert
              variant={formAlert.type === 'success' ? 'success' : 'error'}
              title={formAlert.title}
              dismissible={formAlert.type !== 'success'}
              onDismiss={() => setFormAlert(null)}
              icon={
                formAlert.type === 'success' ? (
                  <CheckCircle2 className="w-5 h-5 text-emerald-600 shrink-0" aria-hidden="true" />
                ) : (
                  <AlertCircle className="w-5 h-5 text-rose-600 shrink-0" aria-hidden="true" />
                )
              }
            >
              {formAlert.message}
            </Alert>
          </div>
        )}

        {!sent ? (
          <form onSubmit={handleSubmit} noValidate className="space-y-4">
            <Input
              id="forgot-email"
              type="email"
              label={t('auth.emailLabel')}
              placeholder={t('auth.emailPlaceholder')}
              value={email}
              onChange={(e) => {
                setEmail(e.target.value);
                if (emailError) setEmailError('');
              }}
              error={emailError}
              icon={<Mail className="w-4 h-4" aria-hidden="true" />}
              autoComplete="email"
              disabled={isLoading}
              required
            />

            <div className="pt-2">
              <Button
                type="submit"
                variant="primary"
                size="lg"
                fullWidth
                loading={isLoading}
                className="h-11 text-base font-bold shadow-md hover:shadow-lg transition-all"
              >
                {isLoading ? t('auth.sendingResetLink') : t('auth.sendResetLinkCta')}
              </Button>
            </div>
          </form>
        ) : null}

        <div className="mt-6 text-center">
          <Link
            to={loginPath}
            className="inline-flex items-center gap-1.5 text-sm font-bold text-primary-700 hover:text-primary-800 hover:underline focus-visible:outline-2 focus-visible:outline-primary-500 rounded px-2 py-1 transition-colors"
          >
            <BackIcon className="w-4 h-4" aria-hidden="true" />
            <span>{t('auth.backToLogin')}</span>
          </Link>
        </div>
      </Card>
    </AuthShell>
  );
}
