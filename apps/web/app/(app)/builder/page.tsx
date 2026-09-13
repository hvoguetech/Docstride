'use client';

/**
 * The standalone `/builder` screen was removed (pivot): its chat now lives in the top-bar Assistant
 * (AskPanel) and each document's editor AI — both host the same session chat with the "+" menu,
 * slash commands and a History popover. This route stays only as a redirect so old links don't 404.
 */

import { useEffect } from 'react';
import { useRouter } from 'next/navigation';

export default function BuilderRemovedRedirect() {
  const router = useRouter();
  useEffect(() => { router.replace('/dashboard'); }, [router]);
  return null;
}
