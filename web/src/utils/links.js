// Links to a file of the target repository at its pinned commit. Only built
// when config.json names a github.com repository; the app itself never
// requests these pages, they are links the user can click.

const GITHUB_REPO = /^https:\/\/github\.com\/[\w.-]+\/[\w.-]+\/?$/;

// https://github.com/<owner>/<repo>/blob/<commit>/<path>#L<start>-L<end>, or null.
export function githubUrl(repoUrl, commit, path, start, end) {
  if (!repoUrl || !GITHUB_REPO.test(repoUrl) || !/^[0-9a-f]{40}$/.test(commit ?? '') || !path) return null;
  const file = path.split('/').map(encodeURIComponent).join('/');
  const anchor = start ? (end && end !== start ? `#L${start}-L${end}` : `#L${start}`) : '';
  return `${repoUrl.replace(/\/$/, '')}/blob/${commit}/${file}${anchor}`;
}
