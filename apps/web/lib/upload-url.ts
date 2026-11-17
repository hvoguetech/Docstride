/**
 * Where to PUT a file for an upload the API has just initialised.
 *
 * The API sends one of two things: a full presigned link (S3), which is used as it is, or — in local storage
 * mode — a path that already starts with `/api/v1` ("/api/v1/repos/…/upload-local"). Adding `/api/v1` in front
 * of that path a second time made every local upload a 404, so a path that has the prefix is used as given and
 * one without it gets it added.
 */
export function resolveUploadUrl(apiUrl: string, uploadUrl: string, isPresigned: boolean): string {
  if (isPresigned) return uploadUrl;
  const base = apiUrl.replace(/\/+$/, '');
  const path = uploadUrl.startsWith('/') ? uploadUrl : `/${uploadUrl}`;
  return path === '/api/v1' || path.startsWith('/api/v1/') ? `${base}${path}` : `${base}/api/v1${path}`;
}
