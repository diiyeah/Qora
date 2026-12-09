'use client';

import React, { useState } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { AdaptiveAPI, ExperienceLevel, saveAuthSession } from '@/lib/adaptiveClient';

export default function SignUp() {
  const router = useRouter();
  const [username, setUsername] = useState('');
  const [displayName, setDisplayName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [experienceLevel, setExperienceLevel] = useState<ExperienceLevel>('beginner');
  const [role, setRole] = useState<'learner' | 'instructor'>('learner');
  const [inviteCode, setInviteCode] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [isLoading, setIsLoading] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setIsLoading(true);
    try {
      const auth = await AdaptiveAPI.register({
        username: username.trim(),
        display_name: displayName.trim(),
        email: email.trim() || undefined,
        password,
        experience_level: experienceLevel,
        role,
        ...(role === 'instructor' && inviteCode.trim()
          ? { invite_code: inviteCode.trim() }
          : {}),
      });
      saveAuthSession(auth);
      router.push('/learning');
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Registration failed.');
    } finally {
      setIsLoading(false);
    }
  };

  return (
    <div className="min-h-screen flex items-center justify-center bg-background px-4">
      <div className="bg-panels p-8 rounded-lg shadow-lg w-full max-w-md border border-borders">
        <div className="flex items-center justify-between mb-6">
          <h2 className="text-2xl font-bold text-textMain">Create QORA Account</h2>
          <Link href="/" className="text-xs text-primary hover:underline">
            Home
          </Link>
        </div>

        {error && (
          <div className="mb-4 p-3 rounded bg-error/15 border border-error/40 text-error text-xs">
            {error}
          </div>
        )}

        <form onSubmit={handleSubmit} className="flex flex-col gap-3.5">
          <div>
            <label className="block text-sm font-medium text-muted mb-1">Username</label>
            <input
              type="text"
              required
              pattern="^[a-zA-Z0-9][a-zA-Z0-9_-]*$"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              className="w-full bg-background border border-borders rounded-md p-2 text-textMain focus:outline-none focus:border-primary"
              placeholder="alice-q"
            />
          </div>
          <div>
            <label className="block text-sm font-medium text-muted mb-1">Display Name</label>
            <input
              type="text"
              required
              value={displayName}
              onChange={(e) => setDisplayName(e.target.value)}
              className="w-full bg-background border border-borders rounded-md p-2 text-textMain focus:outline-none focus:border-primary"
              placeholder="Alice Quantum"
            />
          </div>
          <div>
            <label className="block text-sm font-medium text-muted mb-1">
              Email (optional)
            </label>
            <input
              type="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              className="w-full bg-background border border-borders rounded-md p-2 text-textMain focus:outline-none focus:border-primary"
              placeholder="user@example.com"
            />
          </div>
          <div>
            <label className="block text-sm font-medium text-muted mb-1">Experience Level</label>
            <select
              value={experienceLevel}
              onChange={(e) => setExperienceLevel(e.target.value as ExperienceLevel)}
              className="w-full bg-background border border-borders rounded-md p-2 text-textMain focus:outline-none focus:border-primary"
            >
              <option value="beginner">Beginner</option>
              <option value="intermediate">Intermediate</option>
              <option value="advanced">Advanced</option>
            </select>
          </div>
          <div>
            <label className="block text-sm font-medium text-muted mb-1">Account Role</label>
            <select
              value={role}
              onChange={(e) => setRole(e.target.value as 'learner' | 'instructor')}
              className="w-full bg-background border border-borders rounded-md p-2 text-textMain focus:outline-none focus:border-primary"
            >
              <option value="learner">Learner (Student / Researcher)</option>
              <option value="instructor">Instructor (Course Cohort Analytics)</option>
            </select>
          </div>
          {role === 'instructor' && (
            <div>
              <label className="block text-sm font-medium text-muted mb-1">
                Instructor Invite Code
              </label>
              <input
                type="text"
                required
                value={inviteCode}
                onChange={(e) => setInviteCode(e.target.value)}
                className="w-full bg-background border border-borders rounded-md p-2 text-textMain font-mono text-sm focus:outline-none focus:border-primary"
                placeholder="qora_inst_..."
              />
            </div>
          )}
          <div>
            <label className="block text-sm font-medium text-muted mb-1">
              Password (min 6 characters)
            </label>
            <input
              type="password"
              required
              minLength={6}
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
            {isLoading ? 'Creating Account...' : 'Sign Up'}
          </button>
        </form>
        <p className="mt-4 text-center text-sm text-muted">
          Already have an account?{' '}
          <Link href="/auth/login" className="text-primary hover:underline">
            Log in
          </Link>
        </p>
      </div>
    </div>
  );
}
