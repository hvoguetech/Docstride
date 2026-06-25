'use server';

import { redirect } from 'next/navigation';
import { loginAction as baseLoginAction, registerAction as baseRegisterAction, logoutAction as baseLogoutAction, setAuthTokenCookie } from '@/lib/auth';

/**
 * Persist an already-issued access token into the httpOnly session cookie.
 *
 * Both sign-in paths obtain the JWT client-side — the password form via a fetch to
 * /auth/login, the Google flow via the token in the OAuth callback's URL fragment —
 * and store it in localStorage for the Bearer-based apiFetch client. But server
 * components read identity from the httpOnly cookie (getCurrentUser), which the api
 * cannot set itself because it lives on a different origin. This action bridges the
 * gap: the client hands the token to the Next server, which writes the cookie so
 * server-rendered pages (the app layout, etc.) resolve the *real* signed-in user
 * instead of falling back to a demo identity.
 */
export async function establishSessionAction(token: string) {
  if (!token) return { success: false, error: 'No token provided' };
  await setAuthTokenCookie(token);
  return { success: true };
}

export async function loginAction(formData: FormData) {
  const username = formData.get('email') as string; // Using email as username for now
  const password = formData.get('password') as string;

  if (!username || !password) {
    return { success: false, error: 'Username and password are required' };
  }

  const result = await baseLoginAction(username, password);
  return result;
}

export async function registerAction(formData: FormData) {
  const username = formData.get('username') as string;
  const email = formData.get('email') as string;
  const password = formData.get('password') as string;
  const confirmPassword = formData.get('confirmPassword') as string;

  if (!username || !email || !password || !confirmPassword) {
    return { success: false, error: 'All fields are required' };
  }

  if (password !== confirmPassword) {
    return { success: false, error: 'Passwords do not match' };
  }

  const result = await baseRegisterAction(username, email, password);
  return result;
}

export async function logoutAction() {
  const result = await baseLogoutAction();

  if (result.success) {
    redirect('/login');
  }

  return result;
}