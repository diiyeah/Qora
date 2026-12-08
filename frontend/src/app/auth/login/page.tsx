'use client';

import React, { useState } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { AdaptiveAPI, saveAuthSession } from '@/lib/adaptiveClient';

export default function Login() {
  const router = useRouter();
  const [usernameOrEmail, setUsernameOrEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [isLoading, setIsLoading] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setIsLoading(true);
    try {
      const auth = await AdaptiveAPI.login({
        username_or_email: usernameOrEmail.trim(),
        password,
      });
      saveAuthSession(auth);
      router.push('/learning');
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Sign in failed.');
    } finally {
      setIsLoading(false);
    }
  };

  return (
    <div className="min-h-screen flex items-center justify-center bg-background px-4">
      <div className="bg-panels p-8 rounded-lg shadow-lg w-full max-w-md border border-borders">
        <div className="flex items-center justify-between mb-6">
          <h2 className="text-2xl font-bold text-textMain">Sign In to QORA</h2>
          <Link href="/" className="text-xs text-primary hover:underline">
            Home
          </Link>
        </div>

        {error && (
          <div className="mb-4 p-3 rounded bg-error/15 border border-error/40 text-error text-xs">
            {error}
          </div>
        )}

        <form onSubmit={handleSubmit} className="flex flex-col gap-4">
          <div>
            <label className="block text-sm font-medium text-muted mb-1">
              Username or Email
            </label>
            <input
              type="text"
              required
              value={usernameOrEmail}
              onChange={(e) => setUsernameOrEmail(e.target.value)}
              className="w-full bg-background border border-borders rounded-md p-2 text-textMain focus:outline-none focus:border-primary"
              placeholder="alice-q or user@example.com"
            />
          </div>
          <div>
            <label className="block text-sm font-medium text-muted mb-1">Password</label>
            <input
              type="password"
              required
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              className="w-full bg-background border border-borders rounded-md p-2 text-textMain focus:outline-none focus:border-primary"
              placeholder="••••••••"
            />
          </div>
          <button
            type="submit"
            disabled={isLoading}
            className="mt-2 w-full btn-primary font-semibold py-2 rounded-md disabled:opacity-50"
          >
            {isLoading ? 'Signing In...' : 'Sign In'}
          </button>
        </form>
        <p className="mt-4 text-center text-sm text-muted">
          New to QORA?{' '}
          <Link href="/auth/signup" className="text-primary hover:underline">
            Create an account
          </Link>
        </p>
      </div>
    </div>
  );
}
