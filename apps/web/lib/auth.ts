/**
 * Server-side authentication utilities for Next.js
 */

import { cookies } from 'next/headers';
import { redirect, unstable_rethrow } from 'next/navigation';

export interface User {
  id: string;
  username: string;
  email: string;
  avatarUrl?: string;
  createdAt: string;
  updatedAt: string;
}

/**
 * Get the current user from the session (server-side)
 */
export async function getCurrentUser(): Promise<User | null> {
  try {
    // Try to get auth token
    const token = await getAuthToken();
    if (!token) return null;

    // Fetch user data from API
    const { authApi } = await import('./api-client');
    const userData = await authApi.me(token);

    return {
      id: userData.id,
      username: userData.username,
      email: userData.email,
      avatarUrl: userData.avatar_url,
      createdAt: userData.created_at,
      updatedAt: userData.updated_at
    };
  } catch (error) {
    // Let Next's internal control-flow errors through (e.g. the dynamic-usage signal cookies()
    // throws while `next build` probes a route for static rendering) instead of logging them.
    unstable_rethrow(error);
    console.error('Failed to get current user:', error);
    return null;
  }
}

/**
 * Get auth token from cookies or localStorage
 */
async function getAuthToken(): Promise<string | null> {
  // In server-side context, check cookies
  if (typeof window === 'undefined') {
    const { cookies } = await import('next/headers');
    const cookieStore = await cookies();
    return cookieStore.get('authToken')?.value || null;
  }

  // In client-side context, check localStorage
  return localStorage.getItem('authToken');
}

/**
 * Require authentication - redirect to login if not authenticated
 */
export async function requireAuth(): Promise<User> {
  const user = await getCurrentUser();

  if (!user) {
    redirect('/login');
  }

  return user;
}

/**
 * Set auth token cookie (used in Server Actions)
 */
export async function setAuthTokenCookie(token: string) {
  const cookieStore = await cookies();

  cookieStore.set('authToken', token, {
    httpOnly: true,
    secure: process.env.NODE_ENV === 'production',
    sameSite: 'lax',
    maxAge: 60 * 60 * 24 * 8, // 8 days
    path: '/',
  });
}

/**
 * Clear auth token cookie (used in Server Actions)
 */
export async function clearAuthTokenCookie() {
  const cookieStore = await cookies();
  cookieStore.delete('authToken');
}

/**
 * Login action
 */
export async function loginAction(username: string, password: string) {
  try {
    const { authApi } = await import('./api-client');
    const response = await authApi.login({ username, password });

    // Set auth token in cookie
    await setAuthTokenCookie(response.access_token);

    return { success: true, user: response.user };
  } catch (error: any) {
    return { success: false, error: error.message || 'Login failed' };
  }
}

/**
 * Register action
 */
export async function registerAction(username: string, email: string, password: string) {
  try {
    const { authApi } = await import('./api-client');
    const response = await authApi.register({ username, email, password });

    // Set auth token in cookie
    await setAuthTokenCookie(response.access_token);

    return { success: true, user: response.user };
  } catch (error: any) {
    return { success: false, error: error.message || 'Registration failed' };
  }
}

/**
 * Logout action
 */
export async function logoutAction() {
  try {
    // Clear auth token cookie
    await clearAuthTokenCookie();

    return { success: true };
  } catch (error: any) {
    return { success: false, error: error.message || 'Logout failed' };
  }
}