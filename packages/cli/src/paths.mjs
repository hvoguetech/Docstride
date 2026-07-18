// Package-relative asset locations (resolved from src/ → ../assets), so they travel with the
// folder whether it's downloaded, cloned, or installed from npm.

import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

export const ASSETS = resolve(dirname(fileURLToPath(import.meta.url)), '..', 'assets');
export const BUNDLED_SKILLS = resolve(ASSETS, 'skills');   // populated by `ros bundle`
