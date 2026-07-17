#!/usr/bin/env node
import { main } from '../src/index.mjs';

main(process.argv.slice(2))
  .then((code) => { process.exit(code ?? 0); })
  .catch((e) => {
    process.stderr.write(`\x1b[31m✗\x1b[0m ${e?.stack || e?.message || e}\n`);
    process.exit(1);
  });
