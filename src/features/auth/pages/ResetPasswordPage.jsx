import { useEffect, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { AlertCircle, CheckCircle2, ArrowRight, ArrowLeft } from 'lucide-react';
import { AuthShell } from '../components/AuthShell';
import { AuthHeader } from '../components/AuthHeader';
import { PasswordField } from '../components/PasswordField';
import { PasswordStrength } from '@/components/ui/PasswordStrength';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { Alert } from '@/components/ui/Alert';
import { LoadingState } from '@/components/feedback/LoadingState';
import { useTranslation } from '@/context/LanguageContext';
import { useAuth } from '@/context/AuthContext';

export function ResetPasswordPage() {
  const { t, language } = useTranslation();
  const { verifyResetToken, resetPassword } = useAuth();
  const [searchParams] = useSearchParams();
  const token = (searchParams.get('token') || '').trim();

  const isAr = language !== 'en';
  const loginPath = isAr ? '/ar/login' : '/en/login';
  const forgotPath = isAr ? '/ar/forgot-password' : '/en/forgot-password';
  const BackIcon = isAr ? ArrowRight : ArrowLeft;

  const [tokenState, setTokenState] = useState({ token: null, valid: false });
  const checkingToken = Boolean(token) && tokenState.token !== token;
  const tokenValid = Boolean(token) && tokenState.token === token && tokenState.valid;

  const [password, setPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [errors, setErrors] = useState({});
  const [isLoading, setIsLoading] = useState(false);
  const [formAlert, setFormAlert] = useState(null);
  const [completed, setCompleted] = useState(false);

  useEffect(() => {
    if (!token) return;
    let cancelled = false;

    verifyResetToken(token)
      .then((res) => {
        if (!cancelled) {
          setTokenState({ token, valid: Boolean(res?.valid) });
        }
      })
      .catch(() => {
        if (!cancelled) {
          setTokenState({ token, valid: false });
        }
      });

    return () => {
      cancelled = true;
    };
  }, [token, verifyResetToken]);

  const validateForm = () => {
    const nextErrors = {};
    if (!password) {
      nextErrors.password = t('auth.validation.passwordRequired');
    } else if (password.length < 8) {
      nextErrors.password = t('auth.validation.passwordMinLength');
    }
    if (!confirmPassword) {
      nextErrors.confirmPassword = t('auth.validation.confirmPasswordRequired');
    } else if (password !== confirmPassword) {
      nextErrors.confirmPassword = t('auth.validation.passwordsDoNotMatch');
    }
    setErrors(nextErrors);
    return Object.keys(nextErrors).length === 0;
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    setFormAlert(null);

    if (!validateForm()) return;

    setIsLoading(true);
    try {
      await resetPassword(token, password);
      setCompleted(true);
      setFormAlert({
        type: 'success',
        title: t('auth.resetPasswordSuccessTitle'),
        message: t('auth.resetPasswordSuccessMessage'),
      });
    } catch (error) {
      if (error?.code === 'INVALID_OR_EXPIRED_RESET_TOKEN') {
        setTokenValid(false);
      } else {
        setFormAlert({
          type: 'error',
          title: isAr ? 'تعذر تحديث كلمة المرور' : 'Update Failed',
          message: t('auth.errors.generalFailure'),
        });
      }
    } finally {
      setIsLoading(false);
    }
  };

  return (
    <AuthShell>
      <AuthHeader
        title={t('auth.resetPasswordTitle')}
        subtitle={t('auth.resetPasswordSubtitle')}
      />

      <Card
        variant="elevated"
        padding="lg"
        className="border border-surface-border/80 bg-surface-card/95 backdrop-blur-md shadow-[var(--shadow-xl)]"
      >
        {checkingToken ? (
          <div className="py-8">
            <LoadingState title={t('auth.resetTokenVerifying')} message={t('common.waitMoment')} />
          </div>
        ) : !tokenValid ? (
          <div className="space-y-6">
            <Alert
              variant="error"
              title={t('auth.resetTokenInvalidTitle')}
              icon={<AlertCircle className="w-5 h-5 text-rose-600 shrink-0" aria-hidden="true" />}
            >
              {t('auth.resetTokenInvalidMessage')}
            </Alert>
            <div className="flex flex-col gap-3 items-center">
              <Link to={forgotPath} className="w-full">
                <Button variant="primary" size="lg" fullWidth className="h-11 text-base font-bold">
                  {t('auth.requestNewResetLink')}
                </Button>
              </Link>
              <Link
                to={loginPath}
                className="inline-flex items-center gap-1.5 text-sm font-bold text-primary-700 hover:text-primary-800 hover:underline rounded px-2 py-1"
              >
                <BackIcon className="w-4 h-4" aria-hidden="true" />
                <span>{t('auth.backToLogin')}</span>
              </Link>
            </div>
          </div>
        ) : (
          <>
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

            {completed ? (
              <Link to={loginPath} className="block">
                <Button variant="primary" size="lg" fullWidth className="h-11 text-base font-bold">
                  {t('auth.backToLogin')}
                </Button>
              </Link>
            ) : (
              <form onSubmit={handleSubmit} noValidate className="space-y-4">
                <PasswordStrength
                  id="reset-new-password"
                  label={t('auth.newPasswordLabel')}
                  placeholder={t('auth.newPasswordPlaceholder')}
                  value={password}
                  onChange={(e) => {
                    setPassword(e.target.value);
                    if (errors.password) setErrors((prev) => ({ ...prev, password: undefined }));
                  }}
                  error={errors.password}
                  autoComplete="new-password"
                  disabled={isLoading}
                  required
                />

                <PasswordField
                  id="reset-confirm-password"
                  label={t('auth.confirmPasswordLabel')}
                  placeholder={t('auth.confirmPasswordPlaceholder')}
                  value={confirmPassword}
                  onChange={(e) => {
                    setConfirmPassword(e.target.value);
                    if (errors.confirmPassword) {
                      setErrors((prev) => ({ ...prev, confirmPassword: undefined }));
                    }
                  }}
                  error={errors.confirmPassword}
                  autoComplete="new-password"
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
                    {isLoading ? t('auth.resettingPassword') : t('auth.resetPasswordCta')}
                  </Button>
                </div>
              </form>
            )}
          </>
        )}
      </Card>
    </AuthShell>
  );
}
