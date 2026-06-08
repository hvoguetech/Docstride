'use client';

import { useState, useEffect, useCallback } from 'react';

const API_URL = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:4000';

let autoLoginPromise: Promise<string | null> | null = null;

function getToken(): string | null {
  if (typeof window === 'undefined') return null;
  return localStorage.getItem('authToken');
}

async function ensureToken(): Promise<string | null> {
  const existing = getToken();
  if (existing) return existing;

  // Auto-login with demo credentials for seamless demo experience
  if (!autoLoginPromise) {
    autoLoginPromise = (async () => {
      try {
        const res = await fetch(`${API_URL}/api/v1/auth/login`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ email: 'alice@example.com', password: 'password123' }),
        });
        if (res.ok) {
          const data = await res.json();
          localStorage.setItem('authToken', data.access_token);
          return data.access_token;
        }
      } catch {}
      return null;
    })();
  }
  return autoLoginPromise;
}

export async function apiFetch<T>(path: string, options: RequestInit = {}): Promise<T> {
  const token = await ensureToken();
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    ...((options.headers as Record<string, string>) || {}),
  };
  if (token) {
    headers['Authorization'] = `Bearer ${token}`;
  }

  const res = await fetch(`${API_URL}/api/v1${path}`, {
    ...options,
    headers,
  });

  if (res.status === 401) {
    // Token expired or invalid — clear and retry auto-login once
    if (typeof window !== 'undefined') {
      localStorage.removeItem('authToken');
      autoLoginPromise = null;
      const newToken = await ensureToken();
      if (newToken) {
        // Retry the request with new token
        headers['Authorization'] = `Bearer ${newToken}`;
        const retry = await fetch(`${API_URL}/api/v1${path}`, { ...options, headers });
        if (retry.ok) {
          if (retry.status === 204) return undefined as T;
          return await retry.json() as T;
        }
      }
    }
    throw new Error('Unauthorized');
  }

  if (res.status === 204) return undefined as T;

  const data = await res.json();
  if (!res.ok) {
    throw new Error(data.detail || `API Error ${res.status}`);
  }
  return data as T;
}

export function useApi<T>(path: string | null, deps: any[] = []) {
  const [data, setData] = useState<T | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const refetch = useCallback(async () => {
    if (!path) { setLoading(false); return; }
    setLoading(true);
    setError(null);
    try {
      const result = await apiFetch<T>(path);
      setData(result);
    } catch (err: any) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }, [path, ...deps]);

  useEffect(() => {
    refetch();
  }, [refetch]);

  return { data, loading, error, refetch };
}

export { getToken, API_URL };