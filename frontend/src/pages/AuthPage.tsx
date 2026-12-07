import React, { useState, useEffect } from 'react';
import { useAuth } from '../context/AuthContext';
import {
  Zap,
  Mail,
  Lock,
  User as UserIcon,
  ArrowRight,
  Loader2,
  AlertCircle,
  CheckCircle2,
  ArrowLeft,
  ShieldCheck,
} from 'lucide-react';

export type AuthRouteMode = 'login' | 'signup' | 'forgot-password' | 'reset-password';

interface AuthPageProps {
  mode: AuthRouteMode;
  onNavigateMode: (mode: AuthRouteMode) => void;
  onAuthSuccess: () => void;
}

const EMAIL_REGEX = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

export const AuthPage: React.FC<AuthPageProps> = ({ mode, onNavigateMode, onAuthSuccess }) => {
  const { signIn, signUp, requestPasswordReset, updatePassword, isConfigured, user, isPasswordRecovery } = useAuth();

  const [fullName, setFullName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [successMessage, setSuccessMessage] = useState<string | null>(null);

  useEffect(() => {
    setErrorMessage(null);
    setSuccessMessage(null);
    setPassword('');
    setConfirmPassword('');
  }, [mode]);

  const validateEmail = (value: string): string | null => {
    if (!value.trim()) return 'Please enter your email address.';
    if (!EMAIL_REGEX.test(value.trim())) return 'Please enter a valid email address.';
    return null;
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMessage(null);
    setSuccessMessage(null);

    if (!isConfigured) {
      setErrorMessage('Supabase environment variables are missing. Configure VITE_SUPABASE_URL and VITE_SUPABASE_PUBLISHABLE_KEY.');
      return;
    }

    if (mode === 'login') {
      const emailErr = validateEmail(email);
      if (emailErr) {
        setErrorMessage(emailErr);
        return;
      }
      if (!password) {
        setErrorMessage('Please enter your password.');
        return;
      }

      setSubmitting(true);
      const { error } = await signIn(email, password);
      setSubmitting(false);

      if (error) {
        setErrorMessage(error);
        return;
      }
      onAuthSuccess();
      return;
    }

    if (mode === 'signup') {
      const emailErr = validateEmail(email);
      if (emailErr) {
        setErrorMessage(emailErr);
        return;
      }
      if (password.length < 6) {
        setErrorMessage('Password must be at least 6 characters long.');
        return;
      }
      if (password !== confirmPassword) {
        setErrorMessage('Passwords do not match.');
        return;
      }

      setSubmitting(true);
      const { error, needsEmailConfirmation } = await signUp(email, password, fullName);
      setSubmitting(false);

      if (error) {
        setErrorMessage(error);
        return;
      }

      if (needsEmailConfirmation) {
        setSuccessMessage(
          'Account created! Please check your email inbox and click the confirmation link before signing in.'
        );
        setPassword('');
        setConfirmPassword('');
      } else {
        onAuthSuccess();
      }
      return;
    }

    if (mode === 'forgot-password') {
      const emailErr = validateEmail(email);
      if (emailErr) {
        setErrorMessage(emailErr);
        return;
      }

      setSubmitting(true);
      const { error } = await requestPasswordReset(email);
      setSubmitting(false);

      if (error) {
        setErrorMessage(error);
        return;
      }

      setSuccessMessage(
        'Password reset link sent! Check your email inbox and follow the link to choose a new password.'
      );
      return;
    }

    if (mode === 'reset-password') {
      if (!user && !isPasswordRecovery) {
        setErrorMessage('Your password recovery session has expired. Request a new password reset link.');
        return;
      }
      if (password.length < 6) {
        setErrorMessage('New password must be at least 6 characters long.');
        return;
      }
      if (password !== confirmPassword) {
        setErrorMessage('Passwords do not match.');
        return;
      }

      setSubmitting(true);
      const { error } = await updatePassword(password);
      setSubmitting(false);

      if (error) {
        setErrorMessage(error);
        return;
      }

      setSuccessMessage('Password updated successfully! Redirecting to your workspace...');
      setTimeout(() => {
        onAuthSuccess();
      }, 900);
    }
  };

  const titleByMode: Record<AuthRouteMode, string> = {
    login: 'Sign in to WorkFlow AI',
    signup: 'Create your WorkFlow AI account',
    'forgot-password': 'Reset your password',
    'reset-password': 'Set a new password',
  };

  const subtitleByMode: Record<AuthRouteMode, string> = {
    login: 'Access your prioritized tasks, AI plans, and productivity assistant.',
    signup: 'Turn unstructured notes and documents into structured daily plans.',
    'forgot-password': "Enter your account email and we'll send you a secure recovery link.",
    'reset-password': 'Choose a strong password for your WorkFlow AI workspace.',
  };

  return (
    <div className="min-h-screen bg-slate-50 flex flex-col justify-center items-center px-4 py-10">
      {/* Brand Header */}
      <div className="mb-7 flex items-center gap-3">
        <div className="w-10 h-10 rounded-xl bg-gradient-to-tr from-brand-600 via-indigo-600 to-violet-500 flex items-center justify-center text-white shadow-md shadow-brand-500/20">
          <Zap className="w-5 h-5 fill-white text-white" />
        </div>
        <div className="flex items-center">
          <span className="text-xl font-extrabold tracking-tight text-slate-900">WorkFlow</span>
          <span className="text-xs font-bold uppercase tracking-wider text-brand-600 bg-brand-50 border border-brand-200/60 px-2 py-0.5 rounded-md ml-2 shadow-2xs">
            AI
          </span>
        </div>
      </div>

      {/* Auth Card */}
      <div className="w-full max-w-md bg-white border border-slate-200/90 rounded-2xl shadow-card p-6 sm:p-8 space-y-6">
        {/* Login / Signup Switcher */}
        {(mode === 'login' || mode === 'signup') && (
          <div className="grid grid-cols-2 gap-1.5 p-1 bg-slate-100/90 rounded-xl border border-slate-200/60">
            <button
              type="button"
              onClick={() => onNavigateMode('login')}
              className={`py-2 text-xs font-semibold rounded-lg transition-all ${
                mode === 'login'
                  ? 'bg-white text-slate-900 shadow-2xs'
                  : 'text-slate-600 hover:text-slate-900'
              }`}
            >
              Sign In
            </button>
            <button
              type="button"
              onClick={() => onNavigateMode('signup')}
              className={`py-2 text-xs font-semibold rounded-lg transition-all ${
                mode === 'signup'
                  ? 'bg-white text-slate-900 shadow-2xs'
                  : 'text-slate-600 hover:text-slate-900'
              }`}
            >
              Create Account
            </button>
          </div>
        )}

        <div>
          <h1 className="text-lg sm:text-xl font-bold tracking-tight text-slate-900">
            {titleByMode[mode]}
          </h1>
          <p className="text-xs sm:text-sm text-slate-500 mt-1">{subtitleByMode[mode]}</p>
        </div>

        {/* Error Alert */}
        {errorMessage && (
          <div
            role="alert"
            className="p-3.5 rounded-xl bg-rose-50 border border-rose-200 text-rose-800 text-xs flex items-start gap-2.5"
          >
            <AlertCircle className="w-4 h-4 text-rose-600 shrink-0 mt-0.5" />
            <span className="leading-relaxed font-medium">{errorMessage}</span>
          </div>
        )}

        {/* Success Alert */}
        {successMessage && (
          <div
            role="status"
            className="p-3.5 rounded-xl bg-emerald-50 border border-emerald-200 text-emerald-800 text-xs flex items-start gap-2.5"
          >
            <CheckCircle2 className="w-4 h-4 text-emerald-600 shrink-0 mt-0.5" />
            <span className="leading-relaxed font-medium">{successMessage}</span>
          </div>
        )}

        <form onSubmit={handleSubmit} className="space-y-4" noValidate>
          {mode === 'signup' && (
            <div>
              <label htmlFor="auth-fullname" className="block text-xs font-semibold text-slate-700 mb-1.5">
                Full Name <span className="text-slate-400 font-normal">(optional)</span>
              </label>
              <div className="relative">
                <UserIcon className="w-4 h-4 text-slate-400 absolute left-3.5 top-1/2 -translate-y-1/2" />
                <input
                  id="auth-fullname"
                  type="text"
                  autoComplete="name"
                  value={fullName}
                  onChange={(e) => setFullName(e.target.value)}
                  placeholder="Alex Rivera"
                  disabled={submitting}
                  className="w-full pl-10 pr-3.5 py-2.5 text-sm rounded-xl border border-slate-200 text-slate-900 placeholder:text-slate-400 focus:outline-hidden focus:ring-2 focus:ring-brand-500/20 focus:border-brand-500 disabled:bg-slate-50"
                />
              </div>
            </div>
          )}

          {mode !== 'reset-password' && (
            <div>
              <label htmlFor="auth-email" className="block text-xs font-semibold text-slate-700 mb-1.5">
                Email Address
              </label>
              <div className="relative">
                <Mail className="w-4 h-4 text-slate-400 absolute left-3.5 top-1/2 -translate-y-1/2" />
                <input
                  id="auth-email"
                  type="email"
                  autoComplete="email"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  placeholder="you@company.com"
                  disabled={submitting}
                  required
                  className="w-full pl-10 pr-3.5 py-2.5 text-sm rounded-xl border border-slate-200 text-slate-900 placeholder:text-slate-400 focus:outline-hidden focus:ring-2 focus:ring-brand-500/20 focus:border-brand-500 disabled:bg-slate-50"
                />
              </div>
            </div>
          )}

          {(mode === 'login' || mode === 'signup' || mode === 'reset-password') && (
            <div>
              <div className="flex items-center justify-between mb-1.5">
                <label htmlFor="auth-password" className="block text-xs font-semibold text-slate-700">
                  {mode === 'reset-password' ? 'New Password' : 'Password'}
                </label>
                {mode === 'login' && (
                  <button
                    type="button"
                    onClick={() => onNavigateMode('forgot-password')}
                    className="text-xs font-semibold text-brand-600 hover:text-brand-700 transition-colors"
                  >
                    Forgot password?
                  </button>
                )}
              </div>
              <div className="relative">
                <Lock className="w-4 h-4 text-slate-400 absolute left-3.5 top-1/2 -translate-y-1/2" />
                <input
                  id="auth-password"
                  type="password"
                  autoComplete={mode === 'login' ? 'current-password' : 'new-password'}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder={mode === 'login' ? 'Enter your password' : 'At least 6 characters'}
                  disabled={submitting}
                  required
                  className="w-full pl-10 pr-3.5 py-2.5 text-sm rounded-xl border border-slate-200 text-slate-900 placeholder:text-slate-400 focus:outline-hidden focus:ring-2 focus:ring-brand-500/20 focus:border-brand-500 disabled:bg-slate-50"
                />
              </div>
            </div>
          )}

          {(mode === 'signup' || mode === 'reset-password') && (
            <div>
              <label htmlFor="auth-confirm-password" className="block text-xs font-semibold text-slate-700 mb-1.5">
                Confirm {mode === 'reset-password' ? 'New ' : ''}Password
              </label>
              <div className="relative">
                <Lock className="w-4 h-4 text-slate-400 absolute left-3.5 top-1/2 -translate-y-1/2" />
                <input
                  id="auth-confirm-password"
                  type="password"
                  autoComplete="new-password"
                  value={confirmPassword}
                  onChange={(e) => setConfirmPassword(e.target.value)}
                  placeholder="Re-enter your password"
                  disabled={submitting}
                  required
                  className="w-full pl-10 pr-3.5 py-2.5 text-sm rounded-xl border border-slate-200 text-slate-900 placeholder:text-slate-400 focus:outline-hidden focus:ring-2 focus:ring-brand-500/20 focus:border-brand-500 disabled:bg-slate-50"
                />
              </div>
            </div>
          )}

          <button
            type="submit"
            disabled={submitting}
            className="w-full py-2.5 px-4 text-sm font-semibold text-white bg-gradient-to-r from-brand-600 to-indigo-600 hover:from-brand-700 hover:to-indigo-700 rounded-xl shadow-xs hover:shadow-brand-500/20 transition-all active:scale-[0.99] disabled:opacity-60 flex items-center justify-center gap-2"
          >
            {submitting ? (
              <>
                <Loader2 className="w-4 h-4 animate-spin" />
                <span>
                  {mode === 'login' && 'Signing in...'}
                  {mode === 'signup' && 'Creating account...'}
                  {mode === 'forgot-password' && 'Sending reset link...'}
                  {mode === 'reset-password' && 'Updating password...'}
                </span>
              </>
            ) : (
              <>
                <span>
                  {mode === 'login' && 'Sign In'}
                  {mode === 'signup' && 'Create Account'}
                  {mode === 'forgot-password' && 'Send Reset Link'}
                  {mode === 'reset-password' && 'Update Password'}
                </span>
                <ArrowRight className="w-4 h-4" />
              </>
            )}
          </button>
        </form>

        {(mode === 'forgot-password' || mode === 'reset-password') && (
          <div className="pt-2 border-t border-slate-100 text-center">
            <button
              type="button"
              onClick={() => onNavigateMode('login')}
              className="inline-flex items-center gap-1.5 text-xs font-semibold text-slate-600 hover:text-slate-900 transition-colors"
            >
              <ArrowLeft className="w-3.5 h-3.5" />
              <span>Back to sign in</span>
            </button>
          </div>
        )}
      </div>

      {/* Footer note */}
      <div className="mt-6 flex items-center gap-1.5 text-xs text-slate-500">
        <ShieldCheck className="w-3.5 h-3.5 text-emerald-600" />
        <span>Secured by Supabase Auth</span>
      </div>
    </div>
  );
};
