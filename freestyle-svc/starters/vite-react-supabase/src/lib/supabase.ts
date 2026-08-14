import { createClient, type SupabaseClient } from "@supabase/supabase-js";

// Atlas injects VITE_SUPABASE_URL + VITE_SUPABASE_ANON_KEY into .env.local at preview boot (pooled
// dev Supabase during iteration; the user's own project at Publish). They're absent only if the app
// is run outside the Atlas preview — in that case `supabase` is null and callers should degrade.
const url = import.meta.env.VITE_SUPABASE_URL as string | undefined;
const anonKey = import.meta.env.VITE_SUPABASE_ANON_KEY as string | undefined;

export const isSupabaseConfigured = Boolean(url && anonKey);

export const supabase: SupabaseClient | null = isSupabaseConfigured
  ? createClient(url!, anonKey!)
  : null;
