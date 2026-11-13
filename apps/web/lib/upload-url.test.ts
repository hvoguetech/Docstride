import { describe, expect, it } from 'vitest';
import { resolveUploadUrl } from './upload-url';

const API = 'http://localhost:4000';

describe('resolveUploadUrl', () => {
  it('uses the local upload path exactly as the API sends it, without a second /api/v1', () => {
    const sent = '/api/v1/repos/alice/demo-project/assets/633a51a9/upload-local';
    expect(resolveUploadUrl(API, sent, false)).toBe(`${API}${sent}`);
    expect(resolveUploadUrl(API, sent, false)).not.toContain('/api/v1/api/v1');
  });

  it('adds /api/v1 when the path does not have it', () => {
    expect(resolveUploadUrl(API, '/repos/alice/demo-project/assets/1/upload-local', false))
      .toBe(`${API}/api/v1/repos/alice/demo-project/assets/1/upload-local`);
    expect(resolveUploadUrl(API, 'repos/alice/demo-project/assets/1/upload-local', false))
      .toBe(`${API}/api/v1/repos/alice/demo-project/assets/1/upload-local`);
  });

  it('does not mistake a path that merely starts with the letters /api/v1 for the prefix', () => {
    expect(resolveUploadUrl(API, '/api/v10/x', false)).toBe(`${API}/api/v1/api/v10/x`);
  });

  it('leaves a presigned (S3) link untouched', () => {
    const link = 'https://bucket.s3.amazonaws.com/key?X-Amz-Signature=abc';
    expect(resolveUploadUrl(API, link, true)).toBe(link);
  });

  it('copes with a trailing slash on the API address', () => {
    expect(resolveUploadUrl(`${API}/`, '/api/v1/repos/a/b/assets/1/upload-local', false))
      .toBe(`${API}/api/v1/repos/a/b/assets/1/upload-local`);
  });
});
