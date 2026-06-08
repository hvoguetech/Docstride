'use server';

import { redirect } from 'next/navigation';
import { loginAction as baseLoginAction, registerAction as baseRegisterAction, logoutAction as baseLogoutAction } from '@/lib/auth';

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